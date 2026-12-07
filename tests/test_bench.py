import json
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import Mock, patch

from mission_dashboard import Console, write_json
from sim_scene import generate_scene, SceneError


class BenchTests(unittest.TestCase):
    def test_drone_is_opt_in_and_spawn_avoids_robot_and_wall(self):
        world={"entities":{"room":{"kind":"room"}},"robots":{"puppypi_1":{"at":"room"}}}
        normal=generate_scene(world)
        self.assertNotIn('drone',normal)
        scene=generate_scene(world,include_drone=True)
        x,y,z,_=scene['drone']['start']
        self.assertGreaterEqual((x*x+y*y)**.5,1)
        self.assertLessEqual(abs(x),1.5)
        self.assertLessEqual(abs(y),1.5)
        self.assertEqual(z,.13)

    def test_drone_rejected_in_crowded_arena(self):
        world={"entities":{"room":{"kind":"room"}},"robots":{"puppypi_1":{"at":"room"}}}
        with self.assertRaises(SceneError):
            generate_scene(world,{"room":{"size":[1,1]}},include_drone=True)

    def test_scene_only_skips_planning_and_snapshots_drone_without_advertising_executor(self):
        with tempfile.TemporaryDirectory() as folder:
            console=Console(folder)
            with patch('mission_dashboard.Thread'):
                identity=console.submit('', 'ground_truth',navigator='nav2',include_drone=True,scene_only=True)
            process=Mock();process.poll.return_value=0
            with patch.object(console,'start_bench_bridge',return_value=process),patch.object(console,'command',return_value=0) as command:
                console.run(identity)
            self.assertEqual(command.call_count,1)
            self.assertIn('--bench',[str(v) for v in command.call_args.args[0]])
            scene=json.loads((Path(folder)/identity/'sim_world.json').read_text())
            self.assertIn('drone',scene)
            self.assertNotIn('drone_1',console.job['world']['world']['robots'])

    def test_wrong_backend_and_invalid_flags_are_rejected(self):
        with tempfile.TemporaryDirectory() as folder:
            console=Console(folder)
            for kwargs in ({'include_drone':'true'},{'include_drone':True},
                           {'include_drone':True,'navigator':'nav2','backend':'plan_only'}):
                with self.subTest(kwargs=kwargs),self.assertRaises(ValueError):
                    console.submit('Find apple','ground_truth',**kwargs)

    def active(self,folder,flight='LANDED',stamp=None):
        console=Console(folder);console.job={'id':'test','status':'running','include_drone':True}
        root=Path(folder)/'test'
        (root/'bench').mkdir(parents=True)
        write_json(root/'sim_world.json',{'room':{'size':[4,4]}})
        now=time.time() if stamp is None else stamp
        write_json(root/'bench/status.json',{'stamp':now,'robots':{'drone_1':{'stamp':now,'pose':[1,0,.13,0],'flight':flight}}})
        return console

    def test_flight_commands_are_queued_not_reported_as_executed(self):
        with tempfile.TemporaryDirectory() as folder:
            console=self.active(folder)
            result=console.drone_command({'job_id':'test','action':'takeoff'})
            self.assertTrue(result['queued'])
            self.assertNotIn('success',result)
            command=json.loads(next((Path(folder)/'test/bench/commands').glob('*.json')).read_text())
            self.assertEqual(command['action'],'takeoff')

    def test_flight_rejects_old_job_stale_telemetry_and_invalid_targets(self):
        with tempfile.TemporaryDirectory() as folder:
            console=self.active(folder,'FLYING')
            for data in ({'job_id':'old','action':'land'}, {'job_id':'test','action':'arbitrary'},
                         {'job_id':'test','action':'goto','position':[0,0,4]},
                         {'job_id':'test','action':'goto','position':[float('nan'),0,1]},
                         {'job_id':'test','action':'goto','position':[1.9,0,1]}):
                with self.subTest(data=data),self.assertRaises(ValueError):console.drone_command(data)
            write_json(Path(folder)/'test/bench/status.json',{'stamp':0,'robots':{}})
            with self.assertRaises(ValueError):console.drone_command({'job_id':'test','action':'land'})

    def test_stopped_run_is_not_live_even_with_recent_files(self):
        with tempfile.TemporaryDirectory() as folder:
            console=self.active(folder);console.job['status']='stopped'
            self.assertFalse(console.bench_data()['live'])
            with self.assertRaises(ValueError):console.drone_command({'job_id':'test','action':'takeoff'})
