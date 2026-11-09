"""The chest - modelled by hand after the client's own chest_generic.png.

Nothing here is taken from the game files (a hard rule of this project): every
part is built from code - a cube with chamfered edges, gold frames swept along
2D paths, the hanging strap, the hexagonal plate and its crystal.

Units are metres, Z is up, the chest's front faces -Y (towards the camera).
Every part is built in chest space with the lid closed; the lid's parts hang
on `LidPivot`, which sits on the back top edge and turns around X.
"""

import math

import bmesh
import bpy
from mathutils import Matrix, Vector

from common import emission, material, place, set_smooth, take

W = 1.0          # the chest is a cube
BODY_H = 0.74    # the body; the lid sits on top of it
LID_H = 0.26
HINGE = (0.0, W / 2, BODY_H)


# --- materials --------------------------------------------------------------

def chest_materials():
    # antique brass rather than shiny yellow gold - like the reference
    gold = material('ChestGold', (0.62, 0.44, 0.19), metal=1.0, rough=0.28)
    gold_dark = material('ChestGoldDark', (0.34, 0.24, 0.10), metal=1.0, rough=0.40)

    # the dark panels: blackened steel with a fine diamond mesh pressed into it
    panel = material('ChestPanel', (0.008, 0.014, 0.018), metal=0.7, rough=0.48)
    nt = panel.node_tree
    bsdf = nt.nodes['Principled BSDF']
    coord = nt.nodes.new('ShaderNodeTexCoord')
    mapping = nt.nodes.new('ShaderNodeMapping')
    mapping.inputs['Rotation'].default_value = (math.radians(45), math.radians(45), math.radians(45))
    mapping.inputs['Scale'].default_value = (40, 40, 40)
    checker = nt.nodes.new('ShaderNodeTexChecker')
    bump = nt.nodes.new('ShaderNodeBump')
    bump.inputs['Strength'].default_value = 0.25
    bump.inputs['Distance'].default_value = 0.002
    nt.links.new(coord.outputs['Object'], mapping.inputs['Vector'])
    nt.links.new(mapping.outputs['Vector'], checker.inputs['Vector'])
    nt.links.new(checker.outputs['Fac'], bump.inputs['Height'])
    nt.links.new(bump.outputs['Normal'], bsdf.inputs['Normal'])

    # the crystal: hextech blue glass that glows from inside
    crystal = material('ChestCrystal', (0.02, 0.35, 0.9), rough=0.08, transmission=0.3, ior=1.6,
                       emit=(0.0, 0.35, 1.0), emit_strength=1.4)
    return {'gold': gold, 'gold_dark': gold_dark, 'panel': panel, 'crystal': crystal}


# --- mesh helpers -----------------------------------------------------------

def ribbon(name, pts, width, depth, mat, closed=False, bevel=0.006):
    """A raised strip swept along a 2D polyline: `width` across, `depth` off the surface.

    The points are in the face's own plane (x right, y up); the strip stands
    on z = 0 and rises to z = depth. Corners are mitred.
    """
    n = len(pts)
    left, right = [], []
    for i in range(n):
        p = Vector(pts[i])
        tans = []
        if closed or i > 0:
            tans.append((p - Vector(pts[i - 1])).normalized())
        if closed or i < n - 1:
            tans.append((Vector(pts[(i + 1) % n]) - p).normalized())
        t = (tans[0] + tans[1]).normalized() if len(tans) > 1 else tans[0]
        nrm = Vector((-t.y, t.x))
        k = 1.0
        if len(tans) > 1:
            k = 1.0 / max(0.35, nrm.dot(Vector((-tans[0].y, tans[0].x))))
        left.append(p + nrm * width / 2 * k)
        right.append(p - nrm * width / 2 * k)

    bm = bmesh.new()
    lb = [bm.verts.new((v.x, v.y, 0)) for v in left]
    rb = [bm.verts.new((v.x, v.y, 0)) for v in right]
    lt = [bm.verts.new((v.x, v.y, depth)) for v in left]
    rt = [bm.verts.new((v.x, v.y, depth)) for v in right]
    for i in (range(n) if closed else range(n - 1)):
        j = (i + 1) % n
        bm.faces.new((lt[i], rt[i], rt[j], lt[j]))
        bm.faces.new((lb[i], lt[i], lt[j], lb[j]))
        bm.faces.new((rb[j], rt[j], rt[i], rb[i]))
    if not closed:
        bm.faces.new((lb[0], rb[0], rt[0], lt[0]))
        bm.faces.new((lt[-1], rt[-1], rb[-1], lb[-1]))
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    me = bpy.data.meshes.new(name)
    bm.to_mesh(me)
    bm.free()
    obj = bpy.data.objects.new(name, me)
    obj.data.materials.append(mat)
    if bevel:
        mod = obj.modifiers.new('bevel', 'BEVEL')
        mod.width = bevel
        mod.segments = 2
        mod.limit_method = 'ANGLE'
    return obj


