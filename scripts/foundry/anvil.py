"""Kovadlina a forma na kartu pro slevarnu (foundry.blend).

Rozhodnuti uzivatele: puvodni hranata kovadlina a placata forma byly slabe ("formu
a kovadlinu predelat"). Tady se obe stavi z parametru:

  * kovadlina = loft prurezu (superelipsy) - patka, pas, telo s rovnou drahou,
    roh, ktery se zuzuje do spicky; z kovaneho zeleza (ForgeIron),
  * forma = vyskove pole: zaobleny ramec, dutina ve tvaru karty se zaoblenymi rohy,
    na dne relief sestiuhelniku (jako rub karty v appce), vzadu nalevka, kam dopada proud.

V Blenderu:  exec(open(r'F:/.ABAS/LeagueAPI/gamba/scripts/foundry/anvil.py').read())
"""
import math
import bpy
import bmesh
from mathutils import Vector

COL = 'Foundry'
TOP = 2.10                 # draha kovadliny (vrsek)
FLOOR = 0.90               # na cem kovadlina stoji (horni stupen podia)
CX = -0.12                 # stred formy v ose x (pod vylevkou kamene)

# forma: vnejsi ramec, dutina (karta), hloubka
MOLD_W, MOLD_D, MOLD_H = 1.16, 0.86, 0.11          # ramec x, y, vyska nad drahou
CAV_W, CAV_D, CAV_DEPTH, CAV_R = 0.90, 0.62, 0.05, 0.06
SPRUE_Y = 0.36             # stred nalevky (zadni strana formy, k vylevce)
SPRUE_W = 0.30

MOLD_TOP = TOP + MOLD_H
CAV_FLOOR = MOLD_TOP - CAV_DEPTH


def _superellipse(a, b, n, k=48):
    pts = []
    for i in range(k):
        t = 2 * math.pi * i / k
        c, s = math.cos(t), math.sin(t)
        pts.append((a * math.copysign(abs(c) ** (2 / n), c), b * math.copysign(abs(s) ** (2 / n), s)))
    return pts


def _loft(bm, sections, axis):
    """sections = [(poloha na ose, [(u, v), ...])]; axis 'x' -> body (x, u, v), 'z' -> (u, v, z)."""
    rings = []
    for pos, pts in sections:
        if axis == 'x':
            rings.append([bm.verts.new((pos, u, v)) for u, v in pts])
        else:
            rings.append([bm.verts.new((u, v, pos)) for u, v in pts])
    k = len(rings[0])
    for a, b in zip(rings[:-1], rings[1:]):
        for i in range(k):
            j = (i + 1) % k
            bm.faces.new((a[i], a[j], b[j], b[i]))
    bm.faces.new(rings[0][::-1])
    bm.faces.new(rings[-1])
    return rings


def _obj(name, bm, mats):
    me = bpy.data.meshes.get(name) or bpy.data.meshes.new(name)
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces[:])
    bm.to_mesh(me)
    bm.free()
    me.materials.clear()
    for m in mats:
        me.materials.append(bpy.data.materials.get(m))
    o = bpy.data.objects.get(name)
    if o is None:
        o = bpy.data.objects.new(name, me)
        bpy.data.collections[COL].objects.link(o)
    for p in me.polygons:
        p.use_smooth = True
    return o


def build_anvil():
    bm = bmesh.new()
    # telo: od paty (x = -1.05) pres drahu po spicku rohu (x = 1.95)
    secs = []
    n_steps = 70
    for i in range(n_steps + 1):
        x = -1.05 + 3.0 * i / n_steps
        if x < -0.8:                       # pata - spodek se zvedá
            t = (x + 1.05) / 0.25
            top, bot, a, n = TOP, 1.86 - 0.22 * t, 0.40, 8
        elif x < 0.62:                     # draha
            top, bot, a, n = TOP, 1.64, 0.41, 8
        else:                              # roh
            t = (x - 0.62) / 1.33
            r = (1 - t) ** 0.85
            b = 0.23 * r + 0.012
            a = 0.41 * r + 0.012
            top = TOP - 0.10 * t * t
            bot = top - 2 * b
            n = 8 - 5.8 * min(t / 0.35, 1.0)
        zc = (top + bot) / 2
        b = (top - bot) / 2
        secs.append((x, [(u, zc + v) for u, v in _superellipse(a, b, n)]))
    _loft(bm, secs, 'x')
    # pas a patka (vodorovne rezy od podia nahoru pod telo)
    secs = []
    prof = [(FLOOR, 0.80, 0.58, 6), (FLOOR + 0.12, 0.78, 0.56, 6), (FLOOR + 0.2, 0.6, 0.42, 5),
            (1.32, 0.40, 0.26, 4), (1.48, 0.46, 0.29, 5), (1.66, 0.66, 0.38, 6)]
    for z, ax, ay, n in prof:
        secs.append((z, [(-0.1 + u, v) for u, v in _superellipse(ax, ay, n)]))
    _loft(bm, secs, 'z')
    return _obj('AnvilNew', bm, ['ForgeIron'])


