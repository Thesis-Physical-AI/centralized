# Local mission dashboard

Start from the central repository with its existing dependencies installed:

```bash
.venv/bin/python mission_dashboard.py
```

Open **http://127.0.0.1:8787**. Enter a natural-language goal and select Run mission.
The dashboard is a local interface to the existing system, not a hosted service.
The Gemini key stays in the existing `.env`; no key is sent to the browser.

## What runs automatically

1. The original request is saved with a unique mission ID and the selected
   world (see *Worlds* below). Gemini plans tasks; the existing interface and orchestrator
   validate and produce dispatch JSON.
2. With VLM selected, the dashboard connects to `127.0.0.1:8765`. If unavailable,
   it launches the existing SmolVLM-Instruct server with workstation_gpu_live and
   the model weights already installed in the edge repository.
3. Isaac Sim opens visibly and executes the dispatch. For this backend, planning
   sees only the local prototype's supported `movetowards`, `search` and `inspect`
   actions; the dashboard also rejects an incompatible dispatch before launching
   the simulator. VLM mode uses the existing experimental live visual controller;
   ground-truth mode uses the baseline map controller for comparison.
4. Execution results are automatically validated and ingested into the central
   feedback snapshot, including when Isaac's launcher returns nonzero for a
   blocked mission. An absent report is an execution error, not fabricated feedback.
5. In Isaac Sim, a halted mission pauses the same scene for replanning. Ready
   proposals are orchestrated and validated; eligible revisions continue when
   automatic recovery is enabled. Clarification and unresolved review wait for
   your input. See [persistent recovery](RECOVERY.md) for gates and limits.

The page shows stages, the plan, execution outcomes with failure reasons,
observation/review summaries,
replanning questions/tasks and the existing VLM live view. Expand the detailed
results or run log when needed. Initial planning uses two bounded Gemini calls.
Each recovery proposal uses one reasoning call and, when ready, one orchestration
call. Recovery is limited to three replacement revisions and five clarifications;
no automatic model retry/format repair was added.

## Worlds and run modes

The **World** card picks the environment the planner sees. Worlds are JSON files
in `worlds/`:

- `demo_living_room.json` is the original one-room PuppyPi demo. It is read-only
  in the dashboard (**Duplicate** makes an editable copy, layout included).
- **The Isaac Sim scene is generated, not hand-written.** `sim_scene.py` builds it
  from the selected world every time the world is shown and for every Isaac Sim
  run (saved as `outputs/dashboard/<run-id>/sim_world.json` and passed to
  `run_prototype.py --world`). Rooms become 4 × 4 m zones side by side in one walled
  arena; things in a room sit on a ring around its centre with an approach pose;
  things on a surface or container rest on top of it; every entity gets a distinct
  colour/shape, so its VLM phrase ("a red ball", "a blue box") is unique. Doors and
  carried items are not modelled. Any world that includes `puppypi_1` can run in
  Isaac Sim. Expand **Isaac Sim scene · auto-generated** in the World card to see it.
- A world's optional `"sim"` block pins generated values (`room`, `robot_start`,
  and per-entity `position`, `approach`, `shape`, `description`, `present_in_sim`;
  `null` removes a value). It sits outside `"world"`, so the planner never sees it.
  The demo uses it for the hand-tuned layout and places its yellow toy near the
  crate approach so the search mission can find it. `decentralised/sim/worlds/one_room.json`
  remains the default for running `run_prototype.py` by hand.
- **New world** / **Edit** opens a form for entities (name, kind, located in or
  door connections) and robots (fleet id, start location), plus a JSON tab for
  extra fields (`weight_kg`, `open`, `passages`, …). Saving runs the same world
  validation the planner uses (`validate_world_context`), so robots must exist in
  `mission-orchestrator/robots.json`. A run keeps its own copy of the world, so
  editing or deleting a world never changes past or running missions.

The run mode below the mission chooses what happens after planning:

| Mode | After the dispatch plan |
|---|---|
| Isaac Sim | Steps 2–5 above, in the generated scene (worlds with `puppypi_1`). |
| External robot | Waits up to an hour for an execution report, then runs feedback and replanning. |
| Plan only | Stops; status *Plan ready*. Nothing is dispatched. |

For **External robot**, take the dispatch from the **Plan** dropdown, run it on the
robot, then paste the report into the dashboard or POST it from a local script:

