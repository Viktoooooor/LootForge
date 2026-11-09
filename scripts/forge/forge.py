"""The Forge: the scene behind LootForge's connection screen and the app.

    blender -b --factory-startup -P scripts/forge/forge.py -- --shot seek|lock|idle --out dist/forge/SHOT [--frames 1,30] [--samples 64] [--scale 100]

A dark forge hall. Above a heavy anvil-like pedestal floats a hextech crystal,
and around it turn the three gold rings of an astrolabe with runes cut into them.
Embers rise through the air.

Shots (30 fps), all from one still camera:
  seek   1-60    looking for the client: the rings turn restlessly, each about its own axis.
                 Periodic - repeats seamlessly.
  lock   1-60    connected: from seek's frame 1 the rings speed up and snap into one plane,
                 the crystal flares and a shockwave runs over the floor. Ends exactly where
                 idle begins.
  idle   1-120   behind the app: the rings lie aligned and turn slowly in their plane, the
                 crystal breathes. Periodic.

Every frame gives base####.png (everything except the magic) and magic####.png (the magic
light only, white, in channels the browser tints):  R = runes (rings, floor, pedestal, pillars),
G = the crystal, B = embers and the shockwave.
"""

import argparse
import json
import math
import os
import random
import sys

import bmesh
import bpy
from mathutils import Euler, Matrix, Vector
from bpy_extras.object_utils import world_to_camera_view

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, '..', 'shrine'))
from common import collection, emission, material, set_smooth, take  # noqa: E402
from shrine import stone_material  # noqa: E402

FPS = 30
SHOT_FRAMES = {'seek': 60, 'lock': 60, 'idle': 120}
GROUPS = ('runes', 'core', 'sparks')
CORE_Z = 2.5
RING_R = (0.78, 1.0, 1.24)
DASHES = 24                     # runes per ring: the pattern repeats every 15 degrees
FLOOR_Z = 0.0
PED_H = 1.05
# the camera: low, three quarters, looking up a little at the astrolabe
CAM_POS = Vector((-2.75, -6.9, 1.8))
CAM_TARGET = Vector((0.0, 0.0, 1.72))
LENS = 36

# seek: how far each ring turns about its own axis in one loop (multiples of 180 deg = seamless)
SEEK_TURN = (360.0, -180.0, 180.0)
SEEK_AXES = ((25.0, 0.0, 0.0), (0.0, 60.0, 30.0), (70.0, -20.0, 60.0))     # each ring's tilt (deg)
# idle: turn in the plane per loop - multiples of 15 deg (the runes' period)
IDLE_TURN = (30.0, -45.0, 15.0)
LOCK_SNAP = (28, 40)            # lock: the rings fall into the plane between these frames
LOCK_FLARE = 40                 # the crystal flares, the shockwave starts


def clamp01(t):
    return max(0.0, min(1.0, t))


def ease(t):
    t = clamp01(t)
    return t * t * (3 - 2 * t)


def back_out(t, k=1.6):
    t = clamp01(t)
    return 1 + (k + 1) * (t - 1) ** 3 + k * (t - 1) ** 2


def group(obj, name):
    obj.lightgroup = name
    return obj


def link(col, obj):
    col.objects.link(obj)
    return obj


# --- geometry -------------------------------------------------------------------

def band(name, r_in, r_out, h, mat, segs=128):
    """A flat ring with a rectangular section (a ring of an astrolabe), centred, in XY."""
    bm = bmesh.new()
    rings = []
    for (r, z) in ((r_in, -h / 2), (r_out, -h / 2), (r_out, h / 2), (r_in, h / 2)):
        rings.append([bm.verts.new((r * math.cos(2 * math.pi * i / segs), r * math.sin(2 * math.pi * i / segs), z)) for i in range(segs)])
    for k in range(4):
        a, b = rings[k], rings[(k + 1) % 4]
        for i in range(segs):
            j = (i + 1) % segs
            bm.faces.new((a[i], a[j], b[j], b[i]))
    me = bpy.data.meshes.new(name)
    bm.to_mesh(me)
    bm.free()
    obj = bpy.data.objects.new(name, me)
    me.materials.append(mat)
    set_smooth(obj)
    mod = obj.modifiers.new('bevel', 'BEVEL')
    mod.width = 0.006
    mod.segments = 2
    mod.limit_method = 'ANGLE'
    return obj