def _rrect(x, y, w, d, r):
    """Znamenkova vzdalenost od zaobleneho obdelniku (zaporna uvnitr)."""
    qx = abs(x) - (w / 2 - r)
    qy = abs(y) - (d / 2 - r)
    return math.hypot(max(qx, 0), max(qy, 0)) + min(max(qx, qy), 0) - r


def _hex(x, y, r):
    """Znamenkova vzdalenost od pravidelneho sestiuhelniku s vnitrnim polomerem r."""
    kx, ky, kz = -0.866025404, 0.5, 0.577350269
    px, py = abs(x), abs(y)
    d = 2 * min(kx * px + ky * py, 0.0)
    px -= d * kx
    py -= d * ky
    px -= min(max(px, -kz * r), kz * r)
    py -= r
    return math.copysign(math.hypot(px, py), py)


def mold_height(x, y):
    """Vyska formy v bode (x, y) relativne ke stredu formy. None = mimo formu."""
    outer = _rrect(x, y, MOLD_W, MOLD_D, 0.07)
    if outer > 0:
        return None
    z = MOLD_TOP
    # zaoblena vnejsi hrana ramce
    rb = 0.025
    e = -outer
    if e < rb:
        z -= rb - math.sqrt(max(rb * rb - (rb - e) ** 2, 0.0))
    cav = _rrect(x, y, CAV_W, CAV_D, CAV_R)
    if cav < 0.012:
        # sikma stena dutiny (12 mm) a dno
        k = max(0.0, min(1.0, -cav / 0.012 + 1.0))
        zc = CAV_FLOOR
        # relief: sestiuhelnik (obrys) a jeho stred - jako na rubu karty
        h = _hex(x, y, 0.17)
        if abs(h) < 0.012:
            zc += 0.010
        elif h < -0.05 and _hex(x, y, 0.07) < 0:
            zc += 0.006
        z = z * (1 - k) + zc * k if cav > 0 else zc
    # nalevka: zadni okraj ramce, svah do dutiny
    sx = abs(x) / (SPRUE_W / 2)
    if sx < 1.0 and y > CAV_D / 2 - 0.02:
        depth = (MOLD_TOP - CAV_FLOOR) * (1 - sx ** 4)
        slope = max(0.0, min(1.0, (MOLD_D / 2 - y) / (MOLD_D / 2 - CAV_D / 2)))
        z = min(z, MOLD_TOP - depth * (0.35 + 0.65 * slope))
    return z


def build_mold(step=0.008):
    bm = bmesh.new()
    nx = int(MOLD_W / step) + 2
    ny = int(MOLD_D / step) + 2
    grid = {}
    for j in range(ny):
        y = -MOLD_D / 2 + j * step
        for i in range(nx):
            x = -MOLD_W / 2 + i * step
            z = mold_height(x, y)
            if z is not None:
                grid[i, j] = bm.verts.new((CX + x, y, z))
    for (i, j), v in grid.items():
        q = [(i, j), (i + 1, j), (i + 1, j + 1), (i, j + 1)]
        if all(k in grid for k in q):
            bm.faces.new([grid[k] for k in q])
    bnd = [e for e in bm.edges if e.is_boundary]
    res = bmesh.ops.extrude_edge_only(bm, edges=bnd)
    for v in res['geom']:
        if isinstance(v, bmesh.types.BMVert):
            v.co.z = TOP - 0.01
    # dutina tmava (MoldDark), ramec zelezo (MoldIron)
    for f in bm.faces:
        c = f.calc_center_median()
        f.material_index = 1 if (c.z < MOLD_TOP - 0.004 and _rrect(c.x - CX, c.y, CAV_W + 0.02, CAV_D + 0.02, CAV_R) < 0) else 0
    o = _obj('MoldNew', bm, ['MoldIron', 'MoldDark'])
    for p in o.data.polygons:
        p.use_smooth = False
    return o


def install():
    old = bpy.data.collections.get('LongRoute')
    for n in ('Anvil', 'AnvilHorn', 'Mold', 'MoldCavity', 'MoldGold') + tuple(
            o.name for o in bpy.data.objects if o.name.startswith(('AnvilRune', 'AnvilGem'))):
        o = bpy.data.objects.get(n)
        if o and old and o.name not in old.objects:
            for c in list(o.users_collection):
                c.objects.unlink(o)
            old.objects.link(o)
    a = build_anvil()
    m = build_mold()
    ml = bpy.data.objects.get('MoldLight')
    if ml:
        ml.location = (CX, 0.0, MOLD_TOP + 0.5)
    return a, m