```bash
curl -X POST http://127.0.0.1:8787/api/report -H 'Content-Type: application/json' \
  -d '{"job_id": "<run id>", "report": {"mission_id": "M-<run id>",
       "execution": {"mission_id": "M-<run id>", "plan_revision": 0, "status": "HALTED",
                     "steps": [{"mission_id": "M-<run id>", "plan_revision": 0, "step_id": "S1",
                                "robot_id": "puppypi_1", "attempt": 1, "status": "SUCCEEDED",
                                "reason_code": "", "observations": []}]}}}'
```

The report uses the same contract as `decentralised/run_prototype.py`'s
`results.json`. `/api/report` is the only endpoint that accepts requests without
a browser Origin (local scripts); a foreign Origin is still refused.

Isaac Sim run outcomes show each step's status, reason code and executor reason.
Recovery proposals remain inactive until validation and the recovery gates pass;
the dashboard displays the reasons when a robot is paused for clarification or
review.

## Scope and controls

- New missions start fresh simulations; recovery revisions reuse that mission's
  existing scene and robot. The dashboard does not attach to arbitrary running
  stages. Real robots use External robot mode, which remains proposal-only after
  feedback until a revision activation transport is implemented for it.
- In the demo world the toy is present, so “Search living_room for the toy” and “Find the
  apple” should both succeed. To exercise the failure/feedback/recovery path, use the
  **lounge** world and ask for the key: it is in the planner's world but deliberately
  absent from the simulated scene (`present_in_sim: false`). Live VLM navigation can be
  unreliable; use the test perception mode
  to distinguish controller issues from interface issues.
- Only one dashboard mission runs at a time. Stop run cancels its owned process
  group and prevents later stages. It leaves the VLM server available for other
  runs. During VLM loading, a canceled run can leave the server finishing startup.
- The server binds only to localhost and checks request Host/Origin for mission
  submissions. It serves no arbitrary files or `.env`. It is not a multi-user
  or network-facing service; do not expose its port to other machines.
- Existing Isaac Sim builds, the edge virtual environment, local model weights
  and the central Gemini environment are prerequisites. Model startup is limited
  to 150 seconds and simulator execution to 900 wall-clock seconds per revision.
  Operator waits are bounded and keep physics paused.
- Run data is stored in `outputs/dashboard/<run-id>/`: request, candidate,
  dispatch, simulator output, feedback, replan and logs. Latest finished state is
  restored on dashboard restart; active jobs are not resumed after a crash.

## Validation

