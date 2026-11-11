"""Obri buchar shora (lis) pro kovani (foundry.blend).

Rozhodnuti uzivatele: kladivo ma byt masivni, "klidne jak pres zeshora". Dva zelezne
sloupy po stranach kovadliny nesou nahore hlavici s valcem; mezi sloupy jezdi po vedenich
obrovsky kovany beran (hlava bucharu) s runovymi drazkami. Pri kliku beran svisle spadne
na kartu ve forme, odpruzi a pist ho vytahne zpet.

Animaci dela forging.py: objekt PressRam (prazdny) jezdi v ose z,
z = 0 -> uderna plocha lezi na karte.

V Blenderu:  exec(open(r'F:/.ABAS/LeagueAPI/gamba/scripts/foundry/hammer.py').read())
"""
import math
import bpy
import bmesh
from mathutils import Vector, Matrix

COL = 'Foundry'
PREFIX = 'Pr_'

MOLD = Vector((-0.12, 0.0, 2.21))          # stred vrsku formy (anvil.py)
CARD_TOP = MOLD.z + 0.035                  # povrch karty ve forme
COLS_X = (-1.75, 2.25)                     # sloupy (vlevo za patou kovadliny, vpravo za rohem)
COL_W = 0.62                               # sloup: sirka x/y
TOP_Z = 7.4                                # vrch hlavice
RAM = (1.35, 1.1, 1.9)                    # beran: x, y, vyska (uderna plocha dole)


def _principled(name, color, metal, rough):
    m = bpy.data.materials.get(name)
    if m is None:
        m = bpy.data.materials.new(name)
        m.use_nodes = True
        b = next(n for n in m.node_tree.nodes if n.type == 'BSDF_PRINCIPLED')
        b.inputs['Base Color'].default_value = color
        b.inputs['Metallic'].default_value = metal
        b.inputs['Roughness'].default_value = rough
    return m


def _glow():
    """Runove drazky - zhnou, v appce se barvi podle rarity."""
    m = bpy.data.materials.get('PressGlow')
    if m is None:
        m = bpy.data.materials.new('PressGlow')
        m.use_nodes = True
        b = next(n for n in m.node_tree.nodes if n.type == 'BSDF_PRINCIPLED')
        b.inputs['Base Color'].default_value = (0.1, 0.04, 0.01, 1)
        b.inputs['Emission Color'].default_value = (1.0, 0.45, 0.12, 1)
        b.inputs['Emission Strength'].default_value = 5.0
    return m


def _box(bm, c, sx, sy, sz):
    bmesh.ops.create_cube(bm, size=1.0, matrix=Matrix.Translation(c) @ Matrix.Diagonal((sx, sy, sz, 1)))


def _cyl(bm, c, r, h, seg=32, axis='Z'):
    rot = Matrix.Identity(4) if axis == 'Z' else Matrix.Rotation(math.radians(90), 4, 'X' if axis == 'Y' else 'Y')
    bmesh.ops.create_cone(bm, cap_ends=True, segments=seg, radius1=r, radius2=r, depth=h,
                          matrix=Matrix.Translation(c) @ rot)


def _chamfer_block(bm, c, sx, sy, z0, z1, taper=1.0, ch=0.08, mid=None):
    """Kvadr se zkosenymi svislymi hranami; nahore muze byt uzsi (taper)."""
    secs = [(z0, 1.0), (z1, taper)] if mid is None else [(z0, 1.0)] + mid + [(z1, taper)]
    rings = []
    for z, s in secs:
        rx, ry = sx / 2 * s, sy / 2 * s
        k = ch * s
        pts = [(rx, ry - k), (rx - k, ry), (-rx + k, ry), (-rx, ry - k),
               (-rx, -ry + k), (-rx + k, -ry), (rx - k, -ry), (rx, -ry + k)]
        rings.append([bm.verts.new((c.x + x, c.y + y, z)) for x, y in pts])
    for r0, r1 in zip(rings[:-1], rings[1:]):
        for i in range(8):
            j = (i + 1) % 8
            bm.faces.new((r0[i], r0[j], r1[j], r1[i]))
    bm.faces.new(rings[0][::-1])
    bm.faces.new(rings[-1])