def u_path(half, top, bottom, radius, seg=20):
    """A U: down the left arm, round the bottom, up the right arm."""
    cy = bottom + radius
    pts = [(-half, top), (-half, cy)]
    for i in range(1, seg):
        a = math.pi + math.pi * i / seg
        pts.append((half * math.cos(a), cy + radius * math.sin(a)))
    pts += [(half, cy), (half, top)]
    return pts


def rect_path(w, h, cx=0.0, cy=0.0):
    return [(cx - w / 2, cy - h / 2), (cx + w / 2, cy - h / 2), (cx + w / 2, cy + h / 2), (cx - w / 2, cy + h / 2)]


def hex_path(r, cx=0.0, cy=0.0, rot=math.pi / 2):
    return [(cx + r * math.cos(rot + i * math.pi / 3), cy + r * math.sin(rot + i * math.pi / 3)) for i in range(6)]


def face(side, z_center, out=W / 2):
    """Matrix from a face's 2D plane (x right, y up, z outwards) to chest space.
    `out` is how far the plane sits from the chest's centre axis."""
    if side == 'front':
        return Matrix(((1, 0, 0, 0), (0, 0, -1, -out), (0, 1, 0, z_center), (0, 0, 0, 1)))
    if side == 'back':
        return Matrix(((-1, 0, 0, 0), (0, 0, 1, out), (0, 1, 0, z_center), (0, 0, 0, 1)))
    if side == 'left':
        return Matrix(((0, 0, -1, -out), (-1, 0, 0, 0), (0, 1, 0, z_center), (0, 0, 0, 1)))
    if side == 'right':
        return Matrix(((0, 0, 1, out), (1, 0, 0, 0), (0, 1, 0, z_center), (0, 0, 0, 1)))
    if side == 'top':
        return Matrix(((1, 0, 0, 0), (0, 1, 0, 0), (0, 0, 1, z_center), (0, 0, 0, 1)))
    raise ValueError(side)


def chamfered_box(name, w, d, h, chamfer, mat):
    bpy.ops.mesh.primitive_cube_add(size=1)
    obj = take(bpy.context.active_object)
    obj.name = name
    obj.data.transform(Matrix.Diagonal((w, d, h, 1)))
    mod = obj.modifiers.new('chamfer', 'BEVEL')
    mod.width = chamfer
    mod.segments = 3
    obj.data.materials.append(mat)
    set_smooth(obj)
    return obj


# --- the chest --------------------------------------------------------------

