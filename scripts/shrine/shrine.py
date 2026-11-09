"""The shrine around the chest: a round stepped dais in a ring of pillars, a
hexagonal pedestal, a rune circle in the floor, crystals on the pillars and
stones floating in the air, all in a thin fog.

Everything that should take the rarity colour (the runes, the pillar
crystals, the beam, the shockwave) emits plain white and sits in the light
group 'magic'. The browser tints that layer - one video for every rarity.
"""

import math
import random

import bmesh
import bpy
from mathutils import Matrix, Vector

from chest import hex_path, ribbon
from common import emission, material, place, set_smooth, take

MAGIC = 'magic'
PILLARS = 8
PILLAR_R = 6.6
STEP_RADII = (3.6, 3.05, 2.5)
STEP_H = 0.17
PEDESTAL_H = 0.42
DAIS_TOP = STEP_H * len(STEP_RADII)
CHEST_Z = DAIS_TOP + PEDESTAL_H


def magic(obj):
    obj.lightgroup = MAGIC
    return obj


def stone_material(name, base, scale=1.6, rough=0.55):
    """Dark stone cut into irregular tiles (Voronoi edges as grooves), a little wet."""
    m = material(name, base, rough=rough)
    nt = m.node_tree
    bsdf = nt.nodes['Principled BSDF']
    coord = nt.nodes.new('ShaderNodeTexCoord')
    vor = nt.nodes.new('ShaderNodeTexVoronoi')
    vor.feature = 'DISTANCE_TO_EDGE'
    vor.inputs['Scale'].default_value = scale
    ramp = nt.nodes.new('ShaderNodeMapRange')
    ramp.inputs['From Min'].default_value = 0.0
    ramp.inputs['From Max'].default_value = 0.03
    noise = nt.nodes.new('ShaderNodeTexNoise')
    noise.inputs['Scale'].default_value = 9.0
    bump = nt.nodes.new('ShaderNodeBump')
    bump.inputs['Strength'].default_value = 0.35
    nt.links.new(coord.outputs['Object'], vor.inputs['Vector'])
    nt.links.new(coord.outputs['Object'], noise.inputs['Vector'])
    nt.links.new(vor.outputs['Distance'], ramp.inputs['Value'])
    mix = nt.nodes.new('ShaderNodeMath')
    mix.operation = 'MULTIPLY'
    nt.links.new(ramp.outputs['Result'], mix.inputs[0])
    nt.links.new(noise.outputs['Fac'], mix.inputs[1])
    nt.links.new(mix.outputs['Value'], bump.inputs['Height'])
    nt.links.new(bump.outputs['Normal'], bsdf.inputs['Normal'])
    # the grooves are darker and rougher than the tiles
    rough_mix = nt.nodes.new('ShaderNodeMapRange')
    rough_mix.inputs['To Min'].default_value = 0.9
    rough_mix.inputs['To Max'].default_value = rough
    nt.links.new(ramp.outputs['Result'], rough_mix.inputs['Value'])
    nt.links.new(rough_mix.outputs['Result'], bsdf.inputs['Roughness'])
    return m


def cylinder(name, r, h, verts, mat, z0=0.0, smooth=True, bevel=0.0):
    bpy.ops.mesh.primitive_cylinder_add(radius=r, depth=h, vertices=verts)
    obj = take(bpy.context.active_object)
    obj.name = name
    obj.data.transform(Matrix.Translation((0, 0, h / 2 + z0)))
    obj.data.materials.append(mat)
    if smooth:
        set_smooth(obj)
    if bevel:
        mod = obj.modifiers.new('bevel', 'BEVEL')
        mod.width = bevel
        mod.segments = 2
        mod.limit_method = 'ANGLE'
    return obj


def ring_mesh(name, r_in, r_out, z, segs, mat):
    """A flat ring on the floor (for the runes and the shockwave)."""
    bm = bmesh.new()
    inner, outer = [], []
    for i in range(segs):
        a = 2 * math.pi * i / segs
        inner.append(bm.verts.new((r_in * math.cos(a), r_in * math.sin(a), z)))
        outer.append(bm.verts.new((r_out * math.cos(a), r_out * math.sin(a), z)))
    for i in range(segs):
        j = (i + 1) % segs
        bm.faces.new((inner[i], outer[i], outer[j], inner[j]))
    me = bpy.data.meshes.new(name)
    bm.to_mesh(me)
    bm.free()
    obj = bpy.data.objects.new(name, me)
    obj.data.materials.append(mat)
    return obj


