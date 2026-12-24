"""Renders the layers of the shrine opening for the browser.

    blender -b --factory-startup -P scripts/shrine/render.py -- --shot SHOT --out DIR [--frames 1,40] [--samples 64] [--scale 100]

Shots (30 fps) - reel.js plays them in this order:
  intro   1-90    the camera flies in between the pillars and stops at IDLE
  loop    1-90    the shrine WITHOUT the chest at IDLE; everything periodic, so it repeats seamlessly
                  while the player plays with the chest
  chest   1-72    the chest alone at IDLE, turned 5 degrees per frame (transparent background,
                  the shrine still reflects in the gold) - the browser turns it with the mouse
  finale  1-240   from IDLE: the chest rattles, the lid blows off (frame 37), the camera climbs
                  with the cards and the shrine sinks into the dark far below

Every frame gives two images:
  base####.png    everything except the magic (RGBA for the chest, so it can sit on the loop)
  magic####.png   the magic light only, white, split into channels so the browser can tint and
                  switch them:  shrine shots R = shrine magic, G = veins tier 1, B = veins tier 2+3
                                chest shot   R = veins tier 1, G = tier 2, B = tier 3
--empty: the shrine with no chest at all (dynamic shrine - the browser puts the container in):
  the chest is invisible to the camera, to shadows and to reflections; its light in the finale
  stays, so the shrine still blazes up when the container opens.
--model capsule|orb: another container instead of the chest (scripts/shrine/containers.py) - for the
  chest shot (its own atlas) and the open shot:
  open    1-240   the finale of the container ALONE (transparent, like the chest shot, the finale's
                  camera) - the browser lays it over the chestless finale
                  magic R = core and seam, G = veins tier 1, B = veins tier 2+3
The finale also writes finale.json: where the chest's mouth is on screen in every frame -
the cards the browser draws fly out of it.
"""

import argparse
import json
import math
import os
import sys

import bpy
from mathutils import Vector
from bpy_extras.object_utils import world_to_camera_view

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from chest import BODY_H, HINGE, VEIN_GROUPS, build_chest  # noqa: E402
from containers import MODELS  # noqa: E402
from common import collection  # noqa: E402
from shrine import CHEST_Z, DAIS_TOP, MAGIC, build_shrine, magic  # noqa: E402

FPS = 30
HOVER = 0.14
REST_Z = CHEST_Z + HOVER
IDLE = {'ang': -28.0, 'r': 4.4, 'h': 2.0, 'tz': CHEST_Z + 0.5}
SHOT_FRAMES = {'intro': 90, 'loop': 90, 'chest': 72, 'finale': 240, 'open': 240}
# the finale, in seconds from its first frame (the simulation's clock: frame = 1 + 30 t)
LID = 1.2           # the lid blows off
LAUNCH = 1.45       # the cards leave the chest
RISE = 3.0          # the camera climbs this long
DARK_FROM, DARK_LEN = 3.2, 3.0


# --- curves -----------------------------------------------------------------

def clamp01(t):
    return max(0.0, min(1.0, t))


def ease(t):
    t = clamp01(t)
    return t * t * (3 - 2 * t)


def ease_out_back(t, k=1.9):
    t = clamp01(t)
    return 1 + (k + 1) * (t - 1) ** 3 + k * (t - 1) ** 2


def lerp(a, b, t):
    return a + (b - a) * t


def wobble(f, seed):
    return math.sin(f * 1.9 + seed) * 0.55 + math.sin(f * 3.3 + seed * 2.1) * 0.3 + math.sin(f * 7.1 + seed * 0.7) * 0.15


def orbit(ang, r, h):
    a = math.radians(ang)
    return Vector((r * math.sin(a), -r * math.cos(a), h))


# --- the scene ----------------------------------------------------------------

