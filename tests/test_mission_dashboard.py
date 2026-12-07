import io
import json
from pathlib import Path
import sys
import tempfile
from threading import Thread
import time
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from mission_dashboard import Console, ISAAC_SIM_ACTIONS, attach_metrics, make_handler


class FakeConsole(Console):
    def __init__(self, output):
        super().__init__(output)
        self.commands = []

    def ensure_vlm(self, folder):
        self.commands.append("vlm")

    def command(self, args, cwd, folder, name, timeout):
        self.commands.append(name)
        request = json.loads((folder / "request.json").read_text())
        mid = request["mission_id"]
        if name == "planning":
            self.planning_args = [str(arg) for arg in args]
            plan = {"mission_id": mid, "world": request["world"], "unassigned": [], "steps": [
                {"id": "S1", "task_id": "T1", "robot": "puppypi_1", "action": "search",
                 "args": {"object": "apple", "area": "living_room"}},
                {"id": "S2", "task_id": "T2", "robot": "puppypi_1", "action": "search",
                 "args": {"object": "toy", "area": "living_room"}}]}
            if getattr(self, "unsupported_action", False):
                plan["steps"][0].update(action="grab", args={"object": "apple"})
            (folder / "dispatch.json").write_text(json.dumps(plan))
        elif name == "simulation":
            self.sim_args = [str(a) for a in args]
            target = folder / "simulation"
            target.mkdir()
            steps = [{"mission_id": mid, "plan_revision": 0, "step_id": "S1", "robot_id": "puppypi_1",
                      "attempt": 1, "status": "SUCCEEDED", "reason_code": "", "observations": []},
                     {"mission_id": mid, "plan_revision": 0, "step_id": "S2", "robot_id": "puppypi_1",
                      "attempt": 1, "status": "BLOCKED", "reason_code": "OBJECT_NOT_FOUND", "observations": []}]
            (target / "results.json").write_text(json.dumps({"mission_id": mid, "execution": {
                "mission_id": mid, "plan_revision": 0, "status": "HALTED", "steps": steps}}))
            return 1  # Isaac wrapper returns nonzero for an unsuccessful mission.
        elif name == "replanning":
            self.replan_args = [str(arg) for arg in args]
            proposal = {"status": "needs_clarification", "requires_review": True, "handoff": None,
                        "decision": {"status": "needs_clarification", "tasks": [],
                                     "questions": ["Where else should we search?"], "reasons": []}}
            (folder / "replan.json").write_text(json.dumps(proposal))
            return 3
        else:
            return super().command([sys.executable, *args[1:]], cwd, folder, name, timeout)
        return 0