The recovery extension passes 140 central tests and 114 edge tests. It was also
checked with a visible same-session revision test and a live Gemini/dashboard
trial; see [recovery verification](RECOVERY.md#verification--16-november-2026).
The earlier dashboard-only checks below predate revision activation.

118 central tests and 102 edge tests pass, including six dashboard tests covering
the coordinator with real feedback ingestion, clarification handling, failed
simulation exit codes, duplicate submissions, input validation, process-group
cancellation, restored finished state, and HTTP origin/file boundaries.

Desktop and phone browser checks verified rendering, controls and no horizontal
overflow. A real run submitted through the browser, `20261115-120013-c67cc5`,
automatically started the VLM, executed Gemini's plan in visible Isaac Sim,
succeeded at table approach, returned BLOCKED/OBJECT_NOT_FOUND for toy search,
ingested feedback and displayed Gemini's needs_clarification response. No new
revision was activated. Logs also retain an earlier stopped live-navigation run
and a planning-contract failure; these are surfaced in the interface.

A one-line CSS correction in the existing edge VLM view ensures elements marked
hidden remain hidden; this removes the stale “No frames yet” overlay after images
arrive. No inference, gait, navigation or planner algorithms changed for the UI.

## Obstacle Lab validation world

Choose **Obstacle Lab · three rooms and loop routes**, **Nav2 · ROS 2**,
and **SLAM · autonomous**. The 12 × 6 m kitchen/hall/office layout has four
1.2 m doorways, alternate routes, twelve furniture/column/low-block obstacles,
and realistic banana, mug and mustard-bottle targets. A teapot is deliberately
absent for a separate failure/recovery test. Existing demo worlds are unchanged.

The dashboard world is `worlds/obstacle_lab.json`; its matching standalone scene
is `decentralised/sim/worlds/obstacle_lab.json`. A regression check keeps them
identical. Geometry tests verify all approach poses are connected with 25 cm
clearance and that closing one doorway leaves an alternative route. This checks
fixture reachability; it does not prove dynamic navigation or SLAM correctness.

Start with **Find the banana in the kitchen.** Then test **Go to the banana in
the kitchen, then go to the mug in the office and stop.** The second mission
requires crossing room boundaries. Use **Find the teapot in the office.**
separately to test failure reporting and bounded recovery, not as a success demo.

Keep the validation layers distinct:

- **World map + ground truth** tests known-map navigation; it is an oracle baseline.
- **SLAM + ground truth** isolates mapping/navigation with oracle perception.
- **SLAM + VLM** tests the natural-language pipeline and autonomous visual search.
  A short successful search is a smoke test, not proof of complete map coverage.
- Check `simulation/metrics.json`, bag data, true/false outcomes, pose error,
  map agreement, explored-free fraction, clearances and Nav2 recoveries. Missing
  metrics or a success label without matching physical evidence is inconclusive.

Fixed dispatches `dispatch_obstacle_lab_smoke.json`, `_route.json` and
`_missing.json` isolate execution from Gemini variability. Commands are in
`decentralised/commands.md` section 6. The missing-object run may legitimately
halt with `OBJECT_NOT_FOUND`; negative evidence must not invent success or
delete the symbolic entity.

The central planner remains fleet/capability-driven. These live scenarios use
the currently connected PuppyPi executor; they do not demonstrate multi-robot
flight dispatch. Drone flight controls and central drone execution are separate
integration milestones. All robot types can reuse the environment geometry.

Local validation on 2026-11-30: the natural-language known-map/oracle-perception
banana-to-mug route completed both steps and central feedback, travelled 11.183 m,
and recorded zero close calls, safety events or Nav2 recoveries. The SLAM/oracle
smoke run completed with 93.3% map agreement but only 5.5% free-space coverage.
These are baseline checks, not complete autonomous mapping results. The VLM run
observed the banana but its second-view Nav2 move remained unfinished in a bounded
60-sim-second trial. Redundant search generation also persisted despite prompt
guidance; semantic plan gating remains a follow-up. Evidence and limitations are
saved locally in `outputs/obstacle-lab-validation/summary.json` (ignored by Git).

## Compact test bench and optional drone

The bench groups setup, visualization and run status in three compact columns.
World/entity details, sample missions, logs and the VLM inspector are collapsible.
On phones the live views come first during a run, with a sticky Stop control.

- **Open scene · no mission** opens Isaac Sim and ROS sensors/navigation without
  invoking Gemini or dispatching tasks. Close it before starting a mission.
- **Run mission** uses the existing planning, execution, feedback and recovery flow.
- **Include drone** adds the generic quadcopter at a checked clear ground spawn
  at least 1 m from PuppyPi. This requires ROS mode. It does not advertise a new
  central drone executor; flight is manual until that integration is implemented.
- **Scene** shows layout, targets, live simulator poses, paths and drone altitude.
  This view uses simulator truth for visualization only. Isaac Sim remains the 3D view.
- **Robot map** shows the actual ROS occupancy grid: fresh SLAM or oracle map,
  according to the selected mode. **Cameras** shows each included robot's raw feed.
  Recorded frames and poses are labelled when the scene is no longer live.
- **Drone flight bench** queues takeoff, bounded world-frame waypoints and landing.
  Acknowledgment is distinct from physical completion; watch pose and flight state.
  This is the provisional simulation controller, without aerial obstacle planning.

`bench_bridge.py` runs in a separate ROS process owned by the run. It writes atomic
telemetry, camera and map files under `<run>/bench/`, and consumes validated flight
commands from that run's mailbox. HTTP handlers never access simulation objects.
Flight requests require a matching active job, drone inclusion and fresh telemetry.
Existing origin/host checks apply; camera filenames are allowlisted. Stop closes the
bridge and simulator processes. Legacy, external-report and plan-only modes remain
available; raw bench telemetry and drone controls require ROS simulation mode.

Browser checks on 2026-11-30 verified desktop/mobile layouts, both camera feeds,
physical takeoff/waypoint/landing from the buttons, and a PuppyPi-only SLAM scene
with the checkbox cleared. Screenshots and evidence are retained locally under
`outputs/bench-ui-validation/`.
