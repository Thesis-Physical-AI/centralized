"""Compare scored robot runs: aggregate metrics.json files into tables and plots, or run a batch first.

Aggregate every metrics.json under one or more folders (dashboard runs, run_edge.sh outputs, batches):

    python3 analysis/compare_runs.py outputs/dashboard ../decentralised/runs --out outputs/comparison

Run a batch (headless, ground-truth perception by default) and aggregate it:

    python3 analysis/compare_runs.py --batch --repeats 5 --nav nav2 simple \\
        --scenario ../decentralised/missions/dispatch_one_room.json ../decentralised/sim/worlds/one_room.json \\
        --out outputs/comparison/one_room

Batches call the robot side directly with fixed dispatch files (no Gemini), so differences between
runs come from navigation and perception, not from planning. Writes runs.csv (one row per run),
summary.csv (mean, sd and n per scene x configuration) and one PNG per scene (needs matplotlib).
Uses only the standard library otherwise; run it with any Python 3.
"""
import argparse
import csv
import json
import math
import statistics
import subprocess
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
EDGE = ROOT.parent / "decentralised"

# (column, label, unit) in display order; every one is "per run"
METRICS = [
    ("correct_outcome_rate", "Correct step outcomes", "fraction"),
    ("sim_s", "Mission time", "sim s"),
    ("path_length_m", "Path length", "m"),
    ("approach_error_m", "Approach error (mean)", "m"),
    ("nav2_recoveries", "Nav2 recoveries", "count"),
    ("close_calls", "Close calls (< robot radius)", "count"),
    ("min_scan_range_m", "Minimum clearance", "m"),
    ("vlm_precision", "VLM 'visible' precision", "fraction"),
    ("vlm_recall", "VLM 'visible' recall", "fraction"),
    ("latency_median_s", "Perception latency (median)", "s"),
    ("landmark_error_mean_m", "Landmark error (mean)", "m"),
    ("pose_error_mean_m", "Robot pose error (mean)", "m"),
    ("explored_free_fraction", "Free space mapped (SLAM)", "fraction"),
    ("map_agreement", "Map agreement with truth (SLAM)", "fraction"),
]
CONFIG_KEYS = ("nav", "map", "perceiver", "approach", "query")
# categorical slots 1-8 of the reference palette (light surface), assigned in fixed order by configuration
SERIES = ["#257de0", "#f47230", "#00b894", "#f2a600", "#ee7fac", "#008a17", "#6a4ce2", "#ec4647"]


# -- loading ------------------------------------------------------------------------------------------
def run_row(path):
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    meta, m = data.get("meta", {}), data["mission"]
    errors = [s["navigation"]["approach_error_m"] for s in data["steps"]
              if s["navigation"].get("approach_error_m") is not None]
    vis = m.get("visible_vs_truth") or {}
    scene = Path(meta.get("world_file") or meta.get("world") or "unknown").stem
    return {
        "run": str(Path(path).parent), "scene": scene,
        "config": "/".join(str(meta.get(k) or "-") for k in CONFIG_KEYS),
        **{k: meta.get(k) for k in CONFIG_KEYS},
        "steps": m["steps"], "truth": meta.get("truth"),
        "correct_outcome_rate": m.get("correct_outcome_rate"), "sim_s": m.get("sim_s"),
        "path_length_m": m.get("path_length_m") if meta.get("truth") else None,
        "approach_error_m": round(statistics.fmean(errors), 3) if errors else None,
        "nav2_recoveries": m.get("nav2_recoveries"), "close_calls": m.get("close_calls"),
        "min_scan_range_m": m.get("min_scan_range_m"),
        "vlm_precision": vis.get("precision"), "vlm_recall": vis.get("recall"),
        "latency_median_s": m.get("latency_median_s"),
        "landmark_error_mean_m": m.get("landmark_error_mean_m"),
        "pose_error_mean_m": m.get("pose_error_mean_m"),
        "explored_free_fraction": m.get("explored_free_fraction"), "map_agreement": m.get("map_agreement"),
    }