class DashboardTests(unittest.TestCase):
    def test_full_coordinator_ingests_feedback_and_displays_clarification(self):
        with tempfile.TemporaryDirectory() as folder:
            console = FakeConsole(folder)
            with patch("mission_dashboard.Thread"):
                identity = console.submit("Find the apple and toy.", "vlm")
            console.run(identity)
            state = console.state()
            self.assertEqual(state["status"], "needs_attention")
            self.assertIn("Failed-step reasons", state["message"])
            self.assertEqual(state["results"]["feedback"]["tasks"], {"T1": "COMPLETED", "T2": "NEEDS_REVIEW"})
            self.assertIsNone(state["results"]["replan"]["handoff"])
            self.assertEqual(state["completed"], ["planning", "perception", "execution", "feedback", "replanning"])
            self.assertIn("vlm", console.commands)
            # The simulator gets a scene generated for this run, not a hand-written world file.
            scene_file = Path(folder) / identity / "sim_world.json"
            self.assertEqual(console.sim_args[console.sim_args.index("--world") + 1], str(scene_file))
            scene = json.loads(scene_file.read_text())
            self.assertEqual(scene["entities"]["apple"]["description"], "a red ball")
            self.assertTrue(scene["entities"]["toy"]["present_in_sim"])
            self.assertIn("--fleet", console.planning_args)
            sim_fleet = json.loads((Path(folder) / identity / "isaac-sim-fleet.json").read_text())
            puppypi = next(robot for robot in sim_fleet["robots"] if robot["id"] == "puppypi_1")
            self.assertEqual(set(puppypi["actions"]), ISAAC_SIM_ACTIONS)
            self.assertIn("no manipulator", puppypi["role"])
            restored = Console(folder).state()
            self.assertEqual(restored["id"], identity)
            self.assertEqual(restored["results"]["feedback"]["status"], "HALTED")

    def test_scored_metrics_are_attached_when_the_robot_side_wrote_them(self):
        with tempfile.TemporaryDirectory() as tmp:
            results = {}
            attach_metrics(tmp, results)
            self.assertNotIn("metrics", results)  # legacy runs and unscored runs have none
            (Path(tmp) / "simulation").mkdir()
            (Path(tmp) / "simulation" / "metrics.json").write_text(json.dumps({"mission": {"steps": 2}}))
            attach_metrics(tmp, results)
            self.assertEqual(results["metrics"]["mission"]["steps"], 2)

    def test_navigator_choice_selects_the_robot_side_launcher(self):
        for navigator, launcher in [("legacy", "run_prototype.py"), ("nav2", "run_edge.sh"), ("simple", "run_edge.sh")]:
            with self.subTest(navigator=navigator), tempfile.TemporaryDirectory() as folder:
                console = FakeConsole(folder)
                with patch("mission_dashboard.Thread"):
                    identity = console.submit("Find the apple and toy.", "ground_truth", navigator=navigator)
                console.run(identity)
                self.assertTrue(any(arg.endswith(launcher) for arg in console.sim_args[:2]))
                self.assertIn("--dispatch", console.sim_args)
                if launcher == "run_edge.sh":
                    self.assertEqual(console.sim_args[console.sim_args.index("--nav") + 1], navigator)
                    self.assertEqual(console.sim_args[console.sim_args.index("--map") + 1], "world")
        with tempfile.TemporaryDirectory() as folder:
            with self.assertRaisesRegex(ValueError, "navigator"):
                FakeConsole(folder).submit("Find the apple.", "vlm", navigator="teleport")
            with self.assertRaisesRegex(ValueError, "Nav2"):
                FakeConsole(folder).submit("Find the apple.", "vlm", navigator="simple", map_mode="slam")

    def test_slam_mode_runs_autonomously_on_the_robot_side(self):
        with tempfile.TemporaryDirectory() as folder:
            console = FakeConsole(folder)
            with patch("mission_dashboard.Thread"):
                identity = console.submit("Find the apple and toy.", "ground_truth", navigator="nav2", map_mode="slam")
            console.run(identity)
            args = console.sim_args
            self.assertEqual(args[args.index("--map") + 1], "slam")
            self.assertEqual(args[args.index("--approach") + 1], "live")

    def test_isaac_sim_recovery_plans_for_the_same_restricted_fleet(self):
        with tempfile.TemporaryDirectory() as folder:
            console = FakeConsole(folder)
            with patch("mission_dashboard.Thread"):
                identity = console.submit("Find the apple and toy.", "ground_truth")
            console.run(identity)
            fleet = console.replan_args[console.replan_args.index("--fleet") + 1]
            self.assertEqual(fleet, console.planning_args[console.planning_args.index("--fleet") + 1])
            self.assertTrue(fleet.endswith("isaac-sim-fleet.json"))

    def test_isaac_sim_rejects_unsupported_actions_before_launch(self):
        with tempfile.TemporaryDirectory() as folder:
            console = FakeConsole(folder)
            console.unsupported_action = True
            with patch("mission_dashboard.Thread"):
                identity = console.submit("Pick up the apple", "ground_truth")
            console.run(identity)
            state = console.state()
            self.assertEqual(state["status"], "error")
            self.assertIn("Isaac Sim cannot execute S1 (grab)", state["message"])
            self.assertNotIn("simulation", console.commands)

    def test_rejects_double_submission_and_invalid_missions(self):
        with tempfile.TemporaryDirectory() as folder:
            console = Console(folder)
            for text, mode in [("", "vlm"), ("x" * 5001, "vlm"), ("Go", "shell")]:
                with self.assertRaises(ValueError):
                    console.submit(text, mode)
            with patch("mission_dashboard.Thread"):
                console.submit("Find apple", "ground_truth")
                with self.assertRaises(ValueError):
                    console.submit("Find toy", "vlm")

    def test_stop_before_work_does_not_launch_commands(self):
        with tempfile.TemporaryDirectory() as folder:
            console = FakeConsole(folder)
            with patch("mission_dashboard.Thread"):
                identity = console.submit("Find apple", "vlm")
            console.stop()
            console.run(identity)
            self.assertEqual(console.state()["status"], "stopped")
            self.assertNotIn("simulation", console.commands)

    def test_stop_terminates_owned_subprocess(self):
        with tempfile.TemporaryDirectory() as folder:
            console = Console(folder)
            marker = Path(folder) / "started"
            errors = []
            def run():
                try:
                    console.command([sys.executable, "-c",
                                     "import pathlib,sys,time; pathlib.Path(sys.argv[1]).touch(); time.sleep(60)",
                                     marker], folder, Path(folder), "owned-child", 10)
                except InterruptedError:
                    errors.append("stopped")
            worker = Thread(target=run)
            worker.start()
            deadline = time.monotonic() + 3
            while not marker.exists() and time.monotonic() < deadline:
                time.sleep(.02)
            self.assertTrue(marker.exists())
            console.stop()
            worker.join(5)
            self.assertFalse(worker.is_alive())
            self.assertEqual(errors, ["stopped"])

    def test_stop_allows_cooperative_ros_launcher_shutdown_beyond_eight_seconds(self):
        with tempfile.TemporaryDirectory() as folder:
            console = Console(folder)
            started, closed = Path(folder)/"started", Path(folder)/"bag-closed"
            program = Path(folder)/"launcher.py"
            program.write_text("import pathlib,signal,sys,time\n"
                               "def stop(*args):\n"
                               "    time.sleep(8.5)\n"
                               "    pathlib.Path(sys.argv[2]).touch()\n"
                               "    raise SystemExit(0)\n"
                               "signal.signal(signal.SIGTERM,stop)\n"
                               "pathlib.Path(sys.argv[1]).touch()\n"
                               "time.sleep(60)\n")
            errors = []
            def run():
                try:
                    console.command([sys.executable,program,started,closed],folder,Path(folder),"simulation",60)
                except InterruptedError:
                    errors.append("stopped")
            worker = Thread(target=run)
            worker.start()
            deadline = time.monotonic()+3
            while not started.exists() and time.monotonic()<deadline:
                time.sleep(.02)
            self.assertTrue(started.exists())
            console.stop()
            worker.join(13)
            self.assertFalse(worker.is_alive())
            self.assertTrue(closed.exists(),"launcher was killed before cooperative cleanup finished")
            self.assertEqual(errors,["stopped"])

    def test_initial_clarification_does_not_start_simulator(self):
        for code in (2, 3):
            with self.subTest(code=code), tempfile.TemporaryDirectory() as folder:
                console = Console(folder)
                def clarification(args, cwd, output, name, timeout):
                    self.assertEqual(name, "planning")
                    if code == 3:
                        (output / "planning.log").write_text(json.dumps({"status": "needs_clarification", "questions": ["Which room?"]}))
                    else:
                        (output / "planning-errors.log").write_text("ERROR: Model output failed the task contract.\n")
                    return code
                with patch("mission_dashboard.Thread"), patch.object(console, "command", clarification):
                    identity = console.submit("Find an object", "vlm")
                    console.run(identity)
                state = console.state()
                if code == 3:
                    self.assertEqual(state["results"]["decision"]["status"], "needs_clarification")
                else:
                    self.assertEqual(state["status"], "error")
                    self.assertIn("Model output failed the task contract", state["message"])

    def worlds_dir(self, folder):
        worlds = Path(folder) / "worlds"
        worlds.mkdir()
        demo = Path(__file__).resolve().parents[1] / "worlds/demo_living_room.json"
        (worlds / demo.name).write_text(demo.read_text())
        return worlds

    def test_demo_world_is_listed_read_only_and_custom_worlds_validate(self):
        with tempfile.TemporaryDirectory() as folder:
            console = Console(Path(folder) / "out", self.worlds_dir(folder))
            [demo] = console.list_worlds()
            self.assertTrue(demo["demo"])
            self.assertIn("isaac_sim", demo["backends"])
            with self.assertRaises(ValueError):
                console.save_world({"id": "demo_living_room", "name": "Hacked", "world": demo["world"]})
            with self.assertRaises(ValueError):
                console.delete_world("demo_living_room")
            world = {"entities": {"kitchen": {"kind": "room"}, "mug": {"kind": "object", "in": "kitchen"}},
                     "robots": {"turtlebot_1": {"at": "kitchen"}}}
            saved = console.save_world({"name": "Kitchen test", "world": world, "samples": ["Find the mug."]})
            self.assertEqual(saved["id"], "kitchen_test")
            self.assertEqual(saved["backends"], ["plan_only", "external"])
            self.assertEqual(console.save_world({"name": "Kitchen test", "world": world})["id"], "kitchen_test_2")
            world["entities"]["mug"]["in"] = "pantry"
            with self.assertRaisesRegex(ValueError, "unknown or inactive parent"):
                console.save_world({"id": "kitchen_test", "name": "Kitchen", "world": world})
            with self.assertRaisesRegex(ValueError, "not in the fleet"):
                console.save_world({"name": "Bad", "world": {"entities": {"r": {"kind": "room"}},
                                                             "robots": {"ghost_9": {"at": "r"}}}})
            self.assertIsNone(saved["sim_scene"])
            self.assertIn("puppypi_1", saved["sim_issue"])
            with self.assertRaisesRegex(ValueError, "cannot run in Isaac Sim"):
                console.submit("Find the mug", "vlm", "kitchen_test", "isaac_sim")
            console.delete_world("kitchen_test")
            self.assertEqual([w["id"] for w in console.list_worlds()], ["demo_living_room", "kitchen_test_2"])

    def test_lounge_world_is_available_for_isaac_sim_with_sample_missions(self):
        with tempfile.TemporaryDirectory() as folder:
            console = Console(Path(folder) / "out")
            lounge = console.get_world("lounge")
            self.assertIn("isaac_sim", lounge["backends"])
            self.assertEqual(lounge["world"]["robots"]["puppypi_1"]["at"], "lounge")
            self.assertEqual(len(lounge["samples"]), 5)
            self.assertIn("Find the laptop in the lounge.", lounge["samples"])
            self.assertIn("Find the key in the lounge, then inspect the bed.", lounge["samples"])
            self.assertFalse(lounge["sim_scene"]["entities"]["key"]["present_in_sim"])

    def test_any_world_with_puppypi_gets_a_generated_scene_and_duplicates_keep_layout(self):
        with tempfile.TemporaryDirectory() as folder:
            console = Console(Path(folder) / "out", self.worlds_dir(folder))
            world = {"entities": {"office": {"kind": "room"}, "desk": {"kind": "surface", "in": "office"},
                                  "stapler": {"kind": "object", "in": "desk"}},
                     "robots": {"puppypi_1": {"at": "office"}}}
            office = console.save_world({"name": "Office", "world": world})
            self.assertIn("isaac_sim", office["backends"])
            self.assertEqual(office["sim_scene"]["entities"]["stapler"]["description"], "a red ball")
            demo = console.get_world("demo_living_room")
            copy_world = json.loads(json.dumps(demo["world"]))
            del copy_world["entities"]["crate"]
            copy = console.save_world({"name": "Demo copy", "world": copy_world, "sim": demo["sim"]})
            self.assertNotIn("crate", copy["sim"]["entities"])  # overrides for removed entities are dropped
            self.assertTrue(copy["sim_scene"]["entities"]["toy"]["present_in_sim"])
            edited = console.save_world({"id": copy["id"], "name": "Demo copy", "world": copy_world})
            self.assertEqual(edited["sim"], copy["sim"])  # editing keeps the layout
            with self.assertRaisesRegex(ValueError, "Sim layout is not valid"):
                console.save_world({"name": "Bad", "world": world, "sim": {"walls": 3}})

    def test_plan_only_uses_selected_world_and_stops_after_planning(self):
        with tempfile.TemporaryDirectory() as folder:
            console = FakeConsole(Path(folder) / "out")
            console.worlds = self.worlds_dir(folder)
            world = {"entities": {"living_room": {"kind": "room"}, "apple": {"kind": "object", "in": "living_room"},
                                  "toy": {"kind": "object", "in": "living_room"}},
                     "robots": {"puppypi_1": {"at": "living_room"}}}
            world_id = console.save_world({"name": "Bare room", "world": world})["id"]
            with patch("mission_dashboard.Thread"):
                identity = console.submit("Find the apple", "vlm", world_id, "plan_only")
            console.run(identity)
            state = console.state()
            self.assertEqual(state["status"], "planned")
            self.assertEqual(console.commands, ["planning"])
            request = json.loads((console.output / identity / "request.json").read_text())
            self.assertEqual(request["world"], world)

    def test_external_backend_waits_for_robot_report_then_ingests_feedback(self):
        with tempfile.TemporaryDirectory() as folder:
            console = FakeConsole(Path(folder) / "out")
            console.worlds = self.worlds_dir(folder)
            with patch("mission_dashboard.Thread"):
                identity = console.submit("Find the apple and toy.", "vlm", "demo_living_room", "external")
            worker = Thread(target=console.run, args=(identity,))
            worker.start()
            deadline = time.monotonic() + 5
            while console.state()["stage"] != "execution" and time.monotonic() < deadline:
                time.sleep(.02)
            mid = "M-" + identity
            steps = [{"mission_id": mid, "plan_revision": 0, "step_id": "S1", "robot_id": "puppypi_1",
                      "attempt": 1, "status": "SUCCEEDED", "reason_code": "", "observations": []},
                     {"mission_id": mid, "plan_revision": 0, "step_id": "S2", "robot_id": "puppypi_1",
                      "attempt": 1, "status": "BLOCKED", "reason_code": "OBJECT_NOT_FOUND", "observations": []}]
            report = {"mission_id": mid, "execution": {"mission_id": mid, "plan_revision": 0,
                                                      "status": "HALTED", "steps": steps}}
            with self.assertRaisesRegex(ValueError, "mission_id"):
                console.receive_report(identity, {**report, "mission_id": "M-other"})
            console.receive_report(identity, report)
            worker.join(10)
            state = console.state()
            self.assertEqual(state["status"], "needs_attention", state["message"])
            self.assertEqual(state["completed"], ["planning", "execution", "feedback", "replanning"])
            self.assertNotIn("simulation", console.commands)
            self.assertNotIn("vlm", console.commands)
            with self.assertRaises(ValueError):
                console.receive_report(identity, report)

    def test_http_report_accepts_local_scripts_but_missions_need_dashboard_origin(self):
        with tempfile.TemporaryDirectory() as folder:
            console = Console(folder)
            handler = object.__new__(make_handler(console))
            handler.server = SimpleNamespace(server_port=8787)
            captured = []
            handler.respond = lambda value, code=200, **kwargs: captured.append((code, value))
            for path, expected in (("/api/missions", 403), ("/api/report", 400)):
                handler.headers = {"Host": "127.0.0.1:8787", "Content-Length": "2"}
                handler.path = path
                handler.rfile = io.BytesIO(b"{}")
                handler.do_POST()
                self.assertEqual(captured[-1][0], expected, path)
            self.assertIn("No mission is waiting", captured[-1][1]["error"])

    def test_http_rejects_cross_origin_and_serves_no_arbitrary_files(self):
        with tempfile.TemporaryDirectory() as folder:
            console = Console(folder)
            handler = object.__new__(make_handler(console))
            handler.server = SimpleNamespace(server_port=8787)
            captured = []
            handler.respond = lambda value, code=200, **kwargs: captured.append((code, value))
            handler.headers = {"Host": "127.0.0.1:8787", "Origin": "https://other.example", "Content-Length": "2"}
            handler.path = "/api/missions"
            handler.rfile = io.BytesIO(b"{}")
            handler.do_POST()
            self.assertEqual(captured[-1][0], 403)
            handler.path = "/.env"
            handler.do_GET()
            self.assertEqual(captured[-1][0], 404)
            handler.headers["Host"] = "other.example:8787"
            handler.path = "/api/state"
            handler.do_GET()
            self.assertEqual(captured[-1][0], 403)