def build_chest(col):
    """Returns a dict: root, pivot (the lid hinge, turns around X), seam (the
    glow between body and lid), core (the light inside)."""
    m = chest_materials()
    root = place(col, bpy.data.objects.new('Chest', None))
    pivot = place(col, bpy.data.objects.new('LidPivot', None), Matrix.Translation(HINGE), root)
    lid = dict(parent=pivot, pivot=HINGE)

    def put(obj, matrix, on_lid=False):
        if on_lid:
            return place(col, obj, matrix, **lid)
        return place(col, obj, matrix, root)

    # --- the body ---
    put(chamfered_box('ChestBody', W, W, BODY_H, 0.03, m['panel']), Matrix.Translation((0, 0, BODY_H / 2)))
    zc = BODY_H / 2
    for side in ('front', 'back', 'left', 'right'):
        put(ribbon(f'Border_{side}', rect_path(W - 0.06, BODY_H - 0.05), 0.045, 0.022, m['gold'], closed=True), face(side, zc))
        top = BODY_H / 2 - 0.025
        put(ribbon(f'U_{side}', u_path(0.33, top, -BODY_H / 2 + 0.07, 0.22), 0.085, 0.034, m['gold']), face(side, zc))
        put(ribbon(f'Uin_{side}', u_path(0.225, top, -BODY_H / 2 + 0.17, 0.15), 0.026, 0.03, m['gold_dark']), face(side, zc))

    # gold corner posts
    for sx in (-1, 1):
        for sy in (-1, 1):
            put(chamfered_box('Post', 0.075, 0.075, BODY_H, 0.012, m['gold']),
                Matrix.Translation((sx * (W / 2 - 0.012), sy * (W / 2 - 0.012), BODY_H / 2)))

    # the glow between body and lid, and the light waiting inside (the magic layer)
    seam = put(chamfered_box('LidSeam', W - 0.04, W - 0.04, 0.012, 0.0, emission('SeamGlow', strength=0.0)),
               Matrix.Translation((0, 0, BODY_H + 0.002)))
    core = put(chamfered_box('ChestCore', W - 0.1, W - 0.1, 0.01, 0.0, emission('CoreGlow', strength=0.0)),
               Matrix.Translation((0, 0, BODY_H - 0.02)))

    # --- the lid (closed rest pose, chest space) ---
    lz = BODY_H + LID_H / 2
    put(chamfered_box('LidBox', W + 0.03, W + 0.03, LID_H, 0.03, m['panel']), Matrix.Translation((0, 0, lz)), True)
    lo = W / 2 + 0.015
    for side in ('front', 'back', 'left', 'right'):
        put(ribbon(f'LidBorder_{side}', rect_path(W - 0.02, LID_H - 0.045), 0.045, 0.022, m['gold'], closed=True),
            face(side, lz, lo), True)
        for sx in (-1, 1):
            put(ribbon(f'LidArm_{side}', [(sx * 0.33, -LID_H / 2 + 0.015), (sx * 0.33, LID_H / 2 - 0.03)], 0.085, 0.034,
                       m['gold']), face(side, lz, lo), True)
    tz = BODY_H + LID_H
    put(ribbon('LidTopBorder', rect_path(W - 0.03, W - 0.03), 0.05, 0.024, m['gold'], closed=True), face('top', tz), True)
    put(ribbon('LidTopRing', rect_path(0.62, 0.62), 0.07, 0.03, m['gold'], closed=True), face('top', tz), True)
    put(ribbon('LidTopHex', hex_path(0.15, rot=0), 0.045, 0.04, m['gold'], closed=True), face('top', tz), True)
    for k in range(4):
        a = math.pi / 4 + k * math.pi / 2
        put(ribbon('LidTopRay', [(0.2 * math.cos(a), 0.2 * math.sin(a)), (0.4 * math.cos(a), 0.4 * math.sin(a))], 0.04, 0.026,
                   m['gold_dark']), face('top', tz), True)

    # the hinge on the top front edge of the lid: a bar with two knuckles
    so = W / 2 + 0.036            # the strap sits in front of the U frames
    hinge_z = BODY_H + LID_H - 0.035
    for x, length, r in ((0, 0.30, 0.03), (-0.1, 0.07, 0.042), (0.1, 0.07, 0.042)):
        bpy.ops.mesh.primitive_cylinder_add(radius=r, depth=length, vertices=28)
        knuckle = take(bpy.context.active_object)
        knuckle.name = 'Hinge'
        knuckle.data.transform(Matrix.Rotation(math.radians(90), 4, 'Y'))
        mod = knuckle.modifiers.new('bevel', 'BEVEL')
        mod.width = 0.006
        mod.segments = 2
        knuckle.data.materials.append(m['gold'])
        set_smooth(knuckle)
        put(knuckle, Matrix.Translation((x, -so - 0.035, hinge_z)), True)

    # the strap: a wide tongue from the hinge down over lid and body, the crystal plate at its end
    plate_z = 0.42
    fz = BODY_H / 2
    strap_top = hinge_z - fz
    strap_end = plate_z - fz + 0.12
    put(ribbon('Strap', [(0, strap_top), (0, strap_end)], 0.24, 0.035, m['gold']), face('front', fz, so), True)
    for sx in (-1, 1):
        put(ribbon('StrapGroove', [(sx * 0.07, strap_top - 0.05), (sx * 0.07, strap_end + 0.02)], 0.016, 0.041,
                   m['gold_dark'], bevel=0.002), face('front', fz, so), True)
    # the plate: a gold hexagon with a raised rim
    put(ribbon('PlateRing', hex_path(0.2, 0, plate_z - fz), 0.06, 0.07, m['gold'], closed=True), face('front', fz, so), True)
    bpy.ops.mesh.primitive_cylinder_add(radius=0.2, depth=0.03, vertices=6)
    plate = take(bpy.context.active_object)
    plate.name = 'Plate'
    plate.data.transform(Matrix.Rotation(math.radians(90), 4, 'X') @ Matrix.Rotation(math.radians(30), 4, 'Z'))
    plate.data.materials.append(m['panel'])
    put(plate, Matrix.Translation((0, -so - 0.03, plate_z)), True)

    # the crystal: a thick hexagonal ring with a gap at the lower right, like the original
    ring = hex_path(0.105, 0, 0)
    gap = [ring[i] for i in (4, 5, 0, 1, 2, 3)]          # start after the gap, go round
    gap = [(x * 0.82 + 0.0, y) for x, y in gap]
    crystal = ribbon('Crystal', gap, 0.06, 0.06, m['crystal'], closed=False, bevel=0.012)
    put(crystal, face('front', plate_z, so + 0.04), True)
    bpy.ops.mesh.primitive_cylinder_add(radius=0.045, depth=0.05, vertices=6)
    heart = take(bpy.context.active_object)
    heart.name = 'CrystalHeart'
    heart.data.transform(Matrix.Rotation(math.radians(90), 4, 'X'))
    heart.data.materials.append(m['crystal'])
    put(heart, Matrix.Translation((0, -so - 0.06, plate_z)), True)

    veins = build_veins(col, put)
    return {'root': root, 'pivot': pivot, 'seam': seam, 'core': core, 'crystal': crystal, 'veins': veins}