def build_scene(samples, scale, model='chest'):
    bpy.ops.wm.read_factory_settings(use_empty=True)
    scene = bpy.context.scene
    col = collection('Shrine')
    parts = (MODELS[model] if model != 'chest' else build_chest)(col)
    parts.setdefault('mouth', BODY_H + 0.05)
    parts.setdefault('centre', BODY_H / 2)
    parts.setdefault('light_z', BODY_H - 0.05)
    env = build_shrine(col)
    magic(parts['seam'])
    magic(parts['core'])

    data = bpy.data.lights.new('ChestLight', 'POINT')
    data.shadow_soft_size = 0.25
    inner = magic(bpy.data.objects.new('ChestLight', data))
    col.objects.link(inner)
    inner.parent = parts['root']
    inner.location = (0, 0, parts['light_z'])

    def light(name, kind, loc, energy, color, size=1.0, target=None, spot=None):
        d = bpy.data.lights.new(name, kind)
        d.energy = energy
        d.color = color
        if kind == 'AREA':
            d.size = size
        if kind == 'SPOT':
            d.spot_size = math.radians(spot)
            d.spot_blend = 0.7
            d.shadow_soft_size = 0.4
        o = bpy.data.objects.new(name, d)
        o.location = loc
        col.objects.link(o)
        if target is not None:
            c = o.constraints.new('TRACK_TO')
            c.target = target
        return o

    aim = bpy.data.objects.new('ChestAim', None)
    aim.location = (0, 0, CHEST_Z + 0.5)
    col.objects.link(aim)
    lights = [light('Moon', 'SPOT', (1.2, -1.8, 10.5), 2600, (0.72, 0.84, 1.0), target=aim, spot=24),
              light('RimL', 'AREA', (-3.4, 3.2, 3.2), 520, (0.35, 0.6, 1.0), size=2.5, target=aim),
              light('RimR', 'AREA', (3.6, 2.6, 2.6), 420, (0.45, 0.7, 1.0), size=2.5, target=aim),
              light('Fill', 'AREA', (-1.5, -5.0, 1.6), 140, (1.0, 0.82, 0.62), size=4.0, target=aim)]

    world = bpy.data.worlds.new('Night')
    scene.world = world
    world.use_nodes = True
    nt = world.node_tree
    bg = nt.nodes['Background']
    bg.inputs['Color'].default_value = (0.0015, 0.0022, 0.004, 1)
    vol = nt.nodes.new('ShaderNodeVolumePrincipled')
    vol.inputs['Density'].default_value = 0.0032
    vol.inputs['Anisotropy'].default_value = 0.55
    vol.inputs['Color'].default_value = (0.8, 0.85, 1.0, 1)
    nt.links.new(vol.outputs['Volume'], nt.nodes['World Output'].inputs['Volume'])

    cam_data = bpy.data.cameras.new('Camera')
    cam_data.lens = 34
    cam_data.sensor_fit = 'HORIZONTAL'
    cam_data.sensor_width = 36
    cam_data.clip_end = 300
    cam_data.dof.use_dof = True
    cam_data.dof.aperture_fstop = 3.2
    cam = bpy.data.objects.new('Camera', cam_data)
    col.objects.link(cam)
    target = bpy.data.objects.new('CamTarget', None)
    col.objects.link(target)
    track = cam.constraints.new('TRACK_TO')
    track.target = target
    cam_data.dof.focus_object = parts['root']
    scene.camera = cam

    scene.render.fps = FPS
    scene.render.engine = 'CYCLES'
    prefs = bpy.context.preferences.addons['cycles'].preferences
    prefs.compute_device_type = 'OPTIX'
    prefs.get_devices()
    for d in prefs.devices:
        d.use = d.type == 'OPTIX'
    scene.cycles.device = 'GPU'
    scene.cycles.samples = samples
    scene.cycles.adaptive_threshold = 0.02
    scene.cycles.use_denoising = True
    scene.cycles.max_bounces = 6
    scene.cycles.volume_bounces = 0
    scene.cycles.volume_step_rate = 4.0
    scene.cycles.caustics_reflective = False
    scene.cycles.caustics_refractive = False
    scene.render.resolution_x = 1280
    scene.render.resolution_y = 720
    scene.render.resolution_percentage = scale
    scene.view_settings.view_transform = 'AgX'
    scene.view_settings.look = 'AgX - Medium High Contrast'

    vl = scene.view_layers[0]
    for g in (MAGIC,) + VEIN_GROUPS:
        vl.lightgroups.add(name=g)
    vl.cycles.denoising_store_passes = True
    return scene, {'parts': parts, 'env': env, 'cam': cam, 'target': target, 'chest_light': data,
                   'lights': lights, 'world_bg': bg, 'world_vol': vol}