def box(name, size, mat):
    bpy.ops.mesh.primitive_cube_add(size=1)
    obj = take(bpy.context.active_object)
    obj.name = name
    obj.data.transform(Matrix.Diagonal((*size, 1)))
    obj.data.materials.append(mat)
    return obj


def cyl(name, r, h, verts, mat, z0=0.0, bevel=0.0):
    bpy.ops.mesh.primitive_cylinder_add(radius=r, depth=h, vertices=verts)
    obj = take(bpy.context.active_object)
    obj.name = name
    obj.data.transform(Matrix.Translation((0, 0, h / 2 + z0)))
    obj.data.materials.append(mat)
    if bevel:
        mod = obj.modifiers.new('bevel', 'BEVEL')
        mod.width = bevel
        mod.segments = 2
        mod.limit_method = 'ANGLE'
    return obj


def ring_with_runes(col, i, gold, rune):
    """One ring of the astrolabe: a gold band, a groove of glowing rune dashes on its outer face."""
    r = RING_R[i]
    w = 0.075 + 0.012 * i
    root = link(col, bpy.data.objects.new(f'Ring{i}', None))
    body = link(col, band(f'RingBody{i}', r - 0.05, r, w, gold))
    body.parent = root
    # rune dashes: short glowing bars sunk into the outer face, two lengths alternating
    for k in range(DASHES):
        a = 2 * math.pi * k / DASHES
        long_ = k % 2 == 0
        d = box(f'Rune{i}_{k}', (0.012, 0.11 if long_ else 0.05, w * 0.42), rune)
        d.matrix_basis = Matrix.Translation((r * math.cos(a), r * math.sin(a), 0)) @ Matrix.Rotation(a, 4, 'Z')
        group(link(col, d), 'runes').parent = root
    # little knobs where the rings would be pinned to each other
    for s in (1, -1):
        k = link(col, cyl(f'Pin{i}{s}', 0.03, 0.06, 16, gold))
        k.matrix_basis = Matrix.Translation((s * (r - 0.02), 0, -0.03)) @ Matrix.Rotation(math.pi / 2, 4, 'Y')
        k.parent = root
    return root


def glow(name, strength):
    """A see-through glow: emission added on top of full transparency (a halo, a beam)."""
    m = bpy.data.materials.new(name)
    m.use_nodes = True
    nt = m.node_tree
    nt.nodes.clear()
    out = nt.nodes.new('ShaderNodeOutputMaterial')
    em = nt.nodes.new('ShaderNodeEmission')
    em.inputs['Strength'].default_value = strength
    tr = nt.nodes.new('ShaderNodeBsdfTransparent')
    # slabsi na okrajich valce - paprsek nema tvrdou hranu
    lw = nt.nodes.new('ShaderNodeLayerWeight')
    lw.inputs['Blend'].default_value = 0.6
    inv = nt.nodes.new('ShaderNodeMath')
    inv.operation = 'SUBTRACT'
    inv.inputs[0].default_value = 1.0
    nt.links.new(lw.outputs['Facing'], inv.inputs[1])
    mul = nt.nodes.new('ShaderNodeMath')
    mul.operation = 'MULTIPLY'
    mul.inputs[1].default_value = strength
    nt.links.new(inv.outputs[0], mul.inputs[0])
    nt.links.new(mul.outputs[0], em.inputs['Strength'])
    add = nt.nodes.new('ShaderNodeAddShader')
    nt.links.new(tr.outputs[0], add.inputs[0])
    nt.links.new(em.outputs[0], add.inputs[1])
    nt.links.new(add.outputs[0], out.inputs['Surface'])
    return m


