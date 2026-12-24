"""Other containers for the dynamic shrine: a capsule and an orb.

Own designs, built from code like the chest (nothing from the game files).
They give render.py the same parts as build_chest() - root, pivot (the part that
comes off), seam, core, crystal, veins in three tiers - plus where their mouth and
centre are and how the opening part moves (`pose`).

Units are metres, Z up, the front faces -Y. The bottom sits at z = 0 of the root.
"""

import math

import bmesh
import bpy
from mathutils import Matrix, Vector

from chest import VEIN_GROUPS, chest_materials
from common import emission, place, set_smooth, take


# --- mesh helpers -----------------------------------------------------------

def lathe(name, prof, mat, seg=72, a0=0.0, a1=2 * math.pi, smooth=True):
    """A surface of revolution: `prof` is a list of (r, z) from bottom to top.
    a0..a1 is the angle span; the full circle closes on itself."""
    full = abs(a1 - a0 - 2 * math.pi) < 1e-6
    n = seg if full else seg + 1
    bm = bmesh.new()
    rows = []
    for r, z in prof:
        r = max(r, 0.0008)          # no ring of radius 0 - a face can't repeat a vertex
        row = []
        for j in range(n):
            a = a0 + (a1 - a0) * j / seg
            row.append(bm.verts.new((r * math.cos(a), r * math.sin(a), z)))
        rows.append(row)
    for i in range(len(rows) - 1):
        for j in range(seg):
            k = (j + 1) % n
            bm.faces.new((rows[i][j], rows[i][k], rows[i + 1][k], rows[i + 1][j]))
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    me = bpy.data.meshes.new(name)
    bm.to_mesh(me)
    bm.free()
    obj = bpy.data.objects.new(name, me)
    obj.data.materials.append(mat)
    if smooth:
        set_smooth(obj)
    return obj


def shell(obj, t=0.018):
    """Skorapka s tloustkou dovnitr - po otevreni je videt hrana, ne papir."""
    mod = obj.modifiers.new('solidify', 'SOLIDIFY')
    mod.thickness = t
    mod.offset = -1
    return obj


def band(name, rad, z0, z1, out, mat, steps=4, seg=72, a0=0.0, a1=2 * math.pi):
    """A raised ring hugging a surface of revolution between z0 and z1:
    `rad(z)` is the surface radius, `out` how far the band stands off it."""
    zs = [z0 + (z1 - z0) * i / steps for i in range(steps + 1)]
    inner = [(rad(z) - 0.004, z) for z in zs]
    outer = [(rad(z) + out, z) for z in zs]
    prof = [inner[0]] + outer + [inner[-1]]
    obj = lathe(name, prof, mat, seg, a0, a1)
    mod = obj.modifiers.new('bevel', 'BEVEL')
    mod.width = 0.004
    mod.segments = 2
    mod.limit_method = 'ANGLE'
    return obj


def meridian(name, prof, angle, width, out, mat):
    """A strip along a profile (r, z) at one angle - a rib from pole towards pole."""
    bm = bmesh.new()
    lo, hi = [], []
    for r, z in prof:
        r = max(r, 0.01)
        half = min(0.6, width / 2 / r)
        rr = r + out
        lo.append(bm.verts.new((rr * math.cos(angle - half), rr * math.sin(angle - half), z)))
        hi.append(bm.verts.new((rr * math.cos(angle + half), rr * math.sin(angle + half), z)))
    for i in range(len(prof) - 1):
        bm.faces.new((lo[i], lo[i + 1], hi[i + 1], hi[i]))
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    me = bpy.data.meshes.new(name)
    bm.to_mesh(me)
    bm.free()
    obj = bpy.data.objects.new(name, me)
    obj.data.materials.append(mat)
    set_smooth(obj)
    return obj


def gem(name, r, depth, mat, sides=6):
    """A cut gem lying on its back: a prism with a pointed table, facing -Y."""
    bm = bmesh.new()
    ring0 = [bm.verts.new((r * math.cos(i * 2 * math.pi / sides + math.pi / 2), 0, r * math.sin(i * 2 * math.pi / sides + math.pi / 2)))
             for i in range(sides)]
    ring1 = [bm.verts.new((0.62 * r * math.cos(i * 2 * math.pi / sides + math.pi / 2), -depth * 0.6,
                           0.62 * r * math.sin(i * 2 * math.pi / sides + math.pi / 2))) for i in range(sides)]
    tip = bm.verts.new((0, -depth, 0))
    back = bm.verts.new((0, 0.01, 0))
    for i in range(sides):
        j = (i + 1) % sides
        bm.faces.new((ring0[i], ring0[j], ring1[j], ring1[i]))
        bm.faces.new((ring1[i], ring1[j], tip))
        bm.faces.new((ring0[j], ring0[i], back))
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    me = bpy.data.meshes.new(name)
    bm.to_mesh(me)
    bm.free()
    obj = bpy.data.objects.new(name, me)
    obj.data.materials.append(mat)
    return obj