# --- per-shot animation ---------------------------------------------------------

def key(obj, path, frame, value):
    setattr(obj, path, value)
    obj.keyframe_insert(path, frame=frame)


def key_socket(sock, frame, value):
    sock.default_value = value
    sock.keyframe_insert('default_value', frame=frame)


def set_veins(parts, on):
    """Veins: white and fully on (the browser decides which tiers it shows), or off."""
    for t in (1, 2, 3):
        nodes = bpy.data.materials[f'VeinGlow{t}'].node_tree.nodes
        nodes['Emission'].inputs['Strength'].default_value = 5.0 if on else 0.0


def magic_idle(S, f, phase, level=1.0):
    """The shrine's own magic at rest - periodic in `phase` (0..1 over the loop)."""
    env = S['env']
    p = 2 * math.pi * phase
    key_socket(env['rune_strength'], f, level * (1.0 + 0.3 * math.sin(p)))
    key_socket(env['crystal_strength'], f, level * (1.6 + 0.6 * math.sin(p)))
    key_socket(env['mote_strength'], f, level * (2.4 + 0.9 * math.sin(2 * p)))
    for s in env['grout_strength']:
        key_socket(s, f, level * (0.55 + 0.12 * math.sin(p)))
    # the circle turns by its symmetry over the loop: 30 degrees outside, -60 inside
    key(env['circle_outer'], 'rotation_euler', f, (0, 0, math.radians(30) * phase))
    key(env['circle_inner'], 'rotation_euler', f, (0, 0, -math.radians(60) * phase))
    for mote, u, v, w in env['motes']:
        ang = u * 6.283 + 0.35 * math.sin(p + v * 6.283)
        rad = 0.75 + 0.7 * v + 0.06 * math.sin(p * 2 + u * 9)
        key(mote, 'location', f, Vector((rad * math.cos(ang), rad * math.sin(ang),
                                         CHEST_Z + 0.2 + 1.1 * w + 0.08 * math.sin(p + u * 6.283))))
    for rock, home, ph in env['rocks']:
        key(rock, 'location', f, home + Vector((0, 0, 0.12 * math.sin(p + ph))))


def lid_pose(parts, t):
    """(location, rotation) of the part that comes off, at time t of the finale (None = at rest)."""
    if 'pose' in parts:
        return parts['pose'](t, LID, FPS)
    if t is None:
        return Vector(HINGE), (0, 0, 0)
    if t < LID:
        a = (t / LID) ** 1.6
        return Vector(HINGE), (-math.radians(6 * a * abs(math.sin(t * 29))), 0, 0)
    return Vector(HINGE), (-math.radians(112 * ease_out_back((t - LID) / 0.45)), 0, 0)


def key_lid(parts, f, t):
    loc, rot = lid_pose(parts, t)
    key(parts['pivot'], 'location', f, loc)
    key(parts['pivot'], 'rotation_euler', f, rot)
    if 'extra' in parts:
        parts['extra'](f, t, key)


def zero_climax(S, f):
    parts, env = S['parts'], S['env']
    for name in ('SeamGlow', 'CoreGlow'):
        key_socket(bpy.data.materials[name].node_tree.nodes['Emission'].inputs['Strength'], f, 0.0)
    key_socket(env['beam_strength'], f, 0.0)
    key_socket(env['shock_strength'], f, 0.0)
    key(S['chest_light'], 'energy', f, 0.0)
    key_lid(parts, f, None)