def crystal(col):
    """The hextech crystal: a glass shell, a white-hot heart inside."""
    root = link(col, bpy.data.objects.new('Core', None))
    root.location = (0, 0, CORE_Z)
    glass = material('CoreGlass', (0.75, 0.95, 1.0), rough=0.05, transmission=1.0, ior=1.5)
    bpy.ops.mesh.primitive_ico_sphere_add(subdivisions=1, radius=1)
    shell = take(bpy.context.active_object)
    shell.name = 'CoreShell'
    shell.data.transform(Matrix.Diagonal((0.34, 0.34, 0.56, 1)))
    shell.data.materials.append(glass)
    link(col, shell).parent = root
    heart_mat = emission('CoreHeart', strength=5.0)
    bpy.ops.mesh.primitive_ico_sphere_add(subdivisions=1, radius=1)
    heart = take(bpy.context.active_object)
    heart.name = 'CoreHeart'
    heart.data.transform(Matrix.Diagonal((0.13, 0.13, 0.25, 1)))
    heart.data.materials.append(heart_mat)
    group(link(col, heart), 'core').parent = root
    d = bpy.data.lights.new('CoreLight', 'POINT')
    d.energy = 150
    d.shadow_soft_size = 0.12
    lamp = group(link(col, bpy.data.objects.new('CoreLight', d)), 'core')
    lamp.parent = root
    # the beam: the pedestal feeds the crystal (takes the crystal's colour)
    beam = link(col, cyl('Beam', 0.022, CORE_Z - PED_H - 0.6, 12, heart_mat, z0=PED_H + 0.04))
    group(beam, 'core')
    halo = link(col, cyl('BeamHalo', 0.075, CORE_Z - PED_H - 0.6, 24, glow('BeamHalo', 1.6), z0=PED_H + 0.04))
    group(halo, 'core')
    halo.visible_shadow = False
    beam.visible_shadow = False
    return root, heart_mat, d