def disc(name, r, h, mat, seg=48):
    bpy.ops.mesh.primitive_cylinder_add(radius=r, depth=h, vertices=seg)
    o = take(bpy.context.active_object)
    o.name = name
    o.data.materials.append(mat)
    return o


def ease_out_back(t, k=1.9):
    t = min(max(t, 0.0), 1.0) - 1
    return 1 + (k + 1) * t ** 3 + k * t ** 2


def ease(t):
    t = min(max(t, 0.0), 1.0)
    return t * t * (3 - 2 * t)


def _rig(col, name, hinge):
    root = place(col, bpy.data.objects.new(name, None))
    pivot = place(col, bpy.data.objects.new(name + 'Top', None), Matrix.Translation(hinge), root)

    def put(obj, matrix=None, on_top=False):
        if on_top:
            return place(col, obj, matrix, pivot, hinge)
        return place(col, obj, matrix, root)
    return root, pivot, put


def _veins():
    mats = {t: emission(f'VeinGlow{t}', strength=5.0) for t in (1, 2, 3)}
    out = {1: [], 2: [], 3: []}

    def vein(tier, obj, put, top):
        obj.lightgroup = VEIN_GROUPS[tier - 1]
        obj.data.materials.clear()
        obj.data.materials.append(mats[tier])
        put(obj, None, top)
        out[tier].append(obj)
    return vein, out


# --- the capsule: an upright pill, the top half pops off and spins away ----------

CAP_R = 0.34
CAP_SEAM = 0.52
CAP_TOP = CAP_SEAM + 0.18 + CAP_R     # 1.04


def capsule_radius(z):
    lo, hi = CAP_R, CAP_TOP - CAP_R
    if z < lo:
        return math.sqrt(max(0.0, CAP_R ** 2 - (lo - z) ** 2))
    if z > hi:
        return math.sqrt(max(0.0, CAP_R ** 2 - (z - hi) ** 2))
    return CAP_R


def _prof(rad, z0, z1, n=40):
    # vic bodu u polu, kde se polomer meni nejrychleji
    out = []
    for i in range(n + 1):
        u = i / n
        z = z0 + (z1 - z0) * u
        out.append((rad(z), z))
    return out


def _cap_prof(z0, z1):
    # pulkoule po uhlu (hladke poly), valec rovne
    pts = []
    lo, hi = CAP_R, CAP_TOP - CAP_R
    if z0 < lo:
        for i in range(25):
            a = -math.pi / 2 + (math.pi / 2) * i / 24
            z = lo + CAP_R * math.sin(a)
            if z0 - 1e-6 <= z <= min(z1, lo):
                pts.append((CAP_R * math.cos(a), z))
    for z in (max(z0, lo), min(z1, hi)):
        if z0 <= z <= z1 and lo <= z <= hi:
            pts.append((CAP_R, z))
    if z1 > hi:
        for i in range(25):
            a = (math.pi / 2) * i / 24
            z = hi + CAP_R * math.sin(a)
            if max(z0, hi) <= z <= z1 + 1e-6:
                pts.append((CAP_R * math.cos(a), z))
    pts.sort(key=lambda p: p[1])
    clean = [pts[0]]
    for p in pts[1:]:
        if p[1] - clean[-1][1] > 1e-5:
            clean.append(p)
    return clean


