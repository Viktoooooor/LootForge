"""Renders the foundry (reroll) shots for the browser: base + magic channels, like the Shrine.

    blender -b dist/foundry/foundry.blend -P scripts/foundry/metal.py -P scripts/foundry/render.py -- \\
        --shot intro|loop|strike|finale --out dist/foundry/render/SHOT [--frames 250,331] [--scale 50] [--samples 64]
    blender -b --factory-startup -P scripts/shrine/encode.py -- --src dist/foundry/render --out public/foundry \\
        --meta foundry.json --only intro,loop,strike,finale

metal.py musi jit pred render.py (kov stavi handler kazdy snimek).

Vrstvy (stejne jako svatyne a kovarna za appkou):
  base   = vlastni light group (vsechna svetla, obloha a emise mimo magii) - ne Image minus magie,
           dva zvlast odsumene obrazky se na ostrych hranach neodectou cisty
  magic  = R: runy bucharu a praskliny formy, G: uder (jiskry, razova vlna, zablesk), B: nic
           bile - prohlizec je barvi podle rarity (po kazdem uderu o stupen vys)
Mlha (mist pass) se aplikuje na obe vrstvy, glare ne - zari dela shader v prohlizeci.
"""
import argparse
import json
import os
import sys

import bpy
from bpy_extras.object_utils import world_to_camera_view
from mathutils import Vector

# casova osa (forging.py)
SHOTS = {'intro': (1, 239), 'loop': (240, 299), 'strike': (320, 343), 'finale': (360, 470)}
IMPACT = 11
RUNES = ('Pr_FrameRunes', 'Pr_RamRunes', 'MoldNew')
IMPACT_OBJS = ('ForgeSpark', 'ForgeShock')
IMPACT_LIGHTS = ('ForgeFlash',)
GROUPS = ('runes', 'impact')

argv = sys.argv[sys.argv.index('--') + 1:] if '--' in sys.argv else []
ap = argparse.ArgumentParser()
ap.add_argument('--shot', required=True, choices=sorted(SHOTS))
ap.add_argument('--out', required=True)
ap.add_argument('--frames', default='')
ap.add_argument('--start', type=int, default=0)  # navazani po padu (jen render, meta zustava pro cely zaber)
ap.add_argument('--scale', type=int, default=100)
ap.add_argument('--samples', type=int, default=64)
a = ap.parse_args(argv)
a.out = os.path.abspath(a.out)
os.makedirs(a.out, exist_ok=True)

sc = bpy.context.scene
sc.render.engine = 'CYCLES'
prefs = bpy.context.preferences.addons['cycles'].preferences
prefs.compute_device_type = 'OPTIX'
prefs.get_devices()
for d in prefs.devices:
    d.use = d.type == 'OPTIX'
sc.cycles.device = 'GPU'
sc.cycles.samples = a.samples
sc.cycles.adaptive_threshold = 0.02
sc.cycles.use_denoising = True
sc.render.resolution_x, sc.render.resolution_y = 1280, 720
sc.render.resolution_percentage = a.scale
sc.render.use_lock_interface = True

# --- light groups
vl = sc.view_layers[0]
for g in ('base',) + GROUPS:
    if g not in vl.lightgroups:
        vl.lightgroups.add(name=g)
vl.cycles.denoising_store_passes = True
vl.use_pass_mist = True
sc.world.lightgroup = 'base'
for o in bpy.data.objects:
    if o.type in ('MESH', 'CURVE', 'LIGHT', 'VOLUME', 'META', 'SURFACE', 'FONT'):
        o.lightgroup = 'base'
for n in RUNES:
    if bpy.data.objects.get(n):
        bpy.data.objects[n].lightgroup = 'runes'
for n in IMPACT_OBJS + IMPACT_LIGHTS:
    if bpy.data.objects.get(n):
        bpy.data.objects[n].lightgroup = 'impact'

# --- compositor: base a magie (s mlhou), soubory PNG
old = sc.compositing_node_group
fog_amt = old.nodes['FogAmount'] if old and 'FogAmount' in old.nodes else None
ng = bpy.data.node_groups.new('FoundryRender', 'CompositorNodeTree')
sc.compositing_node_group = ng
rl = ng.nodes.new('CompositorNodeRLayers')


def denoised(g):
    dn = ng.nodes.new('CompositorNodeDenoise')
    ng.links.new(rl.outputs[f'Combined_{g}'], dn.inputs['Image'])
    ng.links.new(rl.outputs['Denoising Normal'], dn.inputs['Normal'])
    ng.links.new(rl.outputs['Denoising Albedo'], dn.inputs['Albedo'])
    return dn.outputs['Image']