def build_scene(samples, scale):
    bpy.ops.wm.read_factory_settings(use_empty=True)
    scene = bpy.context.scene
    col = collection('Forge')

    gold = material('Gold', (0.95, 0.68, 0.32), metal=1.0, rough=0.22)
    dark_gold = material('DarkGold', (0.55, 0.38, 0.18), metal=1.0, rough=0.35)
    iron = material('Iron', (0.06, 0.065, 0.075), metal=1.0, rough=0.45)
    rune = emission('Rune', strength=2.6)
    floor_stone = stone_material('FloorStone', (0.035, 0.04, 0.05), scale=1.1)
    wall_stone = stone_material('WallStone', (0.03, 0.033, 0.04), scale=0.7, rough=0.7)
    ped_stone = stone_material('PedStone', (0.05, 0.052, 0.06), scale=3.0, rough=0.5)

    # the floor and a rune circle sunk into it
    link(col, cyl('Floor', 14, 0.2, 96, floor_stone, z0=-0.2))
    for r, w in ((2.2, 0.025), (2.42, 0.012), (3.4, 0.02)):
        c = group(link(col, band(f'FloorRing{r}', r - w, r, 0.004, rune, segs=192)), 'runes')
        c.location.z = 0.001
    for k in range(36):
        a = 2 * math.pi * k / 36
        g = box(f'FloorGlyph{k}', (0.16 if k % 3 else 0.32, 0.014, 0.004), rune)
        g.matrix_basis = Matrix.Translation((2.85 * math.cos(a), 2.85 * math.sin(a), 0.002)) @ Matrix.Rotation(a, 4, 'Z')
        group(link(col, g), 'runes')

    # the anvil pedestal: a heavy octagonal column, iron bands, a glowing channel at the top
    link(col, cyl('PedFoot', 0.95, 0.22, 8, ped_stone, bevel=0.03))
    link(col, cyl('PedBody', 0.62, PED_H - 0.42, 8, ped_stone, z0=0.22, bevel=0.02))
    link(col, cyl('PedTop', 0.82, 0.2, 8, ped_stone, z0=PED_H - 0.2, bevel=0.025))
    for z in (0.24, PED_H - 0.24):
        link(col, cyl(f'PedBand{z}', 0.645, 0.05, 8, iron, z0=z - 0.025))
    link(col, cyl('PedRim', 0.84, 0.035, 8, dark_gold, z0=PED_H))
    ch = group(link(col, band('PedChannel', 0.5, 0.55, 0.01, rune, segs=8)), 'runes')
    ch.location.z = PED_H + 0.03
    ch.rotation_euler.z = math.pi / 8

    # the hall: a ring of heavy pillars with glowing slits, the dark beyond
    for k in range(10):
        a = 2 * math.pi * k / 10 + 0.15
        x, y = 7.5 * math.cos(a), 7.5 * math.sin(a)
        p = link(col, cyl(f'Pillar{k}', 0.55, 9.0, 8, wall_stone, bevel=0.03))
        p.location = (x, y, 0)
        base = link(col, cyl(f'PillarFoot{k}', 0.8, 0.5, 8, wall_stone, bevel=0.03))
        base.location = (x, y, 0)
        s = box(f'PillarSlit{k}', (0.03, 0.03, 2.4), rune)
        s.location = (x - 0.56 * math.cos(a), y - 0.56 * math.sin(a), 2.6)
        group(link(col, s), 'runes')

    # the astrolabe and the crystal
    core, heart_mat, core_light = crystal(col)
    rings = [ring_with_runes(col, i, gold, rune) for i in range(3)]
    for r in rings:
        r.location = (0, 0, CORE_Z)
        r.rotation_mode = 'QUATERNION'

    # embers: small hot specks drifting up on periodic paths
    ember_mat = emission('Ember', strength=6.0)
    embers = []
    rnd = random.Random(7)
    for k in range(64):
        bpy.ops.mesh.primitive_ico_sphere_add(subdivisions=1, radius=1)
        e = take(bpy.context.active_object)
        e.name = f'Ember{k}'
        e.data.materials.append(ember_mat)
        group(link(col, e), 'sparks')
        ang = rnd.uniform(0, 2 * math.pi)
        rad = rnd.uniform(0.3, 3.6)
        embers.append({'obj': e, 'x': rad * math.cos(ang), 'y': rad * math.sin(ang), 'phase': rnd.random(),
                       'size': rnd.uniform(0.004, 0.011), 'sway': rnd.uniform(0.05, 0.25), 'seed': rnd.uniform(0, 6.28),
                       'laps': rnd.choice((1, 1, 2))})

    # the shockwave of lock: a flat glowing ring on the floor
    shock_mat = emission('Shock', strength=0.0)
    shock = group(link(col, band('Shock', 0.94, 1.0, 0.004, shock_mat, segs=192)), 'sparks')
    shock.location.z = 0.012

    # light: a cold key from above, warm forge glow from below the frame, rims
    def light(name, kind, loc, energy, color, size=1.0, spot=None):
        d = bpy.data.lights.new(name, kind)
        d.energy = energy
        d.color = color
        if kind == 'AREA':
            d.size = size
        if kind == 'SPOT':
            d.spot_size = math.radians(spot)
            d.spot_blend = 0.8
            d.shadow_soft_size = 0.5
        o = group(link(col, bpy.data.objects.new(name, d)), 'base')
        o.location = loc
        c = o.constraints.new('TRACK_TO')
        c.target = aim
        return o
    aim = link(col, bpy.data.objects.new('Aim', None))
    aim.location = (0, 0, 1.4)
    light('Key', 'SPOT', (1.0, -1.5, 9.5), 2200, (0.7, 0.82, 1.0), spot=30)
    light('RimL', 'AREA', (-3.6, 3.0, 3.4), 650, (0.35, 0.55, 1.0), size=3)
    light('RimR', 'AREA', (3.8, 2.4, 2.4), 520, (1.0, 0.62, 0.32), size=3)
    light('Fill', 'AREA', (-1.2, -5.5, 0.6), 90, (1.0, 0.75, 0.5), size=5)

    world = bpy.data.worlds.new('Dark')
    scene.world = world
    world.lightgroup = 'base'
    world.use_nodes = True
    nt = world.node_tree
    nt.nodes['Background'].inputs['Color'].default_value = (0.001, 0.0014, 0.0024, 1)
    vol = nt.nodes.new('ShaderNodeVolumePrincipled')
    vol.inputs['Density'].default_value = 0.004
    vol.inputs['Anisotropy'].default_value = 0.5
    nt.links.new(vol.outputs['Volume'], nt.nodes['World Output'].inputs['Volume'])

    cam_data = bpy.data.cameras.new('Camera')
    cam_data.lens = LENS
    cam_data.sensor_fit = 'HORIZONTAL'
    cam_data.sensor_width = 36
    cam_data.clip_end = 200
    cam_data.dof.use_dof = True
    cam_data.dof.aperture_fstop = 2.8
    cam_data.dof.focus_object = core
    cam = link(col, bpy.data.objects.new('Camera', cam_data))
    cam.location = CAM_POS
    tgt = link(col, bpy.data.objects.new('CamTarget', None))
    tgt.location = CAM_TARGET
    cam.constraints.new('TRACK_TO').target = tgt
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
    scene.cycles.max_bounces = 8
    scene.cycles.transmission_bounces = 8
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
    for g in ('base',) + GROUPS:
        vl.lightgroups.add(name=g)
    vl.cycles.denoising_store_passes = True
    return scene, {'rings': rings, 'core': core, 'heart': heart_mat, 'core_light': core_light,
                   'embers': embers, 'shock': shock, 'shock_mat': shock_mat, 'rune': rune, 'cam': cam}