def anim_intro(S):
    cam, tgt, parts = S['cam'], S['target'], S['parts']
    n = SHOT_FRAMES['intro']
    for f in range(1, n + 1):
        # -87: the path crosses the ring of pillars (r 6.6) right between two of them
        t = ease((f - 1) / (n - 1))
        key(cam, 'location', f, orbit(lerp(-87, IDLE['ang'], t), lerp(12.0, IDLE['r'], t), lerp(5.4, IDLE['h'], t)))
        key(tgt, 'location', f, Vector((0, 0, lerp(2.0, IDLE['tz'], t))))
        key(parts['root'], 'location', f, Vector((0, 0, REST_Z)))
        key(parts['root'], 'rotation_euler', f, (0, 0, 0))
        # the shrine wakes up as we arrive; it ends exactly where the loop starts
        magic_idle(S, f, ((f - 1) / n) % 1.0, level=ease((f - 10) / (n - 20)))
        zero_climax(S, f)
    set_veins(S['parts'], False)


def anim_loop(S):
    cam, tgt = S['cam'], S['target']
    n = SHOT_FRAMES['loop']
    cam.location = orbit(IDLE['ang'], IDLE['r'], IDLE['h'])
    tgt.location = Vector((0, 0, IDLE['tz']))
    for f in range(1, n + 1):
        key(S['parts']['root'], 'location', f, Vector((0, 0, REST_Z)))
        key(S['parts']['root'], 'rotation_euler', f, (0, 0, 0))
        magic_idle(S, f, (f - 1) / n)
        zero_climax(S, f)
    # the chest is the browser's: invisible to the camera, but it still casts its shadow
    for o in chest_objects(S):
        o.visible_camera = False
    set_veins(S['parts'], False)


def anim_chest(S):
    cam, tgt, parts = S['cam'], S['target'], S['parts']
    n = SHOT_FRAMES['chest']
    cam.location = orbit(IDLE['ang'], IDLE['r'], IDLE['h'])
    tgt.location = Vector((0, 0, IDLE['tz']))
    for f in range(1, n + 1):
        key(parts['root'], 'location', f, Vector((0, 0, REST_Z)))
        key(parts['root'], 'rotation_euler', f, (0, 0, math.radians(5 * (f - 1))))
        magic_idle(S, f, 0.0)
        zero_climax(S, f)
    # only the chest is seen; the shrine still lights it and shows in its gold
    keep = set(chest_objects(S))
    for o in bpy.context.scene.objects:
        if o.type in ('MESH', 'CURVE') and o not in keep:
            o.visible_camera = False
    bpy.context.scene.render.film_transparent = True
    # fog in front of the camera would make the background half opaque; the loop under the sprite has its own
    S['world_vol'].inputs['Density'].default_value = 0.0
    set_veins(S['parts'], True)


