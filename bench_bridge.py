"""Local ROS telemetry/command bridge. Started by the dashboard, never by HTTP threads.

Simulator truth is used only for the bench visualization, not fed into planning.
All files live under one run's bench directory. No arbitrary ROS commands accepted.
"""
import argparse
import json
import math
from pathlib import Path
import time

import numpy as np
from PIL import Image as PILImage
import rclpy
from geometry_msgs.msg import PoseStamped
from nav_msgs.msg import OccupancyGrid
from rclpy.qos import DurabilityPolicy, QoSProfile
from sensor_msgs.msg import Image
from std_msgs.msg import String
from std_srvs.srv import Trigger

p=argparse.ArgumentParser()
p.add_argument('--out',type=Path,required=True)
args=p.parse_args()
args.out.mkdir(parents=True,exist_ok=True)
(args.out/'commands').mkdir(exist_ok=True)
rclpy.init()
node=rclpy.create_node('test_bench_bridge')
state={'robots':{},'map':None,'command':None}
paths={}
pending=None
seen=set()


def publish_file(name,data):
    target=args.out/name
    temp=target.with_suffix(target.suffix+'.tmp')
    if isinstance(data,dict):
        temp.write_text(json.dumps(data,allow_nan=False))
    else:
        data.save(temp,format='PNG')
    temp.replace(target)


def pose(robot,msg):
    point,q=msg.pose.position,msg.pose.orientation
    yaw=math.atan2(2*(q.w*q.z+q.x*q.y),1-2*(q.y*q.y+q.z*q.z))
    entry=state['robots'].setdefault(robot,{})
    entry.update(pose=[point.x,point.y,point.z,yaw],stamp=time.time())
    path=paths.setdefault(robot,[])
    if not path or math.dist(path[-1][:2],[point.x,point.y])>.04:
        path.append([point.x,point.y,point.z]);del path[:-800]
    entry['path']=path


def drone_odom(msg):
    pose('drone_1',PoseStamped(pose=msg.pose.pose))


def camera(robot,msg):
    if msg.encoding not in ('rgb8','rgba8','bgr8','bgra8'):
        return
    channels=4 if 'a8' in msg.encoding else 3
    raw=np.frombuffer(msg.data,dtype=np.uint8).reshape(msg.height,msg.step)
    frame=raw[:,:msg.width*channels].reshape(msg.height,msg.width,channels)[:,:,:3]
    if msg.encoding.startswith('bgr'):frame=frame[:,:,::-1]
    publish_file(robot+'.png',PILImage.fromarray(frame))
    state['robots'].setdefault(robot,{})['camera_stamp']=time.time()


def occupancy(msg):
    grid=np.asarray(msg.data,dtype=np.int16).reshape(msg.info.height,msg.info.width)
    pixels=np.full((*grid.shape,3),[210,219,226],dtype=np.uint8)
    pixels[grid>=0]=[250,251,252];pixels[grid>25]=[44,59,72]
    publish_file('map.png',PILImage.fromarray(np.flipud(pixels)))
    state['map']={'stamp':time.time(),'width':msg.info.width,'height':msg.info.height,
                  'resolution':msg.info.resolution,'frame':msg.header.frame_id,
                  'known_cells':int((grid>=0).sum())}


from nav_msgs.msg import Odometry
node.create_subscription(PoseStamped,'/puppypi_1/ground_truth/pose',lambda m:pose('puppypi_1',m),10)
node.create_subscription(Odometry,'/drone_1/odom',drone_odom,10)
for robot in ('puppypi_1','drone_1'):
    node.create_subscription(Image,f'/{robot}/camera/image_raw',lambda m,r=robot:camera(r,m),2)
    node.create_subscription(String,f'/{robot}/safety',lambda m,r=robot:state['robots'].setdefault(r,{}).update(safety=m.data),10)
node.create_subscription(String,'/drone_1/flight_state',lambda m:state['robots'].setdefault('drone_1',{}).update(flight=m.data),10)
node.create_subscription(OccupancyGrid,'/puppypi_1/map',occupancy,QoSProfile(depth=1,durability=DurabilityPolicy.TRANSIENT_LOCAL))
clients={name:node.create_client(Trigger,f'/drone_1/{name}') for name in ('takeoff','land')}
setpoint=node.create_publisher(PoseStamped,'/drone_1/cmd_pose',10)
due=0
try:
    while rclpy.ok():
        rclpy.spin_once(node,timeout_sec=.03)
        now=time.time()
        if pending is not None and pending[1].done():
            identity,future,deadline=pending
            try:
                result=future.result();state['command']={'id':identity,'ok':result.success,'message':result.message}
            except Exception:
                state['command']={'id':identity,'ok':False,'message':'Flight service failed'}
            pending=None
        if pending is not None and now>pending[2]:
            state['command']={'id':pending[0],'ok':False,'message':'Flight service timed out'}
            pending=None
        if pending is None:
            for file in sorted((args.out/'commands').glob('*.json')):
                if file.name in seen:continue
                seen.add(file.name)
                cmd=json.loads(file.read_text());action=cmd['action']
                if action in clients:
                    client=clients[action]
                    if not client.service_is_ready():
                        state['command']={'id':cmd['id'],'ok':False,'message':'Drone service not ready'}
                    else:
                        pending=(cmd['id'],client.call_async(Trigger.Request()),now+15)
                elif action=='goto':
                    msg=PoseStamped();msg.header.frame_id='world'
                    msg.pose.position.x,msg.pose.position.y,msg.pose.position.z=map(float,cmd['position'])
                    half=float(cmd.get('yaw',0))/2;msg.pose.orientation.w=math.cos(half);msg.pose.orientation.z=math.sin(half)
                    setpoint.publish(msg)
                    state['command']={'id':cmd['id'],'ok':True,'message':'Waypoint sent; verify arrival in telemetry'}
                break
        if now>=due:
            publish_file('status.json',{'stamp':now,**state});due=now+.2
finally:
    node.destroy_node();rclpy.try_shutdown()