def _make(name, bm, mats, parent=None, bevel=0.0):
    me = bpy.data.meshes.get(PREFIX + name) or bpy.data.meshes.new(PREFIX + name)
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces[:])
    bm.to_mesh(me)
    bm.free()
    me.materials.clear()
    for m in mats:
        me.materials.append(m)
    o = bpy.data.objects.get(PREFIX + name)
    if o is None:
        o = bpy.data.objects.new(PREFIX + name, me)
        bpy.data.collections[COL].objects.link(o)
    o.parent = parent
    o.matrix_parent_inverse = parent.matrix_world.inverted() if parent else Matrix.Identity(4)
    o.modifiers.clear()
    if bevel:
        b = o.modifiers.new('bevel', 'BEVEL')
        b.width = bevel
        b.segments = 2
        b.limit_method = 'ANGLE'
        o.modifiers.new('wn', 'WEIGHTED_NORMAL')
        for p in me.polygons:
            p.use_smooth = True
    else:
        for p in me.polygons:
            p.use_smooth = False
    return o


def build():
    iron = _principled('PressIron', (0.045, 0.043, 0.046, 1), 1.0, 0.4)
    worn = _principled('PressIronWorn', (0.24, 0.22, 0.2, 1), 1.0, 0.28)
    bronze = _principled('PressBronze', (0.55, 0.32, 0.14, 1), 1.0, 0.35)
    glow = _glow()

    ram = bpy.data.objects.get('PressRam')
    if ram is None:
        ram = bpy.data.objects.new('PressRam', None)
        bpy.data.collections[COL].objects.link(ram)
    ram.animation_data_clear()
    ram.parent = None
    ram.location = (0, 0, 0)
    ram.empty_display_size = 0.4
    bpy.context.view_layer.update()

    # --- sloupy s patkami a hlavice nahore
    bm = bmesh.new()
    for x in COLS_X:
        _chamfer_block(bm, Vector((x, 0, 0)), COL_W + 0.5, COL_W + 0.4, 0.0, 0.55, taper=0.82, ch=0.12)   # patka
        _chamfer_block(bm, Vector((x, 0, 0)), COL_W, COL_W, 0.5, TOP_Z - 0.9, ch=0.1)                       # sloup
    span = COLS_X[1] - COLS_X[0]
    cx = (COLS_X[0] + COLS_X[1]) / 2
    _chamfer_block(bm, Vector((cx, 0, 0)), span + COL_W + 0.3, COL_W + 0.35, TOP_Z - 1.05, TOP_Z, taper=0.92, ch=0.14)
    _make('Frame', bm, [iron], bevel=0.025)
    # bronzove objimky na sloupech a nyty hlavice
    bm = bmesh.new()
    for x in COLS_X:
        for z in (0.62, 2.6, 4.6, TOP_Z - 1.12):
            _chamfer_block(bm, Vector((x, 0, 0)), COL_W + 0.08, COL_W + 0.08, z - 0.06, z + 0.06, ch=0.12)
    _make('Collars', bm, [bronze], bevel=0.01)
    # valec nad beranem (v hlavici) - stred nad formou
    bm = bmesh.new()
    _cyl(bm, Vector((MOLD.x, 0, TOP_Z + 0.9)), 0.48, 1.8, seg=40)
    _cyl(bm, Vector((MOLD.x, 0, TOP_Z + 1.82)), 0.56, 0.08, seg=40)
    _cyl(bm, Vector((MOLD.x, 0, TOP_Z + 0.02)), 0.56, 0.1, seg=40)
    _make('Cylinder', bm, [iron], bevel=0.01)
    # runove drazky na sloupech (svisle zhnouci pruhy na predni strane)
    bm = bmesh.new()
    for x in COLS_X:
        _box(bm, Vector((x, -COL_W / 2 - 0.004, 3.6)), 0.06, 0.012, 5.2)
    _box(bm, Vector((cx, -(COL_W + 0.35) / 2 * 0.95 - 0.004, TOP_Z - 0.55)), span * 0.8, 0.012, 0.07)
    _make('FrameRunes', bm, [glow])

    # --- beran (jezdi s PressRam): kovany blok, dole uzsi uderna plocha, nahore pistnice
    ram_bot = CARD_TOP
    hx, hy, hz = RAM
    bm = bmesh.new()
    _chamfer_block(bm, Vector((MOLD.x, 0, 0)), hx * 0.86, hy * 0.86, ram_bot + 0.03, ram_bot + 0.2,
                   taper=1.0 / 0.86 * 0.95, ch=0.06)                                             # krk k plose
    _chamfer_block(bm, Vector((MOLD.x, 0, 0)), hx, hy, ram_bot + 0.2, ram_bot + hz,
                   taper=0.9, ch=0.12, mid=[(ram_bot + 0.32, 1.04), (ram_bot + hz - 0.25, 1.04)])  # telo
    # vedeni: ramena do stran ke sloupum s objimkami
    for x in COLS_X:
        sgn = 1 if x > MOLD.x else -1
        inner = MOLD.x + sgn * hx / 2
        outer = x - sgn * (COL_W / 2 + 0.06)
        _box(bm, Vector(((inner + outer) / 2, 0, ram_bot + hz * 0.6)), abs(outer - inner), 0.34, 0.3)
    _make('Ram', bm, [iron], ram, bevel=0.02)
    bm = bmesh.new()
    for x in COLS_X:
        _chamfer_block(bm, Vector((x, 0, 0)), COL_W + 0.18, COL_W + 0.18, ram_bot + hz * 0.6 - 0.24,
                       ram_bot + hz * 0.6 + 0.24, ch=0.14)                                       # objimky na sloupech
    _box(bm, Vector((MOLD.x, 0, ram_bot + 0.015)), hx * 0.82, hy * 0.82, 0.03)                  # uderna plocha
    _make('RamSteel', bm, [worn], ram, bevel=0.012)
    bm = bmesh.new()
    _cyl(bm, Vector((MOLD.x, 0, ram_bot + hz + 2.0)), 0.17, 4.0, seg=32)                        # pistnice
    _cyl(bm, Vector((MOLD.x, 0, ram_bot + hz + 0.08)), 0.32, 0.16, seg=32)                      # priruba
    _make('Rod', bm, [worn], ram, bevel=0.008)
    bm = bmesh.new()
    for x in COLS_X:
        _chamfer_block(bm, Vector((x, 0, 0)), COL_W + 0.2, COL_W + 0.2, ram_bot + hz * 0.6 - 0.04,
                       ram_bot + hz * 0.6 + 0.04, ch=0.15)
    _make('RamBands', bm, [bronze], ram, bevel=0.006)
    # runove drazky na beranu: prstenec kolem tela a znak na predni stene
    bm = bmesh.new()
    zc = ram_bot + hz * 0.6
    for sy in (-1, 1):
        _box(bm, Vector((MOLD.x, sy * (hy * 1.04 / 2 + 0.004), zc)), hx * 0.92, 0.012, 0.05)
        _box(bm, Vector((MOLD.x, sy * (hy * 1.04 / 2 + 0.004), zc - 0.3)), 0.05, 0.012, 0.38)
    for sx in (-1, 1):
        _box(bm, Vector((MOLD.x + sx * (hx * 1.04 / 2 + 0.004), 0, zc)), 0.012, hy * 0.92, 0.05)
    # kosoctverec (sestiuhelnik) na predni stene
    c = Vector((MOLD.x, -(hy * 1.04 / 2 + 0.006), ram_bot + hz * 0.36))
    n = 6
    outer = [bm.verts.new(c + Vector((0.2 * math.cos(math.pi / 3 * i + math.pi / 6), 0, 0.2 * math.sin(math.pi / 3 * i + math.pi / 6)))) for i in range(n)]
    inner = [bm.verts.new(c + Vector((0.15 * math.cos(math.pi / 3 * i + math.pi / 6), 0, 0.15 * math.sin(math.pi / 3 * i + math.pi / 6)))) for i in range(n)]
    for i in range(n):
        j = (i + 1) % n
        bm.faces.new((outer[i], outer[j], inner[j], inner[i]))
    _make('RamRunes', bm, [glow], ram)
    return ram


def install():
    old = bpy.data.collections.get('LongRoute')
    for o in list(bpy.data.objects):
        if old and (o.name.startswith('Tr_') or o.name in ('TripPivot', 'TripDrum', 'Hammer')
                    or (o.parent and o.parent.name == 'Hammer')):
            for c in list(o.users_collection):
                c.objects.unlink(o)
            old.objects.link(o)
    return build()


install()