def anim_finale(S):
    cam, tgt, parts, env = S['cam'], S['target'], S['parts'], S['env']
    n = SHOT_FRAMES['finale']
    c0 = orbit(IDLE['ang'], IDLE['r'], IDLE['h'])
    g0 = Vector((0, 0, IDLE['tz']))
    end = Vector((c0.x * 0.12, c0.y * 0.12, 28.0))
    seam = bpy.data.materials['SeamGlow'].node_tree.nodes['Emission'].inputs['Strength']
    core = bpy.data.materials['CoreGlow'].node_tree.nodes['Emission'].inputs['Strength']
    crystal = next(x for x in bpy.data.materials['ChestCrystal'].node_tree.nodes if x.type == 'BSDF_PRINCIPLED')
    light0 = {o.name: o.data.energy for o in S['lights']}
    for f in range(1, n + 1):
        t = (f - 1) / FPS
        # --- the chest fights its lid, then the lid blows off ---
        if t < LID:
            a = (t / LID) ** 1.6
            rot = (math.radians(4) * a * wobble(f, 4), math.radians(4) * a * wobble(f, 5), 0)
            key_socket(seam, f, 0.5 + 25 * a)
            z = REST_Z
        else:
            u = (t - LID) / 0.45
            rot = (0, 0, 0)
            key_socket(seam, f, 0.0)
            z = REST_Z + 0.1 * math.exp(-(t - LID) * 8) * math.cos((t - LID) * 20)
        key(parts['root'], 'location', f, Vector((0, 0, z)))
        key(parts['root'], 'rotation_euler', f, rot)
        key_lid(parts, f, t)
        burst = math.exp(-max(0.0, t - LID) * 1.5) if t >= LID else 0.0
        # --- the darkness: the shrine first, the chest's light last ---
        d = ease((t - DARK_FROM) / DARK_LEN)
        d_core = ease((t - DARK_FROM - 0.7) / DARK_LEN)
        key_socket(core, f, (30 * burst + 12) * (1 - d_core) if t >= LID else 0.0)
        key_socket(env['beam_strength'], f, (4 * math.exp(-max(0.0, t - LID) * 1.2) + 1.5) * (1 - d_core) if t >= LID else 0.0)
        sh = clamp01((t - LID) / 0.9)
        key_socket(env['shock_strength'], f, 28 * (1 - sh) ** 1.6 if t >= LID else 0.0)
        s = 1 + 6.5 * (1 - (1 - sh) ** 2.2) if t >= LID else 1.0
        key(env['shock'], 'scale', f, (s, s, 1))
        b = clamp01((t - LID + 0.03) / 0.23)
        key(env['beam'], 'scale', f, (0.15 + 0.85 * ease_out_back(b, 1.2), 0.15 + 0.85 * ease_out_back(b, 1.2), 1.0))
        key(S['chest_light'], 'energy', f, (900 + 2600 * burst) * (1 - d_core) if t >= LID else 0.0)
        magic_idle(S, f, (f - 1) / SHOT_FRAMES['loop'] % 1.0, level=(1 + 2.5 * burst) * (1 - d))
        crystal.inputs['Emission Strength'].default_value = 1.4 * (1 - d_core)
        crystal.inputs['Emission Strength'].keyframe_insert('default_value', frame=f)
        for o in S['lights']:
            key(o.data, 'energy', f, light0[o.name] * (1 - d))
        key_socket(S['world_bg'].inputs['Strength'], f, 1 - d)
        # --- the camera climbs with the cards and tips down onto the shrine ---
        k = ease((t - LAUNCH - 0.1) / RISE)
        key(cam, 'location', f, c0.lerp(end, k) + Vector((0, 0, 0.6 * math.sin(math.pi * k))))
        key(tgt, 'location', f, g0.lerp(Vector((0, 0, 0.75)), k))
        # the hard kick of the burst
        if t >= LID:
            kick = 0.09 * math.exp(-(t - LID) * 4)
            cam.location += Vector((wobble(f, 1), wobble(f, 2), wobble(f, 3))) * kick
            cam.keyframe_insert('location', frame=f)
    set_veins(S['parts'], True)
    bpy.context.scene.render.use_motion_blur = True
    bpy.context.scene.render.motion_blur_shutter = 0.4


def anim_open(S):
    """The finale of the container alone: everything else invisible to the camera, transparent."""
    anim_finale(S)
    keep = set(chest_objects(S))
    for o in bpy.context.scene.objects:
        if o.type in ('MESH', 'CURVE') and o not in keep:
            o.visible_camera = False
    bpy.context.scene.render.film_transparent = True
    S['world_vol'].inputs['Density'].default_value = 0.0


def chest_objects(S):
    root = S['parts']['root']
    out = []
    stack = list(root.children)
    while stack:
        o = stack.pop()
        if o.type == 'MESH':
            out.append(o)
        stack.extend(o.children)
    return out


# --- the compositor: base minus magic, magic split into channels -----------------