def rock(name, size, seed, mat):
    """A floating stone: an icosphere pushed out of shape by noise."""
    bpy.ops.mesh.primitive_ico_sphere_add(subdivisions=1, radius=size)
    obj = take(bpy.context.active_object)
    obj.name = name
    rnd = random.Random(seed)
    # a broken-off chunk: every vertex pushed in or out, flat shaded, so the facets read
    for v in obj.data.vertices:
        v.co *= 0.65 + rnd.random() * 0.6
    obj.data.transform(Matrix.Diagonal((1.0, 0.7 + rnd.random() * 0.4, 0.5 + rnd.random() * 0.3, 1)))
    mod = obj.modifiers.new('bevel', 'BEVEL')
    mod.width = size * 0.04
    obj.data.materials.append(mat)
    return obj


def build_shrine(col):
    stone = stone_material('Stone', (0.030, 0.034, 0.042), scale=1.2, rough=0.38)
    stone_light = stone_material('StoneLight', (0.060, 0.064, 0.072), scale=2.4, rough=0.6)
    gold = bpy.data.materials['ChestGold']
    gold_dark = bpy.data.materials['ChestGoldDark']

    out = {'runes': [], 'pillar_crystals': [], 'rocks': []}

    # the floor, far out into the dark
    place(col, cylinder('Floor', 30, 0.2, 96, stone, z0=-0.2))

    # the stepped dais with gold inlays on each step's edge
    z = 0.0
    for i, r in enumerate(STEP_RADII):
        place(col, cylinder(f'Step{i}', r, STEP_H, 96, stone_light, z0=z, bevel=0.015))
        place(col, ribbon(f'StepInlay{i}', [(r * math.cos(a), r * math.sin(a)) for a in
                                             (2 * math.pi * k / 96 for k in range(96))], 0.035, 0.008,
                          gold_dark, closed=True, bevel=0.0), Matrix.Translation((0, 0, z + STEP_H)) @ Matrix.Scale(0.985, 4))
        z += STEP_H

    # the magic circle on the dais: two layers that turn against each other (white -> tinted in the browser)
    rune_mat = emission('RuneGlow', strength=1.0)
    out['circle_outer'], out['circle_inner'] = magic_circle(col, rune_mat)

    # the joints between the stones glow - strongest by the dais, fading into the dark
    out['grout'] = []
    grout_floor = additive_material('GroutGlowFloor', 1.2)
    grout_step = additive_material('GroutGlowStep', 2.4)
    for name, r_out, r_in, z, mat in (('FloorGlow', 14.0, 3.6, 0.004, grout_floor),
                                      ('StepGlow0', 3.55, 3.05, STEP_H + 0.004, grout_step),
                                      ('StepGlow1', 3.0, 2.5, 2 * STEP_H + 0.004, grout_step),
                                      ('StepGlow2', 2.46, 0.0, DAIS_TOP + 0.004, grout_step)):
        out['grout'].append(place(col, magic(disc(name, r_out, r_in, z, mat))))

    # the hexagonal pedestal the chest stands on
    ped = cylinder('Pedestal', 0.92, PEDESTAL_H, 6, stone_light, z0=DAIS_TOP, smooth=False, bevel=0.02)
    ped.data.transform(Matrix.Rotation(math.radians(30), 4, 'Z'))
    place(col, ped)
    for dz, w in ((PEDESTAL_H - 0.004, 0.05), (0.06, 0.04)):
        place(col, ribbon('PedestalTrim', hex_path(0.9, rot=0), w, 0.02, gold, closed=True),
              Matrix.Translation((0, 0, DAIS_TOP + dz)))

    # the pillars, each crowned by a floating crystal
    crystal_mat = emission('PillarGlow', strength=1.0)
    for k in range(PILLARS):
        a = 2 * math.pi * k / PILLARS + math.pi / PILLARS
        x, y = PILLAR_R * math.cos(a), PILLAR_R * math.sin(a)
        at = Matrix.Translation((x, y, 0))
        place(col, cylinder('PillarBase', 0.62, 0.35, 8, stone_light, smooth=False, bevel=0.02), at)
        place(col, cylinder('PillarShaft', 0.36, 4.6, 20, stone, z0=0.35, smooth=False), at)
        place(col, cylinder('PillarRing', 0.42, 0.08, 32, gold, z0=0.35), at)
        place(col, cylinder('PillarRing', 0.42, 0.08, 32, gold, z0=4.85), at)
        place(col, cylinder('PillarCap', 0.66, 0.3, 8, stone_light, z0=4.95, smooth=False, bevel=0.02), at)
        bpy.ops.mesh.primitive_cone_add(vertices=6, radius1=0.2, radius2=0.0, depth=0.5)
        top = take(bpy.context.active_object)
        bpy.ops.mesh.primitive_cone_add(vertices=6, radius1=0.2, radius2=0.0, depth=0.32)
        bottom = take(bpy.context.active_object)
        bottom.data.transform(Matrix.Rotation(math.pi, 4, 'X') @ Matrix.Translation((0, 0, 0.16)))
        top.data.transform(Matrix.Translation((0, 0, 0.25)))
        bm = bmesh.new()
        bm.from_mesh(top.data)
        bm.from_mesh(bottom.data)
        me = bpy.data.meshes.new('PillarCrystal')
        bm.to_mesh(me)
        bm.free()
        gem = magic(bpy.data.objects.new('PillarCrystal', me))
        gem.data.materials.append(crystal_mat)
        out['pillar_crystals'].append(place(col, gem, Matrix.Translation((x, y, 5.75))))

    # floating stones around the dais
    rock_mat = stone_material('RockStone', (0.022, 0.024, 0.028), scale=3.0, rough=0.8)
    rnd = random.Random(3)
    for k in range(7):
        a = 2 * math.pi * k / 7 + rnd.random() * 0.4
        r = 3.6 + rnd.random() * 0.9
        z = 1.5 + rnd.random() * 1.6
        obj = place(col, rock(f'Rock{k}', 0.14 + rnd.random() * 0.2, k, rock_mat))
        obj.location = (r * math.cos(a), r * math.sin(a), z)
        obj.rotation_euler = (rnd.random() * 6, rnd.random() * 6, rnd.random() * 6)
        out['rocks'].append((obj, Vector(obj.location), rnd.random() * 6.28))

    # the beam of light out of the opened chest: a soft cone, brightest along its axis.
    # Transparent PLUS emission - it only ever adds light. (Mixing them made the
    # unlit beam an opaque black line through the scene.)
    beam_mat = bpy.data.materials.new('BeamGlow')
    beam_mat.use_nodes = True
    nt = beam_mat.node_tree
    nt.nodes.clear()
    o = nt.nodes.new('ShaderNodeOutputMaterial')
    em = nt.nodes.new('ShaderNodeEmission')
    tr = nt.nodes.new('ShaderNodeBsdfTransparent')
    add = nt.nodes.new('ShaderNodeAddShader')
    lw = nt.nodes.new('ShaderNodeLayerWeight')
    lw.inputs['Blend'].default_value = 0.35
    ramp = nt.nodes.new('ShaderNodeMapRange')
    ramp.inputs['From Min'].default_value = 0.0
    ramp.inputs['From Max'].default_value = 0.75
    ramp.inputs['To Min'].default_value = 1.0
    ramp.inputs['To Max'].default_value = 0.0
    soft = nt.nodes.new('ShaderNodeMath')
    soft.operation = 'POWER'
    soft.inputs[1].default_value = 2.5
    strength = nt.nodes.new('ShaderNodeMath')
    strength.operation = 'MULTIPLY'
    strength.inputs[1].default_value = 0.0
    nt.links.new(lw.outputs['Facing'], ramp.inputs['Value'])
    nt.links.new(ramp.outputs['Result'], soft.inputs[0])
    nt.links.new(soft.outputs['Value'], strength.inputs[0])
    nt.links.new(strength.outputs['Value'], em.inputs['Strength'])
    nt.links.new(tr.outputs['BSDF'], add.inputs[0])
    nt.links.new(em.outputs['Emission'], add.inputs[1])
    nt.links.new(add.outputs['Shader'], o.inputs['Surface'])
    bpy.ops.mesh.primitive_cone_add(vertices=48, radius1=0.42, radius2=1.4, depth=14, end_fill_type='NOTHING')
    beam = take(bpy.context.active_object)
    beam.name = 'Beam'
    beam.data.transform(Matrix.Translation((0, 0, 7)))
    beam.data.materials.append(beam_mat)
    set_smooth(beam)
    out['beam'] = place(col, magic(beam), Matrix.Translation((0, 0, CHEST_Z + 0.75)))
    out['beam_strength'] = strength.inputs[1]

    # sparks: they hover around the chest while it charges and rise in the beam once it opens
    mote_mat = emission('MoteGlow', strength=0.0)
    out['motes'] = []
    rnd = random.Random(11)
    for k in range(90):
        bpy.ops.mesh.primitive_ico_sphere_add(subdivisions=1, radius=0.008 + rnd.random() * 0.012)
        mote = magic(take(bpy.context.active_object))
        mote.name = 'Mote'
        mote.data.materials.append(mote_mat)
        place(col, mote)
        out['motes'].append((mote, rnd.random(), rnd.random(), rnd.random()))
    out['mote_strength'] = mote_mat.node_tree.nodes['Emission'].inputs['Strength']

    # the shockwave ring that runs over the dais when the lid blows off
    shock_mat = emission('ShockGlow', strength=0.0)
    out['shock'] = place(col, magic(ring_mesh('Shock', 0.975, 1.0, DAIS_TOP + 0.02, 160, shock_mat)))
    out['shock_strength'] = shock_mat.node_tree.nodes['Emission'].inputs['Strength']
    out['rune_strength'] = rune_mat.node_tree.nodes['Emission'].inputs['Strength']
    out['crystal_strength'] = crystal_mat.node_tree.nodes['Emission'].inputs['Strength']
    out['grout_strength'] = [next(n for n in bpy.data.materials[m].node_tree.nodes if n.label == 'strength').inputs[1]
                             for m in ('GroutGlowFloor', 'GroutGlowStep')]
    return out