def build_capsule(col):
    m = chest_materials()
    hinge = (0.0, 0.0, CAP_SEAM)
    root, pivot, put = _rig(col, 'Capsule', hinge)
    rad = capsule_radius
    gap = 0.006

    # the shell: dark panels, the two halves meet in the gold band
    put(shell(lathe('CapLower', _cap_prof(0.0, CAP_SEAM - gap), m['panel'])))
    put(shell(lathe('CapUpper', _cap_prof(CAP_SEAM + gap, CAP_TOP), m['panel'])), None, True)
    # the band round the waist, split in two - the seam glows between them
    put(band('CapBandLo', rad, CAP_SEAM - 0.07, CAP_SEAM - gap, 0.028, m['gold']))
    put(band('CapBandHi', rad, CAP_SEAM + gap, CAP_SEAM + 0.07, 0.028, m['gold']), None, True)
    put(band('CapBandLoIn', rad, CAP_SEAM - 0.1, CAP_SEAM - 0.085, 0.014, m['gold_dark']))
    put(band('CapBandHiIn', rad, CAP_SEAM + 0.085, CAP_SEAM + 0.1, 0.014, m['gold_dark']), None, True)
    # rings round the caps and the gold poles
    put(band('CapRingLo', rad, 0.17, 0.205, 0.02, m['gold']))
    put(band('CapRingHi', rad, CAP_TOP - 0.205, CAP_TOP - 0.17, 0.02, m['gold']), None, True)
    put(lathe('CapPoleLo', [(0.001, -0.018), (0.08, -0.012), (0.12, 0.004), (0.13, 0.03)], m['gold']))
    put(lathe('CapPoleHi', [(0.13, CAP_TOP - 0.03), (0.12, CAP_TOP - 0.004), (0.08, CAP_TOP + 0.012),
                            (0.03, CAP_TOP + 0.03), (0.001, CAP_TOP + 0.034)], m['gold']), None, True)
    # four ribs over each half, offset by 45 degrees between the halves
    for k in range(4):
        a = math.pi / 4 + k * math.pi / 2
        put(meridian('CapRibLo', _prof(rad, 0.205, CAP_SEAM - 0.1, 24), a, 0.05, 0.012, m['gold']))
        put(meridian('CapRibHi', _prof(rad, CAP_SEAM + 0.1, CAP_TOP - 0.205, 24), a + math.pi / 4, 0.05, 0.012,
                     m['gold']), None, True)

    seam = put(lathe('CapSeam', [(CAP_R - 0.01, CAP_SEAM - gap), (CAP_R + 0.012, CAP_SEAM - gap),
                                 (CAP_R + 0.012, CAP_SEAM + gap), (CAP_R - 0.01, CAP_SEAM + gap)],
                     emission('SeamGlow', strength=0.0), smooth=False))
    core = put(disc('CapCore', CAP_R - 0.03, 0.01, emission('CoreGlow', strength=0.0)),
               Matrix.Translation((0, 0, CAP_SEAM - 0.03)))

    # the crystal on the front of the band, a hexagonal plate behind it
    plate = disc('CapPlate', 0.1, 0.03, m['gold'], seg=6)
    plate.data.transform(Matrix.Rotation(math.radians(90), 4, 'X') @ Matrix.Rotation(math.radians(30), 4, 'Z'))
    put(plate, Matrix.Translation((0, -(CAP_R + 0.035), CAP_SEAM + 0.035)), True)
    crystal = gem('Crystal', 0.07, 0.07, m['crystal'])
    put(crystal, Matrix.Translation((0, -(CAP_R + 0.05), CAP_SEAM + 0.035)), True)

    vein, veins = _veins()
    rv = lambda z: rad(z) + 0.002
    for z0, z1, top in ((CAP_SEAM - 0.125, CAP_SEAM - 0.112, False), (CAP_SEAM + 0.112, CAP_SEAM + 0.125, True)):
        vein(1, band('Vein1', rv, z0, z1, 0.003, m['gold'], steps=1), put, top)
    for z0, z1, top in ((0.24, 0.255, False), (CAP_TOP - 0.255, CAP_TOP - 0.24, True), (0.12, 0.13, False),
                        (CAP_TOP - 0.13, CAP_TOP - 0.12, True)):
        vein(2, band('Vein2', rv, z0, z1, 0.003, m['gold'], steps=2), put, top)
    for k in range(8):
        a = k * math.pi / 4 + math.pi / 8
        vein(3, meridian('Vein3', _prof(rv, 0.06, CAP_SEAM - 0.13, 30), a, 0.016, 0.0, m['gold']), put, False)
        vein(3, meridian('Vein3', _prof(rv, CAP_SEAM + 0.13, CAP_TOP - 0.06, 30), a, 0.016, 0.0, m['gold']), put, True)

    def pose(t, lid_at, fps):
        """(pivot location, rotation) at time t of the finale; t None = at rest."""
        if t is None:
            return Vector(hinge), (0, 0, 0)
        if t < lid_at:
            a = (t / lid_at) ** 1.6
            return Vector(hinge) + Vector((0, 0, 0.02 * a * abs(math.sin(t * 29)))), (0, 0, 0)
        u = (t - lid_at) / 0.6
        lift = 0.75 * ease_out_back(u, 1.4) + 0.25 * max(0.0, t - lid_at - 0.6)
        return (Vector(hinge) + Vector((0, 0.12 * ease(u), lift)),
                (-math.radians(55) * ease(u), 0, math.radians(200) * ease(u * 0.8)))

    return {'root': root, 'pivot': pivot, 'seam': seam, 'core': core, 'crystal': crystal, 'veins': veins,
            'pose': pose, 'mouth': CAP_SEAM + 0.05, 'centre': CAP_SEAM, 'light_z': CAP_SEAM - 0.05}


from orb import build_orb  # noqa: E402  (orb.py si bere pomocniky odsud)

MODELS = {'capsule': build_capsule, 'orb': build_orb}
