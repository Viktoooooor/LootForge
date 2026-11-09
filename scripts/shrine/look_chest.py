"""A quick still of the chest alone, at the angle of the reference image.

blender -b --factory-startup -P scripts/shrine/look_chest.py -- <out.png> [open_degrees]
"""

import math
import os
import sys

import bpy

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from chest import build_chest  # noqa: E402
from common import collection  # noqa: E402

args = sys.argv[sys.argv.index('--') + 1:] if '--' in sys.argv else []
out = args[0] if args else os.path.abspath('chest.png')
open_deg = float(args[1]) if len(args) > 1 else 0.0

bpy.ops.wm.read_factory_settings(use_empty=True)
scene = bpy.context.scene
col = collection('Chest')
parts = build_chest(col)
parts['pivot'].rotation_euler = (math.radians(open_deg), 0, 0)

# light: a big soft key from the front left, a cool rim from behind, a warm fill
def area(name, loc, rot, energy, size, color=(1, 1, 1)):
    data = bpy.data.lights.new(name, 'AREA')
    data.energy = energy
    data.size = size
    data.color = color
    obj = bpy.data.objects.new(name, data)
    obj.location = loc
    obj.rotation_euler = [math.radians(a) for a in rot]
    col.objects.link(obj)

area('Key', (-2.2, -2.6, 3.0), (52, 0, -40), 900, 2.5)
area('Rim', (2.0, 2.4, 2.4), (-55, 0, 140), 700, 1.5, (0.6, 0.8, 1.0))
area('Fill', (2.6, -2.2, 0.8), (80, 0, 50), 220, 3.0, (1.0, 0.85, 0.7))

world = bpy.data.worlds.new('World')
world.use_nodes = True
world.node_tree.nodes['Background'].inputs['Color'].default_value = (0.012, 0.016, 0.022, 1)
scene.world = world

cam_data = bpy.data.cameras.new('Cam')
cam_data.lens = 60
cam = bpy.data.objects.new('Cam', cam_data)
cam.location = (-2.3, -3.2, 2.05)
col.objects.link(cam)
target = bpy.data.objects.new('Target', None)
target.location = (0, 0, 0.5)
col.objects.link(target)
track = cam.constraints.new('TRACK_TO')
track.target = target
scene.camera = cam

scene.render.engine = 'CYCLES'
prefs = bpy.context.preferences.addons['cycles'].preferences
prefs.compute_device_type = 'OPTIX'
prefs.get_devices()
for d in prefs.devices:
    d.use = d.type == 'OPTIX'
scene.cycles.device = 'GPU'
scene.cycles.samples = 96
scene.cycles.use_denoising = True
scene.render.resolution_x = 900
scene.render.resolution_y = 900
scene.view_settings.view_transform = 'AgX'
scene.render.filepath = out
bpy.ops.render.render(write_still=True)
print('WROTE', out)