# --- animation ----------------------------------------------------------------------

def tilt_q(i):
    return Euler([math.radians(v) for v in SEEK_AXES[i]], 'XYZ').to_quaternion()


def seek_q(i, f):
    """Ring i in seek at frame f (1-based, periodic over 60): its tilt, turned about its own diameter."""
    t = (f - 1) / SHOT_FRAMES['seek']
    spin = Euler((math.radians(SEEK_TURN[i] * t), 0, 0), 'XYZ').to_quaternion()
    return tilt_q(i) @ spin


def face_q():
    """The locked plane: facing the camera, leaning back a little - the rings become an emblem."""
    to_cam = CAM_POS - Vector((0, 0, CORE_Z))
    to_cam.z += 1.2                     # zaklon dozadu: z kamery trochu elipsa, ne placka
    return to_cam.normalized().to_track_quat('Z', 'Y')


def idle_q(i, f):
    """Ring i in the locked plane, turned in it - periodic over idle's 120 frames."""
    t = (f - 1) / SHOT_FRAMES['idle']
    return face_q() @ Euler((0, 0, math.radians(IDLE_TURN[i] * t)), 'XYZ').to_quaternion()


def key_q(obj, f, q):
    obj.rotation_quaternion = q
    obj.keyframe_insert('rotation_quaternion', frame=f)


def key_val(sock_owner, path, f, v):
    setattr(sock_owner, path, v)
    sock_owner.keyframe_insert(path, frame=f)


def embers(S, f, frames, burst=0.0, burst_from=0):
    """Every ember climbs from the floor to 4.5 m `laps` times per loop - periodic by construction."""
    for e in S['embers']:
        ph = (e['phase'] + e['laps'] * (f - 1) / frames) % 1.0
        z = 0.1 + 4.4 * ph
        sway = e['sway'] * math.sin(ph * 6.28 * 2 + e['seed'])
        x, y = e['x'] + sway, e['y'] + sway * 0.6
        if burst > 0 and f >= burst_from:
            # lock: thrown outwards from the core
            k = ease((f - burst_from) / 20)
            d = Vector((x, y, 0)).normalized() if (x or y) else Vector((1, 0, 0))
            x += d.x * burst * k
            y += d.y * burst * k
        s = e['size'] * math.sin(math.pi * ph) ** 0.5
        o = e['obj']
        o.location = (x, y, z)
        o.scale = (s, s, s * 2.2)
        o.keyframe_insert('location', frame=f)
        o.keyframe_insert('scale', frame=f)


