import json
from pathlib import Path
import unittest

from sim_scene import NoSimRobot, SceneError, generate_scene

ROOT = Path(__file__).resolve().parents[1]


class SimSceneTests(unittest.TestCase):
    def test_demo_world_regenerates_the_hand_written_one_room_scene(self):
        demo = json.loads((ROOT / "worlds/demo_living_room.json").read_text())
        reference = json.loads((ROOT.parent / "decentralised/sim/worlds/one_room.json").read_text())
        reference.pop("_comment")
        reference["entities"]["toy"].pop("_note")
        expected_toy = reference["entities"]["toy"]
        expected_toy.update(present_in_sim=True, approach=[-0.55, -0.3, 180])
        expected_toy["position"] = [-1.2, -0.3, 0.05]
        self.assertEqual(generate_scene(demo["world"], demo["sim"]), reference)

    def test_lounge_world_generates_puppypi_scene_and_keeps_key_absent(self):
        lounge = json.loads((ROOT / "worlds/lounge.json").read_text())
        scene = generate_scene(lounge["world"], lounge["sim"])
        self.assertEqual(scene["robot"]["id"], "puppypi_1")
        self.assertEqual(set(scene["entities"]), {"lounge", "bed", "laptop", "television", "remote", "locker", "key"})
        self.assertFalse(scene["entities"]["key"]["present_in_sim"])
        self.assertTrue(all(scene["entities"][name].get("present_in_sim", True)
                            for name in ("bed", "laptop", "television", "remote", "locker")))

    def test_generated_layout_is_complete_and_every_phrase_is_unique(self):
        world = {"entities": {"kitchen": {"kind": "room"}, "hall": {"kind": "room"},
                              "counter": {"kind": "surface", "in": "kitchen"},
                              "mug": {"kind": "object", "in": "counter"}, "keys": {"kind": "object", "in": "counter"},
                              "bin": {"kind": "container", "in": "hall"}, "ball": {"kind": "object", "in": "hall"},
                              "shelf": "surface", "door_1": {"kind": "door", "connects": ["kitchen", "hall"]},
                              "badge": {"kind": "object", "in": "puppypi_1"}},
                 "robots": {"puppypi_1": {"at": "hall"}}}
        scene = generate_scene(world)
        self.assertEqual(scene["room"]["size"], [8.0, 4.0])
        visible = {n: e for n, e in scene["entities"].items() if e.get("present_in_sim", True) and "shape" in e}
        self.assertEqual(set(visible), {"counter", "mug", "keys", "bin", "ball", "shelf"})
        self.assertFalse(scene["entities"]["door_1"]["present_in_sim"])
        self.assertFalse(scene["entities"]["badge"]["present_in_sim"])  # carried by the robot
        phrases = [e["description"] for e in visible.values()]
        self.assertEqual(len(phrases), len(set(phrases)))
        # The kitchen is the left zone, the hall the right one; the robot starts in the hall's centre.
        self.assertLess(scene["entities"]["counter"]["position"][0], 0)
        self.assertGreater(scene["entities"]["bin"]["position"][0], 0)
        self.assertEqual(scene["robot"], {"id": "puppypi_1", "start": [2.0, 0.0, 0.0]})
        self.assertEqual(scene["entities"]["kitchen"]["approach"], [-2.0, 0.0, 0.0])
        counter, mug = scene["entities"]["counter"], scene["entities"]["mug"]
        self.assertAlmostEqual(mug["position"][2], 0.08 + 0.05)  # resting on the counter top
        self.assertEqual(mug["approach"], counter["approach"])
        for spec in visible.values():
            self.assertLessEqual(abs(spec["position"][0]), 4.0)
            self.assertLessEqual(abs(spec["position"][1]), 2.0)

    def test_overrides_pin_values_and_null_removes_them(self):
        world = {"entities": {"room": {"kind": "room"}, "ball": {"kind": "object", "in": "room"}},
                 "robots": {"puppypi_1": {"at": "room"}}}
        scene = generate_scene(world, {"_comment": "ignored", "robot_start": [1, 1, 90],
                                       "entities": {"ball": {"description": "a tennis ball", "approach": None,
                                                             "present_in_sim": False}}})
        ball = scene["entities"]["ball"]
        self.assertEqual(ball["description"], "a tennis ball")
        self.assertNotIn("approach", ball)
        self.assertFalse(ball["present_in_sim"])
        self.assertEqual(scene["robot"]["start"], [1, 1, 90])

    def test_rejects_worlds_without_the_sim_robot_and_bad_overrides(self):
        world = {"entities": {"room": {"kind": "room"}}, "robots": {"turtlebot_1": {"at": "room"}}}
        with self.assertRaises(NoSimRobot):
            generate_scene(world)
        world["robots"] = {"puppypi_1": {"at": "room"}}
        for bad in ([], {"walls": 1}, {"entities": {"room": {"colour": "red"}}}):
            with self.subTest(bad=bad), self.assertRaises(SceneError):
                generate_scene(world, bad)

    def test_neighbouring_rooms_get_a_wall_with_a_doorway_only_when_connected(self):
        world = {"entities": {"kitchen": {"kind": "room"}, "hall": {"kind": "room"}, "study": {"kind": "room"},
                              "door_1": {"kind": "door", "connects": ["kitchen", "hall"]}},
                 "robots": {"puppypi_1": {"at": "hall"}}}
        walls = generate_scene(world)["room"]["interior_walls"]
        kitchen_hall = [w for w in walls if w["center"][0] == -2.0]
        hall_study = [w for w in walls if w["center"][0] == 2.0]
        self.assertEqual(len(kitchen_hall), 2)  # two wall pieces around a 1 m doorway
        self.assertEqual(sorted(w["center"][1] for w in kitchen_hall), [-1.25, 1.25])
        self.assertTrue(all(w["size"] == [0.05, 1.5] for w in kitchen_hall))
        self.assertEqual(hall_study, [{"center": [2.0, 0.0], "size": [0.05, 4.0]}])  # not connected: solid
        world["passages"] = [["kitchen", "study"]]  # crosses both boundaries
        walls = generate_scene(world)["room"]["interior_walls"]
        self.assertEqual(len(walls), 4)

    def test_single_room_has_no_interior_walls(self):
        world = {"entities": {"lounge": {"kind": "room"}}, "robots": {"puppypi_1": {"at": "lounge"}}}
        self.assertNotIn("interior_walls", generate_scene(world)["room"])

    def test_obstacle_lab_dashboard_and_standalone_scenes_match(self):
        spec = json.loads((ROOT / "worlds/obstacle_lab.json").read_text())
        scene = json.loads((ROOT.parent / "decentralised/sim/worlds/obstacle_lab.json").read_text())
        self.assertEqual(generate_scene(spec["world"],spec["sim"]),scene)
        self.assertEqual(scene["room"]["size"],[12,6])
        self.assertEqual(len(scene["room"]["interior_walls"]),6)


if __name__ == "__main__":
    unittest.main()


def test_with_drone_puts_the_drone_in_its_spawn_room_for_the_planner():
    import json
    from pathlib import Path
    from sim_scene import generate_scene, with_drone
    spec = json.loads((Path(__file__).resolve().parents[1] / "worlds/demo_living_room.json").read_text())
    world = with_drone(spec["world"], spec["sim"])
    assert world["robots"]["drone_1"] == {"at": "living_room"}
    assert "drone_1" not in spec["world"]["robots"]  # the stored world is unchanged
    scene = generate_scene(world, spec["sim"], include_drone=True)
    assert scene["drone"] == generate_scene(spec["world"], spec["sim"], include_drone=True)["drone"]