def build_compositor(scene, out_dir, shot):
    ng = bpy.data.node_groups.new('Comp', 'CompositorNodeTree')
    scene.compositing_node_group = ng
    rl = ng.nodes.new('CompositorNodeRLayers')

    def denoised(group):
        dn = ng.nodes.new('CompositorNodeDenoise')
        ng.links.new(rl.outputs[f'Combined_{group}'], dn.inputs['Image'])
        if 'Denoising Normal' in rl.outputs:
            ng.links.new(rl.outputs['Denoising Normal'], dn.inputs['Normal'])
            ng.links.new(rl.outputs['Denoising Albedo'], dn.inputs['Albedo'])
        return dn.outputs['Image']

    def mix(kind, a, b):
        n = ng.nodes.new('ShaderNodeMix')
        n.data_type = 'RGBA'
        n.blend_type = kind
        n.clamp_result = True
        n.inputs[0].default_value = 1.0
        ng.links.new(a, n.inputs[6])
        ng.links.new(b, n.inputs[7])
        return n.outputs[2]

    def bw(img):
        n = ng.nodes.new('CompositorNodeRGBToBW')
        ng.links.new(img, n.inputs['Image'])
        return n.outputs['Val']

    groups = {g: denoised(g) for g in (MAGIC,) + VEIN_GROUPS}
    base = rl.outputs['Image']
    for g, img in groups.items():
        base = mix('SUBTRACT', base, img)
    if shot in ('chest', 'open'):
        sa = ng.nodes.new('CompositorNodeSetAlpha')
        ng.links.new(base, sa.inputs['Image'])
        ng.links.new(rl.outputs['Alpha'], sa.inputs['Alpha'])
        base = sa.outputs['Image']
    if shot == 'chest':
        chans = (bw(groups['vein1']), bw(groups['vein2']), bw(groups['vein3']))
    else:
        v23 = mix('ADD', groups['vein2'], groups['vein3'])
        chans = (bw(groups[MAGIC]), bw(groups['vein1']), bw(v23))
    comb = ng.nodes.new('CompositorNodeCombineColor')
    for i, c in enumerate(chans):
        ng.links.new(c, comb.inputs[i])

    fo = ng.nodes.new('CompositorNodeOutputFile')
    fo.directory = out_dir
    fo.file_name = ''
    if hasattr(fo.format, 'media_type'):
        fo.format.media_type = 'IMAGE'
    fo.format.file_format = 'PNG'
    fo.format.color_mode = 'RGBA' if shot in ('chest', 'open') else 'RGB'
    fo.file_output_items.new('RGBA', 'base')
    fo.file_output_items.new('RGBA', 'magic')
    ng.links.new(base, fo.inputs['base'])
    ng.links.new(comb.outputs['Image'], fo.inputs['magic'])

    go = ng.nodes.new('NodeGroupOutput')
    ng.interface.new_socket('Image', in_out='OUTPUT', socket_type='NodeSocketColor')
    ng.links.new(rl.outputs['Image'], go.inputs[0])


# --- what the browser needs to know ----------------------------------------------

def screen_of(scene, cam, point):
    v = world_to_camera_view(scene, cam, point)
    return [round(v.x, 5), round(1 - v.y, 5), round(v.z, 4)]      # x right, y down (like CSS), depth in metres


def chest_crop(scene, S):
    """The chest's rectangle on screen over every turn and its bob, with a margin - the chest shot
    renders only this region and the browser places the sprite exactly there."""
    cam = S['cam']
    root = S['parts']['root']
    xs, ys = [], []
    for f in range(1, SHOT_FRAMES['chest'] + 1, 3):
        scene.frame_set(f)
        for o in chest_objects(S):
            for c in o.bound_box:
                p = screen_of(scene, cam, o.matrix_world @ Vector(c))
                xs.append(p[0]); ys.append(p[1])
    m = 0.03
    x0, x1 = max(0.0, min(xs) - m), min(1.0, max(xs) + m)
    y0, y1 = max(0.0, min(ys) - m - 0.04), min(1.0, max(ys) + m + 0.04)    # room for the bob
    return x0, y0, x1, y1