def additive_material(name, scale):
    """Light only along the stones' joints (Voronoi edges at the stone material's scale), fading with
    the distance from the dais. Transparent plus emission: it only ever adds light."""
    m = bpy.data.materials.new(name)
    m.use_nodes = True
    nt = m.node_tree
    nt.nodes.clear()
    tc = nt.nodes.new('ShaderNodeTexCoord')
    vor = nt.nodes.new('ShaderNodeTexVoronoi')
    vor.feature = 'DISTANCE_TO_EDGE'
    vor.inputs['Scale'].default_value = scale
    nt.links.new(tc.outputs['Object'], vor.inputs['Vector'])

    def mapr(src, a, b, c, d):
        n = nt.nodes.new('ShaderNodeMapRange')
        n.clamp = True
        n.inputs['From Min'].default_value = a
        n.inputs['From Max'].default_value = b
        n.inputs['To Min'].default_value = c
        n.inputs['To Max'].default_value = d
        nt.links.new(src, n.inputs['Value'])
        return n.outputs['Result']

    def op(kind, x, y):
        n = nt.nodes.new('ShaderNodeMath')
        n.operation = kind
        for i, v in enumerate((x, y)):
            if isinstance(v, (int, float)):
                n.inputs[i].default_value = v
            else:
                nt.links.new(v, n.inputs[i])
        return n.outputs[0]

    line = mapr(vor.outputs['Distance'], 0.0, 0.028, 1, 0)
    ln = nt.nodes.new('ShaderNodeVectorMath')
    ln.operation = 'LENGTH'
    nt.links.new(tc.outputs['Object'], ln.inputs[0])
    fall = op('POWER', mapr(ln.outputs['Value'], 2.0, 11.0, 1, 0), 1.8)
    em = nt.nodes.new('ShaderNodeEmission')
    em.inputs['Strength'].default_value = 1.0
    nt.links.new(op('MULTIPLY', line, fall), em.inputs['Strength'])
    strength = nt.nodes.new('ShaderNodeMath')
    strength.operation = 'MULTIPLY'
    strength.label = 'strength'
    strength.inputs[1].default_value = 1.0
    nt.links.new(em.inputs['Strength'].links[0].from_socket, strength.inputs[0])
    nt.links.new(strength.outputs[0], em.inputs['Strength'])
    tr = nt.nodes.new('ShaderNodeBsdfTransparent')
    add = nt.nodes.new('ShaderNodeAddShader')
    o = nt.nodes.new('ShaderNodeOutputMaterial')
    nt.links.new(tr.outputs[0], add.inputs[0])
    nt.links.new(em.outputs[0], add.inputs[1])
    nt.links.new(add.outputs[0], o.inputs['Surface'])
    return m