VEIN_GROUPS = ('vein1', 'vein2', 'vein3')


def build_veins(col, put):
    """Glowing circuits in the panels, in three tiers that light up with the rarity:
    1 (EPIC+) a light inside the U and round the plate, 2 (LEGENDARY+) a dense
    circuit to the edges and on the lid, 3 (MYTHIC+) the whole frame burns.
    Each tier is its own light group, so the browser can switch them on one by one.
    Returns {tier: [objects]}."""
    mats = {t: emission(f'VeinGlow{t}', strength=5.0) for t in (1, 2, 3)}
    out = {1: [], 2: [], 3: []}

    def vein(tier, pts, w, F, closed=False, lid=False):
        obj = ribbon(f'Vein{tier}', pts, w, 0.005, mats[tier], closed=closed, bevel=0)
        obj.lightgroup = VEIN_GROUPS[tier - 1]
        put(obj, F, lid)
        out[tier].append(obj)

    zc = BODY_H / 2
    lz = BODY_H + LID_H / 2
    for side in ('front', 'back', 'left', 'right'):
        F = face(side, zc, W / 2 + 0.002)
        vein(1, u_path(0.175, zc - 0.04, -zc + 0.235, 0.115), 0.026, F)
        vein(1, u_path(0.29, zc - 0.04, -zc + 0.115, 0.19), 0.016, F)
        for sx in (-1, 1):
            for y, drop in ((0.20, 0.05), (0.08, -0.05), (-0.04, 0.05), (-0.16, -0.05), (-0.27, 0.0)):
                vein(2, [(sx * 0.385, y), (sx * 0.415, y), (sx * 0.415, y - drop), (sx * 0.455, y - drop)], 0.014, F)
                vein(2, rect_path(0.026, 0.026, sx * 0.455, y - drop), 0.009, F, closed=True)
            vein(2, [(sx * 0.07, -zc + 0.06), (sx * 0.2, -zc + 0.06), (sx * 0.26, -zc + 0.11)], 0.014, F)
        vein(2, [(-0.06, -zc + 0.2), (0.06, -zc + 0.2)], 0.014, F)
        vein(3, rect_path(W - 0.12, BODY_H - 0.11), 0.02, F, closed=True)
        vein(3, u_path(0.385, zc - 0.03, -zc + 0.02, 0.27), 0.012, F)
        FL = face(side, lz, W / 2 + 0.017)
        vein(3, rect_path(W - 0.08, LID_H - 0.1), 0.016, FL, closed=True, lid=True)
        vein(2, [(-0.25, 0), (-0.06, 0)], 0.014, FL, lid=True)
        vein(2, [(0.06, 0), (0.25, 0)], 0.014, FL, lid=True)
    T = face('top', BODY_H + LID_H + 0.002)
    vein(1, hex_path(0.2, rot=0), 0.02, T, closed=True, lid=True)
    vein(3, rect_path(0.8, 0.8), 0.018, T, closed=True, lid=True)
    for k in range(8):
        a = k * math.pi / 4
        vein(2, [(0.24 * math.cos(a), 0.24 * math.sin(a)), (0.36 * math.cos(a), 0.36 * math.sin(a))], 0.014, T, lid=True)
    return out