def load(folders):
    rows = []
    for folder in folders:
        for path in sorted(Path(folder).rglob("metrics.json")):
            try:
                rows.append(run_row(path))
            except (KeyError, ValueError) as error:
                print(f"skip {path}: {error}", file=sys.stderr)
    return rows


def summarize(rows):
    groups = {}
    for row in rows:
        groups.setdefault((row["scene"], row["config"]), []).append(row)
    out = []
    for (scene, config), group in sorted(groups.items()):
        entry = {"scene": scene, "config": config, "runs": len(group)}
        for key, _, _ in METRICS:
            values = [r[key] for r in group if r[key] is not None]
            entry[f"{key}_mean"] = round(statistics.fmean(values), 4) if values else None
            entry[f"{key}_sd"] = round(statistics.stdev(values), 4) if len(values) > 1 else None
            entry[f"{key}_n"] = len(values)
        out.append(entry)
    return out


def write_csv(path, rows):
    if not rows:
        return
    with open(path, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


# -- plots --------------------------------------------------------------------------------------------
def plot_scene(scene, rows, configs, path):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    oracle = all(r["perceiver"] == "ground_truth" for r in rows)  # VLM panels would be trivially perfect
    metrics = [m for m in METRICS if any(r[m[0]] is not None for r in rows)
               and not (oracle and m[0] in ("vlm_precision", "vlm_recall", "latency_median_s"))]
    cols = 3
    nrows = math.ceil(len(metrics) / cols)
    fig, axes = plt.subplots(nrows, cols, figsize=(4.2 * cols, 3.0 * nrows + 0.8), squeeze=False)
    text, muted, grid = "#1f1f1f", "#6b6b6b", "#e6e6e6"
    present = [c for c in configs if any(r["config"] == c for r in rows)]
    for ax, (key, label, unit) in zip(axes.flat, metrics):
        for i, config in enumerate(present):
            color = SERIES[configs.index(config) % len(SERIES)]
            values = [r[key] for r in rows if r["config"] == config and r[key] is not None]
            if not values:
                continue
            mean = statistics.fmean(values)
            sd = statistics.stdev(values) if len(values) > 1 else 0.0
            # individual runs in a strip to the left, the mean +- sd to the right: neither hides the other
            spread = [i - 0.32 + 0.16 * (j % 5) / 4 for j in range(len(values))]
            ax.scatter(spread, values, s=16, color=color, alpha=0.5, linewidths=0, zorder=2)
            ax.errorbar([i + 0.05], [mean], yerr=[sd], fmt="o", color=color, markersize=8, elinewidth=2,
                        capsize=4, markeredgecolor="white", markeredgewidth=2, zorder=3)
            ax.annotate(f"{mean:.3g}", (i + 0.05, mean), textcoords="offset points", xytext=(10, -3),
                        fontsize=8, color=text)
        ax.set_title(label, fontsize=10, color=text, loc="left")
        ax.set_ylabel(unit, fontsize=8, color=muted)
        ax.set_xticks(range(len(present)))
        ax.set_xticklabels([c.split("/")[0] for c in present], fontsize=8, color=muted)
        ax.set_xlim(-0.6, len(present) - 0.4)
        ax.tick_params(axis="y", labelsize=8, colors=muted, length=0)
        ax.tick_params(axis="x", length=0)
        ax.grid(axis="y", color=grid, linewidth=0.8)
        ax.set_axisbelow(True)
        for side in ("top", "right", "left"):
            ax.spines[side].set_visible(False)
        ax.spines["bottom"].set_color(grid)
        if unit == "fraction":
            ax.set_ylim(-0.05, 1.08)
        elif unit in ("count", "s") or min(r[key] for r in rows if r[key] is not None) == 0:
            top = max(r[key] for r in rows if r[key] is not None)
            ax.set_ylim(-0.05 * max(top, 1), max(top, 1) * 1.15)  # counts start at zero; all-zero still readable
    for ax in list(axes.flat)[len(metrics):]:
        ax.axis("off")
    handles = [plt.Line2D([], [], marker="o", linestyle="", markersize=8, color=SERIES[configs.index(c) % len(SERIES)],
                          label=f"{c}  (n={sum(r['config'] == c for r in rows)})") for c in present]
    fig.legend(handles=handles, loc="upper right", bbox_to_anchor=(0.995, 0.985), frameon=False, fontsize=8,
               title="nav / map / perceiver / approach / query", title_fontsize=8)
    fig.suptitle(f"Scene: {scene}  —  mean ± sd, dots are individual runs", x=0.01, ha="left", fontsize=11, color=text)
    fig.tight_layout(rect=(0, 0, 1, 1 - 0.75 / fig.get_figheight()))
    fig.savefig(path, dpi=150, facecolor="white")
    plt.close(fig)


# -- batch --------------------------------------------------------------------------------------------
def run_batch(args, out):
    runs = out / "runs"
    for dispatch, world in args.scenario:
        for nav in args.nav:
            for i in range(1, args.repeats + 1):
                target = runs / f"{Path(world).stem}-{nav}-{args.map}-{args.perceiver}-{i:02d}"
                if (target / "metrics.json").exists():
                    print(f"batch: {target.name} already scored, skipping", flush=True)
                    continue
                command = [str(EDGE / "run_edge.sh"), "--headless", "--nav", nav, "--map", args.map,
                           "--dispatch", str(Path(dispatch).resolve()), "--world", str(Path(world).resolve()),
                           "--perceiver", args.perceiver, "--out", str(target),
                           "--odom-noise", str(args.odom_noise)]
                if args.perceiver == "vlm":
                    command += ["--approach", "live"]
                print(f"batch: {datetime.now():%H:%M:%S} {target.name}", flush=True)
                with open(out / "batch.log", "a", encoding="utf-8") as log:
                    code = subprocess.call(command, cwd=EDGE, stdout=log, stderr=subprocess.STDOUT)
                print(f"batch:   exit {code}, scored={(target / 'metrics.json').exists()}", flush=True)
    return [runs]


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("folders", nargs="*", help="folders searched recursively for metrics.json")
    parser.add_argument("--out", default=str(ROOT / "outputs/comparison"))
    parser.add_argument("--batch", action="store_true", help="run --scenario x --nav x --repeats first")
    parser.add_argument("--scenario", nargs=2, action="append", metavar=("DISPATCH", "WORLD"), default=[])
    parser.add_argument("--nav", nargs="+", default=["nav2", "simple"], choices=["nav2", "simple"])
    parser.add_argument("--map", default="world", choices=["world", "slam"])
    parser.add_argument("--perceiver", default="ground_truth", choices=["ground_truth", "vlm"])
    parser.add_argument("--repeats", type=int, default=5)
    parser.add_argument("--odom-noise", type=float, default=0.0)
    args = parser.parse_args(argv)
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    folders = list(args.folders)
    if args.batch:
        if not args.scenario:
            parser.error("--batch needs at least one --scenario DISPATCH WORLD")
        folders += run_batch(args, out)
    if not folders:
        parser.error("give folders to aggregate, or --batch")
    rows = load(folders)
    if not rows:
        print("no metrics.json found", file=sys.stderr)
        return 1
    summary = summarize(rows)
    write_csv(out / "runs.csv", rows)
    write_csv(out / "summary.csv", summary)
    configs = sorted({r["config"] for r in rows})  # fixed colour per configuration across every scene plot
    try:
        for scene in sorted({r["scene"] for r in rows}):
            plot_scene(scene, [r for r in rows if r["scene"] == scene], configs, out / f"{scene}.png")
    except ImportError:
        print("matplotlib not installed: CSV only", file=sys.stderr)
    for s in summary:
        cells = ", ".join(f"{label.split(' (')[0]} {s[f'{key}_mean']}" for key, label, _ in METRICS[:5]
                          if s[f"{key}_mean"] is not None)
        print(f"{s['scene']:14s} {s['config']:36s} n={s['runs']}: {cells}")
    print(f"wrote {out / 'runs.csv'}, {out / 'summary.csv'} and plots in {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