def main():
    argv = sys.argv[sys.argv.index('--') + 1:] if '--' in sys.argv else []
    ap = argparse.ArgumentParser()
    ap.add_argument('--shot', required=True, choices=sorted(SHOT_FRAMES))
    ap.add_argument('--out', required=True)
    ap.add_argument('--frames', default='')
    ap.add_argument('--scale', type=int, default=100)
    ap.add_argument('--samples', type=int, default=64)
    ap.add_argument('--save', default='')
    ap.add_argument('--empty', action='store_true')
    ap.add_argument('--model', default='chest', choices=['chest'] + sorted(MODELS))
    a = ap.parse_args(argv)
    a.out = os.path.abspath(a.out)      # Blender would read a relative path from its own folder
    os.makedirs(a.out, exist_ok=True)

    scene, S = build_scene(a.samples, a.scale, a.model)
    {'intro': anim_intro, 'loop': anim_loop, 'chest': anim_chest, 'finale': anim_finale, 'open': anim_open}[a.shot](S)
    if a.empty and a.shot not in ('chest', 'open'):
        # dynamicka svatyne: truhla neni vubec (ani stin, ani odraz), jeji svetlo zustava
        for o in chest_objects(S):
            o.visible_camera = o.visible_shadow = o.visible_diffuse = False
            o.visible_glossy = o.visible_transmission = o.visible_volume_scatter = False
    scene.frame_start, scene.frame_end = 1, SHOT_FRAMES[a.shot]
    build_compositor(scene, a.out, a.shot)

    meta = {'model': a.model, 'shot': a.shot, 'fps': FPS, 'frames': SHOT_FRAMES[a.shot], 'width': 1280, 'height': 720,
            'lens': 34, 'sensor': 36}
    if a.shot == 'chest':
        x0, y0, x1, y1 = chest_crop(scene, S)
        r = scene.render
        r.use_border = True
        r.use_crop_to_border = True
        r.border_min_x, r.border_max_x = x0, x1
        r.border_min_y, r.border_max_y = 1 - y1, 1 - y0
        meta['crop'] = [round(v, 5) for v in (x0, y0, x1, y1)]
    if a.shot in ('finale', 'open'):
        track = []
        for f in range(1, SHOT_FRAMES['finale'] + 1):
            scene.frame_set(f)
            mouth = S['parts']['root'].matrix_world @ Vector((0, 0, S['parts']['mouth']))
            track.append(screen_of(scene, S['cam'], mouth))
        meta['mouth'] = track
        meta['lid'] = LID
        meta['launch'] = LAUNCH
    scene.frame_set(1)
    # the browser projects its own effects (the wave over the floor, the chest's lean) with this camera
    meta['camera'] = {'pos': [round(v, 4) for v in S['cam'].matrix_world.translation],
                      'target': [round(v, 4) for v in S['target'].matrix_world.translation]}
    meta['floor_z'] = round(DAIS_TOP, 4)
    meta['chest_z'] = round(REST_Z, 4)
    meta['chest_centre'] = screen_of(scene, S['cam'], Vector((0, 0, REST_Z + S['parts']['centre'])))
    with open(os.path.join(a.out, f'{a.shot}.json'), 'w') as fh:
        json.dump(meta, fh)

    if a.save:
        bpy.ops.wm.save_as_mainfile(filepath=os.path.abspath(a.save))
        print('SAVED', a.save)
        return
    scene.render.filepath = os.path.join(a.out, 'full_')
    scene.render.image_settings.file_format = 'JPEG'
    if a.frames:
        # one frame at a time as a one-frame animation, so the file outputs get their frame numbers
        for f in (int(x) for x in a.frames.split(',')):
            scene.frame_start = scene.frame_end = f
            bpy.ops.render.render(animation=True)
            print('FRAME', f)
    else:
        bpy.ops.render.render(animation=True)
    print('DONE')


main()