def mix(kind, fac, a_, b_):
    n = ng.nodes.new('ShaderNodeMix')
    n.data_type = 'RGBA'
    n.blend_type = kind
    n.clamp_result = False
    if isinstance(fac, float):
        n.inputs[0].default_value = fac
    else:
        ng.links.new(fac, n.inputs[0])
    for sock, v in ((n.inputs[6], a_), (n.inputs[7], b_)):
        if isinstance(v, tuple):
            sock.default_value = v
        else:
            ng.links.new(v, sock)
    return n.outputs[2]


def bw(img):
    n = ng.nodes.new('CompositorNodeRGBToBW')
    ng.links.new(img, n.inputs['Image'])
    return n.outputs['Val']


# sila mlhy = mist * FogAmount (klicovana hodnota z forging.py, prenesena po snimcich)
amt = ng.nodes.new('ShaderNodeValue')
amt.name = 'FogAmount'
fog = ng.nodes.new('ShaderNodeMath')
fog.operation = 'MULTIPLY'
fog.use_clamp = True
ng.links.new(rl.outputs['Mist'], fog.inputs[0])
ng.links.new(amt.outputs[0], fog.inputs[1])
FOG_COLOR = (0.012, 0.008, 0.006, 1.0)

base = mix('MIX', fog.outputs[0], denoised('base'), FOG_COLOR)
comb = ng.nodes.new('CompositorNodeCombineColor')
inv = ng.nodes.new('ShaderNodeMath')
inv.operation = 'SUBTRACT'
inv.inputs[0].default_value = 1.0
ng.links.new(fog.outputs[0], inv.inputs[1])
for i, g in enumerate(GROUPS):
    m = ng.nodes.new('ShaderNodeMath')
    m.operation = 'MULTIPLY'
    ng.links.new(bw(denoised(g)), m.inputs[0])
    ng.links.new(inv.outputs[0], m.inputs[1])
    ng.links.new(m.outputs[0], comb.inputs[i])
fo = ng.nodes.new('CompositorNodeOutputFile')
fo.directory = a.out
fo.file_name = ''
if hasattr(fo.format, 'media_type'):
    fo.format.media_type = 'IMAGE'
fo.format.file_format = 'PNG'
fo.format.color_mode = 'RGB'
fo.file_output_items.new('RGBA', 'base')
fo.file_output_items.new('RGBA', 'magic')
ng.links.new(base, fo.inputs['base'])
ng.links.new(comb.outputs['Image'], fo.inputs['magic'])
go = ng.nodes.new('NodeGroupOutput')
ng.interface.new_socket('Image', in_out='OUTPUT', socket_type='NodeSocketColor')
ng.links.new(base, go.inputs[0])


def sync_fog(scene, *args):
    if fog_amt is not None:
        amt.outputs[0].default_value = fog_amt.outputs[0].default_value


bpy.app.handlers.frame_change_post.append(sync_fog)


def prime(f):
    """Prvni snimek renderu dostal silu mlhy z minuleho stavu (problikl svetlejsi) - nastavit predem."""
    sc.frame_set(f)
    sync_fog(sc)

# --- meta: casy a kde je karta na konci finale (sem prohlizec polozi skutecnou kartu)
f0, f1 = SHOTS[a.shot]
meta = {'shot': a.shot, 'fps': 30, 'frames': f1 - f0 + 1, 'width': 1280, 'height': 720}
if a.shot in ('strike', 'finale'):
    meta['impact'] = round(IMPACT / 30, 3)
if a.shot == 'finale':
    sc.frame_set(f1)
    card = bpy.data.objects.get('ForgedCard')
    if card:
        cam = sc.camera
        pts = [world_to_camera_view(sc, cam, card.matrix_world @ Vector(c)) for c in card.bound_box]
        meta['card'] = {'x0': round(min(p.x for p in pts), 4), 'x1': round(max(p.x for p in pts), 4),
                        'y0': round(1 - max(p.y for p in pts), 4), 'y1': round(1 - min(p.y for p in pts), 4)}
with open(os.path.join(a.out, f'{a.shot}.json'), 'w') as fh:
    json.dump(meta, fh)

sc.render.filepath = os.path.join(a.out, 'full_')
s = sc.render.image_settings
if hasattr(s, 'media_type'):
    s.media_type = 'IMAGE'
s.file_format = 'JPEG'
if a.frames:
    for f in (int(x) for x in a.frames.split(',')):
        sc.frame_start = sc.frame_end = f
        prime(f)
        bpy.ops.render.render(animation=True)
        print('FRAME', f)
else:
    sc.frame_start, sc.frame_end = max(f0, a.start), f1
    prime(sc.frame_start)
    bpy.ops.render.render(animation=True)
print('DONE')