def core_pulse(S, f, frames, base=5.0, amp=1.0, flare=0.0):
    heart = S['heart'].node_tree.nodes['Emission'].inputs['Strength']
    v = base + amp * math.sin(2 * math.pi * 2 * (f - 1) / frames) + flare
    heart.default_value = v
    heart.keyframe_insert('default_value', frame=f)
    S['core_light'].energy = 150 * v / base
    S['core_light'].keyframe_insert('energy', frame=f)
    bob = 0.03 * math.sin(2 * math.pi * (f - 1) / frames)
    S['core'].location.z = CORE_Z + bob
    S['core'].keyframe_insert('location', frame=f)
    for r in S['rings']:
        r.location.z = CORE_Z + bob
        r.keyframe_insert('location', frame=f)


def shock_off(S, f):
    s = S['shock_mat'].node_tree.nodes['Emission'].inputs['Strength']
    s.default_value = 0.0
    s.keyframe_insert('default_value', frame=f)


def anim_seek(S):
    n = SHOT_FRAMES['seek']
    for f in range(1, n + 1):
        for i, r in enumerate(S['rings']):
            key_q(r, f, seek_q(i, f))
        embers(S, f, n)
        core_pulse(S, f, n)
        shock_off(S, f)


def anim_idle(S):
    n = SHOT_FRAMES['idle']
    for f in range(1, n + 1):
        for i, r in enumerate(S['rings']):
            key_q(r, f, idle_q(i, f))
        embers(S, f, n)
        core_pulse(S, f, n, base=4.5, amp=0.7)
        shock_off(S, f)


def anim_lock(S):
    n = SHOT_FRAMES['lock']
    a, b = LOCK_SNAP
    for f in range(1, n + 1):
        for i, r in enumerate(S['rings']):
            # seek's turning, speeding up (the seek angle keeps integrating), then into the plane
            t = (f - 1) / 30.0
            extra = SEEK_TURN[i] * (0.9 * t * t)            # degrees added on top of seek speed
            spin = Euler((math.radians(SEEK_TURN[i] * (f - 1) / SHOT_FRAMES['seek'] + extra), 0, 0), 'XYZ').to_quaternion()
            q_seek = tilt_q(i) @ spin
            # where idle is at this moment, so the end runs straight into idle's frame 1
            q_idle = idle_q(i, f - n + SHOT_FRAMES['idle'] + 1) if f < n else idle_q(i, 1)
            k = back_out((f - a) / (b - a), 1.4) if f > a else 0.0
            if k <= 1:
                q = q_seek.slerp(q_idle, k)
            else:
                # the overshoot: a touch past the plane and back
                q = q_idle @ Euler((math.radians((k - 1) * 30 * (1 if i % 2 else -1)), 0, 0), 'XYZ').to_quaternion()
            key_q(r, f, q)
        embers(S, f, SHOT_FRAMES['seek'], burst=1.6, burst_from=LOCK_FLARE)
        flare = 0.0
        if f >= LOCK_FLARE:
            flare = 22.0 * math.exp(-(f - LOCK_FLARE) / 5.0)
        elif f > a:
            flare = 4.0 * (f - a) / (LOCK_FLARE - a)
        core_pulse(S, f, SHOT_FRAMES['idle'], base=4.5, amp=0.7, flare=flare)
        # the shockwave runs out over the floor
        sm = S['shock_mat'].node_tree.nodes['Emission'].inputs['Strength']
        if f >= LOCK_FLARE:
            t = (f - LOCK_FLARE) / (n - LOCK_FLARE)
            rad = 0.6 + 9.0 * (1 - (1 - t) ** 2)
            S['shock'].scale = (rad, rad, 1)
            sm.default_value = 12.0 * (1 - t) ** 1.5
        else:
            S['shock'].scale = (0.5, 0.5, 1)
            sm.default_value = 0.0
        S['shock'].keyframe_insert('scale', frame=f)
        sm.keyframe_insert('default_value', frame=f)
    scene = bpy.context.scene
    scene.render.use_motion_blur = True
    scene.render.motion_blur_shutter = 0.35