def disc(name, r_out, r_in, z, mat, seg=128):
    bm = bmesh.new()
    outer = [bm.verts.new((r_out * math.cos(2 * math.pi * i / seg), r_out * math.sin(2 * math.pi * i / seg), z)) for i in range(seg)]
    if r_in <= 0:
        bm.faces.new(outer)
    else:
        inner = [bm.verts.new((r_in * math.cos(2 * math.pi * i / seg), r_in * math.sin(2 * math.pi * i / seg), z)) for i in range(seg)]
        for i in range(seg):
            j = (i + 1) % seg
            bm.faces.new((inner[i], outer[i], outer[j], inner[j]))
    me = bpy.data.meshes.new(name)
    bm.to_mesh(me)
    bm.free()
    obj = bpy.data.objects.new(name, me)
    obj.data.materials.append(mat)
    return obj


def magic_circle(col, mat):
    """Two layers: rings, ticks and small circles outside (12-fold, so a 30 degree turn
    loops seamlessly); a hexagram inside (6-fold, a 60 degree turn loops)."""
    def circle(r, n=160):
        return [(r * math.cos(2 * math.pi * i / n), r * math.sin(2 * math.pi * i / n)) for i in range(n)]

    def joined(name, parts):
        bm = bmesh.new()
        for p in parts:
            bm.from_mesh(p.data)
            bpy.data.meshes.remove(p.data)
        me = bpy.data.meshes.new(name)
        bm.to_mesh(me)
        bm.free()
        obj = magic(bpy.data.objects.new(name, me))
        obj.data.materials.append(mat)
        place(col, obj, Matrix.Translation((0, 0, DAIS_TOP + 0.007)))
        return obj

    outer = [ribbon('c', circle(2.32), 0.035, 0.002, mat, closed=True, bevel=0),
             ribbon('c', circle(2.2), 0.012, 0.002, mat, closed=True, bevel=0),
             ribbon('c', circle(1.98), 0.02, 0.002, mat, closed=True, bevel=0)]
    for k in range(48):
        a = 2 * math.pi * k / 48
        ln = 0.1 if k % 4 else 0.18
        outer.append(ribbon('c', [(2.2 * math.cos(a), 2.2 * math.sin(a)), ((2.2 - ln) * math.cos(a), (2.2 - ln) * math.sin(a))],
                            0.014, 0.002, mat, bevel=0))
    for k in range(12):
        a = 2 * math.pi * k / 12 + 0.13
        cx, cy = 2.09 * math.cos(a), 2.09 * math.sin(a)
        outer.append(ribbon('c', [(cx + 0.055 * math.cos(t), cy + 0.055 * math.sin(t)) for t in (2 * math.pi * i / 24 for i in range(24))],
                            0.012, 0.002, mat, closed=True, bevel=0))
    inner = [ribbon('c', circle(1.5), 0.026, 0.002, mat, closed=True, bevel=0),
             ribbon('c', circle(1.02), 0.016, 0.002, mat, closed=True, bevel=0)]
    for rot in (math.pi / 2, -math.pi / 2):
        tri = [(1.5 * math.cos(rot + i * 2 * math.pi / 3), 1.5 * math.sin(rot + i * 2 * math.pi / 3)) for i in range(3)]
        inner.append(ribbon('c', tri, 0.022, 0.002, mat, closed=True, bevel=0))
    for k in range(6):
        a = math.pi / 2 + k * math.pi / 3
        cx, cy = 1.5 * math.cos(a), 1.5 * math.sin(a)
        inner.append(ribbon('c', [(cx + 0.11 * math.cos(t), cy + 0.11 * math.sin(t)) for t in (2 * math.pi * i / 28 for i in range(28))],
                            0.018, 0.002, mat, closed=True, bevel=0))
    return joined('CircleOuter', outer), joined('CircleInner', inner)