def linear_keys():
    for act in bpy.data.actions:
        for fc in getattr(act, 'fcurves', []):
            for kp in fc.keyframe_points:
                kp.interpolation = 'LINEAR'


# --- compositor: base minus magic, magic in channels -----------------------------------

def build_compositor(scene, out_dir):
    ng = bpy.data.node_groups.new('Comp', 'CompositorNodeTree')
    scene.compositing_node_group = ng
    rl = ng.nodes.new('CompositorNodeRLayers')

    def denoised(g):
        dn = ng.nodes.new('CompositorNodeDenoise')
        ng.links.new(rl.outputs[f'Combined_{g}'], dn.inputs['Image'])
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

    groups = {g: denoised(g) for g in GROUPS}
    # zaklad je vlastni skupina (svetla + obloha) - ne Image minus magie: dva zvlast odsumene
    # obrazky se na ostrych hranach run neodectou cisty a zustane duhove zrno
    base = denoised('base')
    comb = ng.nodes.new('CompositorNodeCombineColor')
    for i, g in enumerate(GROUPS):
        ng.links.new(bw(groups[g]), comb.inputs[i])
    fo = ng.nodes.new('CompositorNodeOutputFile')
    fo.directory = out_dir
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
    ng.links.new(rl.outputs['Image'], go.inputs[0])


def main():
    argv = sys.argv[sys.argv.index('--') + 1:] if '--' in sys.argv else []
    ap = argparse.ArgumentParser()
    ap.add_argument('--shot', required=True, choices=sorted(SHOT_FRAMES))
    ap.add_argument('--out', required=True)
    ap.add_argument('--frames', default='')
    ap.add_argument('--scale', type=int, default=100)
    ap.add_argument('--samples', type=int, default=64)
    ap.add_argument('--save', default='')
    a = ap.parse_args(argv)
    a.out = os.path.abspath(a.out)
    os.makedirs(a.out, exist_ok=True)

    scene, S = build_scene(a.samples, a.scale)
    {'seek': anim_seek, 'lock': anim_lock, 'idle': anim_idle}[a.shot](S)
    linear_keys()
    scene.frame_start, scene.frame_end = 1, SHOT_FRAMES[a.shot]
    build_compositor(scene, a.out)

    scene.frame_set(1)
    cam = S['cam']
    core = world_to_camera_view(scene, cam, Vector((0, 0, CORE_Z)))
    meta = {'shot': a.shot, 'fps': FPS, 'frames': SHOT_FRAMES[a.shot], 'width': 1280, 'height': 720,
            'lens': LENS, 'sensor': 36, 'camera': {'pos': list(CAM_POS), 'target': list(CAM_TARGET)},
            'floor_z': FLOOR_Z, 'core': [round(core.x, 5), round(1 - core.y, 5)]}
    if a.shot == 'lock':
        meta['flare'] = round((LOCK_FLARE - 1) / FPS, 3)
    with open(os.path.join(a.out, f'{a.shot}.json'), 'w') as fh:
        json.dump(meta, fh)

    if a.save:
        bpy.ops.wm.save_as_mainfile(filepath=os.path.abspath(a.save))
        print('SAVED', a.save)
        return
    scene.render.filepath = os.path.join(a.out, 'full_')
    scene.render.image_settings.file_format = 'JPEG'
    if a.frames:
        for f in (int(x) for x in a.frames.split(',')):
            scene.frame_start = scene.frame_end = f
            bpy.ops.render.render(animation=True)
            print('FRAME', f)
    else:
        bpy.ops.render.render(animation=True)
    print('DONE')


main()
