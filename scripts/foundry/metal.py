"""Rizeny roztaveny kov pro slevarnu (foundry.blend) - misto simulace tekutin.

Simulace (Mantaflow) se tu neosvedcila: bez viskozity kov caka jako voda, s viskozitou
tece strasne pomalu a kazdy usek se pocita hodiny. Tady je kov sit, kterou kazdy snimek
postavi Python podle casu:

  * hladina v kanalu ma tvar drazky, zaobleny vypukly povrch, v zatackach se naklopi ven,
  * celo je bacata hlava (viskozni proud ma u cela vyssi "nos"), za ni ubihaji vlny,
  * textura (kura) tece po proudu - atribut `flowco` je souradnice, ktera se posouva s kovem,
  * pocet vrcholu je stale stejny -> funguje motion blur.

Scena (rozhodnuti uzivatele): tri kotle za kovadlinou, kazdy nalije do sve drazky ve velkem
kameni, drazky se spoji do jedne a ta vyleje kov do formy na kovadline. Kamen se stavi
z tychz tras (`build_stone()`), takze kov v drazkach vzdy presne sedi.
Dlouha trasa (akvadukt, terasy) je schovana v kolekci LongRoute.

V Blenderu (MCP / konzole):   exec(open(r'F:/.ABAS/LeagueAPI/gamba/scripts/foundry/metal.py').read())
                              build_stone()   # jen po zmene tras
Bez okna (render):            blender -b foundry.blend -P scripts/foundry/metal.py -P <render skript>
"""
import math
import bpy
import bmesh
from mathutils import Vector, noise

FPS = 30.0
COL = 'Foundry'
MAT = 'MetalFlow'
STONE = 'ChannelStone'

V = 3.0  # rychlost cela [m/s]

# Kanaly v kameni. ctrl = body osy (x, y, z dna drazky); osa je hladky spline, dno klesa
# rovnomerne od prvniho z k poslednimu. R = polomer drazky, depth = hloubka kovu.
# start: ('pour', 'PL') = az dopadne proud z kotle; ('join', 'J') = az dorazi skupina J
# sync: skupina kanalu, ktere do konce dorazi naraz (kazdy ma vlastni rychlost)
J = (-0.12, 1.2, 2.72)       # soutok
FRONT = 0.55                 # predni stena kamene (y)
LIP = (-0.12, 0.43, 2.6)     # konec kamenneho zobaku nad nalevkou formy
BEAK_W, BEAK_BOT = 0.34, 2.4  # zobak: polovicni sirka, spodek (visi nad formou)
CHANNELS = [
    dict(name='CL', R=0.2, depth=0.11, start=('pour', 'PL'), sync='J',
         ctrl=[(-3.37, 3.61, 3.12), (-3.1, 2.8, None), (-2.15, 1.95, None), (-1.0, 1.42, None), J]),
    dict(name='CC', R=0.2, depth=0.11, start=('pour', 'PC'), sync='J',
         ctrl=[(0.23, 3.8, 3.19), (0.42, 3.05, None), (-0.32, 2.3, None), (-0.12, 1.7, None), J]),
    dict(name='CR', R=0.2, depth=0.11, start=('pour', 'PR'), sync='J',
         ctrl=[(3.37, 3.61, 3.12), (3.1, 2.8, None), (2.0, 1.95, None), (0.8, 1.42, None), J]),
    dict(name='CM', R=0.26, depth=0.15, start=('join', 'J'), spill=True,
         ctrl=[J, (-0.12, 0.9, None), (-0.12, FRONT, None), LIP]),
]
# proudy: z vylevky kotle (prazdny objekt) do zacatku kanalu, nebo z konce kanalu do formy
# on/off = snimky, kdy kov zacne a prestane tect; ('end', 'CM') = az celo dojde na konec
# forma (stejna cisla jako scripts/foundry/anvil.py)
MOLD_CX, MOLD_TOP, CAV_DEPTH = -0.12, 2.21, 0.05
CAV_W, CAV_D, CAV_R = 0.90, 0.62, 0.06
SPRUE = (-0.12, 0.36)      # nalevka - sem dopada proud z vylevky
POURS = [
    dict(name='PL', tip='SpoutTip_L', dst='CL', on=80, off=167, hold=109),
    dict(name='PC', tip='SpoutTip_C', dst='CC', on=84, off=171, hold=113),
    dict(name='PR', tip='SpoutTip_R', dst='CR', on=88, off=175, hold=117),
    dict(name='PM', src='CM', land=(SPRUE[0], SPRUE[1], MOLD_TOP - CAV_DEPTH + 0.02), on=('end', 'CM'),
         off=('after', 34), sheet=(0.17, 0.035)),
]
MOLD_FILL = 30   # snimku plneni formy od dopadu
FREEZE = 240     # od tohoto snimku se kov uz nehybe (forging.py: LOOP0)

RINGS = 140          # krouzku podel kanalu
ARC = 12             # bodu po dne drazky
TOP = 12             # bodu po hladine
HEAD = 0.5           # delka hlavy cela [m]
SURF_V = 1.35        # rychlost povrchu vuci celu (povrch tece rychleji nez celo)


# ---------------------------------------------------------------- osa kanalu

def _catmull(pts, n=24):
    """Hladka krivka pres body (Catmull-Rom), vraci husty seznam bodu."""
    P = [pts[0] + (pts[0] - pts[1])] + pts + [pts[-1] + (pts[-1] - pts[-2])]
    out = []
    for i in range(1, len(P) - 2):
        p0, p1, p2, p3 = P[i - 1], P[i], P[i + 1], P[i + 2]
        for k in range(n):
            t = k / n
            out.append(0.5 * ((2 * p1) + (-p0 + p2) * t + (2 * p0 - 5 * p1 + 4 * p2 - p3) * t * t
                              + (-p0 + 3 * p1 - 3 * p2 + p3) * t * t * t))
    out.append(pts[-1])
    return out


def _resample(pts, step=0.025):
    out = [pts[0]]
    acc = 0.0
    for a, b in zip(pts[:-1], pts[1:]):
        seg = (b - a).length
        if seg == 0:
            continue
        t = step - acc
        while t <= seg:
            out.append(a + (b - a) * (t / seg))
            t += step
        acc = seg - (t - step)
    if (out[-1] - pts[-1]).length > 1e-4:
        out.append(pts[-1])
    return out


class Path:
    """Osa kanalu: body po 2,5 cm, delka, dno, tecna a krivost."""

    def __init__(self, ch):
        c = ch['ctrl']
        xy = [Vector((x, y, 0.0)) for x, y, z in c]
        pts = _resample(_catmull(xy))
        z0, z1 = c[0][2], c[-1][2]
        self.s = [0.0]
        for a, b in zip(pts[:-1], pts[1:]):
            self.s.append(self.s[-1] + (b - a).length)
        self.L = self.s[-1]
        self.p = [Vector((p.x, p.y, z0 + (z1 - z0) * s / self.L)) for p, s in zip(pts, self.s)]
        n = len(self.p)
        self.t, self.k = [], []
        for i in range(n):
            a = self.p[max(i - 2, 0)]
            b = self.p[min(i + 2, n - 1)]
            self.t.append(Vector((b.x - a.x, b.y - a.y, 0)).normalized())
        for i in range(n):
            a = self.t[max(i - 3, 0)]
            b = self.t[min(i + 3, n - 1)]
            ds = self.s[min(i + 3, n - 1)] - self.s[max(i - 3, 0)] or 1
            self.k.append(a.cross(b).z / ds)   # + = zatacka doleva

    def at(self, s):
        s = min(max(s, 0.0), self.L)
        lo, hi = 0, len(self.s) - 1
        while hi - lo > 1:
            m = (lo + hi) // 2
            if self.s[m] <= s:
                lo = m
            else:
                hi = m
        f = (s - self.s[lo]) / ((self.s[hi] - self.s[lo]) or 1)
        p = self.p[lo].lerp(self.p[hi], f)
        t = self.t[lo].lerp(self.t[hi], f).normalized()
        k = self.k[lo] * (1 - f) + self.k[hi] * f
        return p, t, k

    def nearest(self, x, y):
        """(vzdalenost v pudorysu, index) nejblizsiho bodu osy - hrube, pro kamen."""
        best = (1e9, 0)
        for i in range(0, len(self.p), 2):
            q = self.p[i]
            d = (q.x - x) ** 2 + (q.y - y) ** 2
            if d < best[0]:
                best = (d, i)
        return math.sqrt(best[0]), best[1]


# ---------------------------------------------------------------- site

def head_profile(d):
    """Vyska hladiny podle vzdalenosti za celem d [m] (0 = spicka). Nos je trochu vyssi."""
    if d <= 0:
        return 0.0
    x = d / HEAD
    if x >= 1.6:
        return 1.0
    base = min(x, 1.0) ** 0.42
    nose = 0.16 * math.exp(-((x - 0.62) / 0.28) ** 2)
    return base + nose


def _mesh_obj(name):
    o = bpy.data.objects.get(name)
    if o is None:
        me = bpy.data.meshes.new(name)
        o = bpy.data.objects.new(name, me)
        (bpy.data.collections.get(COL) or bpy.context.scene.collection).objects.link(o)
        o['meltR'] = 100.0  # material MeltSurface tim vypina radialni chladnuti (patri simulaci)
    return o


def _write(o, verts, faces, flowco, heat):
    me = o.data
    if len(me.vertices) != len(verts) or len(me.polygons) != len(faces):
        me.clear_geometry()
        me.from_pydata(verts, [], faces)
        for p in me.polygons:
            p.use_smooth = True
    else:
        me.vertices.foreach_set('co', [c for v in verts for c in v])
    a = me.attributes.get('flowco') or me.attributes.new('flowco', 'FLOAT_VECTOR', 'POINT')
    a.data.foreach_set('vector', [c for v in flowco for c in v])
    h = me.attributes.get('heat') or me.attributes.new('heat', 'FLOAT', 'POINT')
    h.data.foreach_set('value', heat)
    m = bpy.data.materials.get(MAT)
    if m and (not me.materials or me.materials[0] != m):
        me.materials.clear()
        me.materials.append(m)
    me.update()


def _ring_faces(nrings, k):
    faces = []
    for r in range(nrings - 1):
        for j in range(k):
            j2 = (j + 1) % k
            faces.append((r * k + j, r * k + j2, (r + 1) * k + j2, (r + 1) * k + j))
    faces.append(tuple(range(k))[::-1])
    faces.append(tuple((nrings - 1) * k + j for j in range(k)))
    return faces


def build_channel(ch, path, front, t, over=0.0):
    """Kov v kanalu od zacatku po `front` metru."""
    R = ch['R']
    depth = ch['depth']
    K = ARC + TOP
    verts, flow, heat = [], [], []
    front = max(front, 1e-3)
    vs = ch['v'] * SURF_V
    for r in range(RINGS):
        u = r / (RINGS - 1)
        s = front * (1 - (1 - u) ** 1.7)        # hustsi krouzky u cela
        p, tg, kk = path.at(s)
        side = tg.cross(Vector((0, 0, 1)))
        d = front - s
        f = head_profile(d + over * 3.0)
        # vlny: ubihaji po proudu
        wave = 0.008 * noise.noise(Vector((s * 2.2 - vs * t * 2.2, 0.0, t * 0.35)))
        wave += 0.005 * math.sin((s - vs * t) * 7.0 + noise.noise(Vector((s, t * 0.2, 3.0))) * 2.0)
        h = max(depth * f + wave * min(f, 1.0), 0.0)
        hh = min(h, R * 0.98)
        w = math.sqrt(max(2 * R * hh - hh * hh, 0.0))
        bank = max(min(-kk * (ch['v'] ** 2) / 9.81 * 0.45, 0.3), -0.3)
        cz = p.z + R
        Rl = R + 0.012  # dno kovu je o kousek v kameni (zadna spara)
        ang = math.asin(min(w / R, 1.0))
        ring = []
        for j in range(ARC):
            a = -ang + 2 * ang * j / (ARC - 1)
            ring.append((Rl * math.sin(a), cz - Rl * math.cos(a), 0.0))
        for j in range(TOP):
            q = 1 - 2 * (j + 1) / (TOP + 1)
            x = w * q
            dome = 0.014 * f * (1 - q ** 4)
            ripple = 0.004 * noise.noise(Vector((s * 6 - vs * t * 6, x * 8, t)))
            ring.append((x, p.z + h + dome + ripple + bank * x, 1.0))
        for x, z, top in ring:
            v = p + side * x
            verts.append((v.x, v.y, z))
            flow.append((s - vs * t, x, (z - p.z) * top))
            heat.append(max(0.0, min(1.0, 0.55 + 0.45 * min(d / (HEAD * 2.5), 1.0) - 0.25 * abs(x) / R)))
    return verts, _ring_faces(RINGS, K), flow, heat


def _pour_ends(pr):
    """Odkud proud tece a kam dopadne (svetove souradnice v tomto snimku)."""
    if 'tip' in pr:
        tip = bpy.data.objects[pr['tip']].matrix_world.translation.copy()
    else:
        P = _paths[pr['src']]
        p, tg, _ = P.at(P.L)
        dep = next(c for c in CHANNELS if c['name'] == pr['src'])['depth']
        tip = p + tg * 0.04 + Vector((0, 0, dep * 0.8))
    if 'land' in pr:
        land = Vector(pr['land'])
    else:
        q = _paths[pr['dst']].at(0.15)[0]
        land = Vector((q.x, q.y, q.z + 0.06))
    return tip, land


def build_pour(pr, t, on, off):
    """Proud: od `on` pada celo, po `off` se odtrhne konec a dopadne."""
    tip, land = _pour_ends(pr)
    g = 9.81
    T = math.sqrt(max(2 * (tip.z - land.z) / g, 1e-4))
    hor = Vector((land.x - tip.x, land.y - tip.y, 0.0))
    vx = hor.length / T
    d = hor.normalized() if hor.length > 1e-3 else Vector((0, -1, 0))
    side = d.cross(Vector((0, 0, 1)))
    head = min(t - on, T)
    tail = max(0.0, t - off) if off is not None else 0.0
    N, K = 40, 16
    verts, flow, heat = [], [], []
    w0 = pr.get('w', 0.075)
    sw, st = pr.get('sheet', (w0, w0 * 0.8))
    for r in range(N):
        tau = min(max(tail + (head - tail) * r / (N - 1), 0.0), T)
        c = tip + d * (vx * tau) + Vector((0, 0, -0.5 * g * tau * tau))
        sp = math.sqrt(vx * vx + (g * tau) ** 2)
        shrink = (max(vx, 0.6) / max(sp, 0.6)) ** 0.5 * 0.6 + 0.4
        cap_h = min(1.0, (head - tau) / 0.03 + 0.2) if head < T else 1.0
        cap_t = min(1.0, (tau - tail) / 0.03 + 0.2) if tail > 0 else 1.0
        cap = min(cap_h, cap_t)
        ra = sw * (shrink * 0.5 + 0.5) * cap      # sirka zavoje se zuzuje mene nez tloustka
        rb = st * shrink * cap
        tan = (d * vx + Vector((0, 0, -g * tau))).normalized()
        nrm = side.cross(tan).normalized()
        for j in range(K):
            a = 2 * math.pi * j / K
            wob = 1 + 0.12 * noise.noise(Vector((tau * 14 - t * 14, j * 0.6, t)))
            v = c + side * (math.cos(a) * ra * wob) + nrm * (math.sin(a) * rb * wob)
            verts.append((v.x, v.y, v.z))
            flow.append(((t - tau) * 2.0, math.cos(a) * ra, math.sin(a) * rb))
            heat.append(1.0)
    return verts, _ring_faces(N, K), flow, heat


# ---------------------------------------------------------------- casovani

_paths = {}
_pour_T = {}     # proud -> doba padu [s] (zmerena pri plnem nakloneni kotle)
_lights = []     # (svetlo, kanal, s, max energie)
_mold = {}       # puvodni meritko a energie formy


def schedule():
    """Casy [s]: start kanalu, konec kanalu, proudy (on, off, T)."""
    chs = {c['name']: c for c in CHANNELS}
    for c in CHANNELS:
        c['v'] = V
    starts, pours = {}, {}
    for pr in POURS:
        if isinstance(pr['on'], (int, float)):
            pours[pr['name']] = [pr['on'] / FPS, pr['off'] / FPS, _pour_T[pr['name']]]
            if 'dst' in pr:
                starts[pr['dst']] = pr['on'] / FPS + _pour_T[pr['name']]
    groups = {}
    for c in CHANNELS:
        if c.get('sync') and c['name'] in starts:
            groups.setdefault(c['sync'], []).append(c)
    arrive = {}
    for g, cs in groups.items():
        arrive[g] = max(starts[c['name']] + _paths[c['name']].L / V for c in cs)
        for c in cs:
            c['v'] = _paths[c['name']].L / (arrive[g] - starts[c['name']])
    for c in CHANNELS:
        if c['start'][0] == 'join' and c['start'][1] in arrive:
            starts[c['name']] = arrive[c['start'][1]]
    ends = {n: starts[n] + _paths[n].L / chs[n]['v'] for n in starts}
    for pr in POURS:
        if not isinstance(pr['on'], (int, float)) and pr['on'][1] in ends:
            on = ends[pr['on'][1]]
            pours[pr['name']] = [on, on + pr['off'][1] / FPS, _pour_T[pr['name']]]
    return starts, ends, pours


def milestones():
    starts, ends, pours = schedule()
    out = {}
    for n in starts:
        out['start_' + n] = round(starts[n] * FPS, 1)
        out['end_' + n] = round(ends[n] * FPS, 1)
    for n, (on, off, T) in pours.items():
        out['pour_on_' + n] = round(on * FPS, 1)
        out['pour_land_' + n] = round((on + T) * FPS, 1)
        out['pour_off_' + n] = round(off * FPS, 1)
    return out


def measure_pours():
    """Doba padu kazdeho proudu (u kotlu pri plnem nakloneni)."""
    sc = bpy.context.scene
    keep = sc.frame_current
    for pr in POURS:
        if 'hold' in pr:
            sc.frame_set(pr['hold'])
        tip, land = _pour_ends(pr)
        _pour_T[pr['name']] = math.sqrt(max(2 * (tip.z - land.z) / 9.81, 1e-4))
    sc.frame_set(keep)


def update(scene, *args):
    if not _paths or not _pour_T:
        return   # jeste neprobehl install()
    # po naliti kov stoji (kovani se renderuje jako smycka - nic se nesmi hybat)
    t = min(scene.frame_current, FREEZE) / FPS
    chs = {c['name']: c for c in CHANNELS}
    starts, ends, pours = schedule()
    for ch in CHANNELS:
        o = _mesh_obj('Metal' + ch['name'])
        st = starts.get(ch['name'])
        front = 0 if st is None else (t - st) * ch['v']
        o.hide_render = o.hide_viewport = front <= 0
        if front <= 0:
            continue
        path = _paths[ch['name']]
        # do soutoku/na vylevku celo dojde a zastavi se (dal tece dalsi kanal nebo proud);
        # hlava se pak "dotece" - za koncem uz neni celo, kanal je plny az k okraji
        over = max(front - path.L, 0.0)
        front = min(front, path.L)
        _write(o, *build_channel(ch, path, front, t, over))
    for pr in POURS:
        o = _mesh_obj('Metal' + pr['name'])
        info = pours.get(pr['name'])
        live = info is not None and info[0] < t < info[1] + info[2]
        o.hide_render = o.hide_viewport = not live
        if live:
            _write(o, *build_pour(pr, t, info[0], info[1]))
    for lo, cn, ls, emax in _lights:
        st = starts.get(cn)
        front = -1 if st is None else (t - st) * chs[cn]['v']
        k = max(0.0, min(1.0, (front - ls + 0.3) / 0.8))
        lo.data.energy = emax * k * (0.9 + 0.1 * noise.noise(Vector((t * 3, ls, 0))))
    # forma se plni z nalevky: kov se rozleje po dne a pak stoupa
    pm = pours.get('PM')
    o = _mesh_obj('MetalMold')
    if pm:
        k = (t - pm[0] - pm[2]) * FPS / MOLD_FILL
        # ve finale kov ve forme nahradi hotova karta (forging.py)
        o.hide_render = o.hide_viewport = k <= 0 or scene.frame_current >= o.get('hide_from', 1e9)
        if k > 0:
            _write(o, *build_mold_fill(min(k, 1.0), t))
            ml = bpy.data.objects.get('MoldLight')
            if ml and _mold:
                ml.data.energy = _mold['light'] * min(k * 1.5, 1.0)
    else:
        o.hide_render = o.hide_viewport = True


def _rrect(x, y, w, d, r):
    qx = abs(x) - (w / 2 - r)
    qy = abs(y) - (d / 2 - r)
    return math.hypot(max(qx, 0), max(qy, 0)) + min(max(qx, qy), 0) - r


_mold_grid = {}


def build_mold_fill(k, t, step=0.02):
    """Kov ve forme: k = 0..1. Do 60 % se rozlije od nalevky po dne, pak hladina stoupa."""
    if not _mold_grid:
        pts = []
        nx = int(CAV_W / step) + 1
        ny = int((CAV_D / 2 + 0.07 + CAV_D / 2) / step) + 1
        for j in range(ny):
            for i in range(nx):
                x = -CAV_W / 2 + i * (CAV_W / (nx - 1))
                y = -CAV_D / 2 + j * step
                inside = _rrect(x, y, CAV_W - 0.01, CAV_D - 0.01, CAV_R) < 0
                sprue = abs(x) < 0.14 and y < CAV_D / 2 + 0.07
                if inside or sprue:
                    pts.append((i, j, x, y))
        idx = {(i, j): n for n, (i, j, x, y) in enumerate(pts)}
        faces = []
        for (i, j), n in idx.items():
            q = [(i, j), (i + 1, j), (i + 1, j + 1), (i, j + 1)]
            if all(c in idx for c in q):
                faces.append(tuple(idx[c] for c in q))
        _mold_grid['pts'] = pts
        _mold_grid['faces'] = faces
    floor = MOLD_TOP - CAV_DEPTH
    full = MOLD_TOP - 0.006
    spread = min(k / 0.6, 1.0)
    level = floor + 0.012 + (full - floor - 0.012) * max(0.0, (k - 0.25) / 0.75)
    rmax = 0.95
    r = spread ** 0.7 * rmax
    verts, flow, heat = [], [], []
    for i, j, x, y in _mold_grid['pts']:
        dx, dy = x - (SPRUE[0] - MOLD_CX), y - SPRUE[1]
        dist = math.hypot(dx, dy)
        e = r - dist                          # >0 = kov uz tam je
        f = max(0.0, min(1.0, e / 0.08))
        f = math.sqrt(f)                      # zaoblene celo rozlevani
        z = (floor - 0.004) + (level - floor + 0.004) * f
        z += 0.003 * f * noise.noise(Vector((x * 9 - t * 2, y * 9, t)))
        verts.append((MOLD_CX + x, y, z))
        flow.append((dist - t * 0.6, x, y))
        heat.append(1.0 - 0.3 * max(0.0, k - 0.8) / 0.2)
    return verts, _mold_grid['faces'], flow, heat


# ---------------------------------------------------------------- kamen

def stone_height(x, y):
    """Vyska kamene v bode (x, y): plynula plocha nad dny drazek + vytesane drazky.
    Vraci (z, vzdalenost k nejblizsi ose) nebo (None, d), kdyz bod lezi mimo kamen."""
    EDGE = 0.95
    wsum = zsum = 0.0
    dmin = 1e9
    carve = 1e9
    for c in CHANNELS:
        P = _paths[c['name']]
        d, i = P.nearest(x, y)
        fl = P.p[i].z
        dmin = min(dmin, d)
        w = 1.0 / (d * d + 0.04)
        wsum += w
        zsum += w * (fl + c['R'] + 0.08)
        if d < c['R']:
            H = c['R'] + 0.08
            carve = min(carve, fl + H * (1 - math.sqrt(max(1 - (d / c['R']) ** 2, 0.0))))
    beak = y < FRONT
    if dmin > EDGE or y < LIP[1] or (beak and abs(x - LIP[0]) > BEAK_W):
        return None, dmin
    top = zsum / wsum
    # hrubost tesaneho kamene mimo drazky
    if dmin > 0.3:
        top += 0.025 * noise.noise(Vector((x * 1.6, y * 1.6, 0.5))) * min((dmin - 0.3) / 0.2, 1.0)
    # zaoblena horni hrana
    if beak:
        e = min(BEAK_W - abs(x - LIP[0]), y - LIP[1])
    else:
        e = min(EDGE - dmin, y - FRONT + (BEAK_W - abs(x - LIP[0]) if abs(x - LIP[0]) < BEAK_W else 0.0))
    rb = 0.14
    if e < rb:
        top -= rb - math.sqrt(max(rb * rb - (rb - e) ** 2, 0.0))
    return min(top, carve), dmin


def build_stone(step=0.03):
    """Velky kamen s vytesanymi drazkami (vrchni plocha jako mrizka, boky az k zemi)."""
    xs = [c[0] for ch in CHANNELS for c in ch['ctrl']]
    ys = [c[1] for ch in CHANNELS for c in ch['ctrl']]
    x0, x1 = min(xs) - 1.0, max(xs) + 1.0
    y0, y1 = LIP[1], max(ys) + 1.0
    nx = int((x1 - x0) / step) + 1
    ny = int((y1 - y0) / step) + 1
    bm = bmesh.new()
    grid = {}
    for j in range(ny):
        y = y0 + j * step
        for i in range(nx):
            x = x0 + i * step
            z, d = stone_height(x, y)
            if z is not None:
                grid[i, j] = bm.verts.new((x, y, z))
    for (i, j), v in grid.items():
        q = [(i, j), (i + 1, j), (i + 1, j + 1), (i, j + 1)]
        if all(k in grid for k in q):
            bm.faces.new([grid[k] for k in q])
    # boky: okrajove hrany vytahnout dolu k zemi
    bnd = [e for e in bm.edges if e.is_boundary]
    res = bmesh.ops.extrude_edge_only(bm, edges=bnd)
    for v in res['geom']:
        if isinstance(v, bmesh.types.BMVert):
            # zobak visi nad formou - jeho boky konci nad ni, zbytek kamene stoji na zemi
            v.co.z = BEAK_BOT if v.co.y < FRONT - 1e-4 else 0.0
    # stena pod zobakem (pod nim neni kamen, jen predni stena)
    a = [bm.verts.new((LIP[0] + sx * BEAK_W, FRONT, z)) for sx, z in ((-1, 0.0), (1, 0.0), (1, BEAK_BOT), (-1, BEAK_BOT))]
    bm.faces.new(a)
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces[:])
    # UV: pudorys nahore, na bocich obvod x vyska
    uv = bm.loops.layers.uv.new('UVMap')
    for f in bm.faces:
        n = f.normal
        for l in f.loops:
            co = l.vert.co
            if abs(n.z) > 0.5:
                l[uv].uv = (co.x / 2.0, co.y / 2.0)
            elif abs(n.x) > abs(n.y):
                l[uv].uv = (co.y / 2.0, co.z / 2.0)
            else:
                l[uv].uv = (co.x / 2.0, co.z / 2.0)
    me = bpy.data.meshes.get(STONE) or bpy.data.meshes.new(STONE)
    bm.to_mesh(me)
    bm.free()
    for p in me.polygons:
        p.use_smooth = True
    o = bpy.data.objects.get(STONE)
    if o is None:
        o = bpy.data.objects.new(STONE, me)
        bpy.data.collections[COL].objects.link(o)
    if not me.materials:
        me.materials.append(bpy.data.materials.get('dark_rock'))
    # svetla podel drazek: rozdelit stavajici FlowLight* rovnomerne po kanalech
    lights = sorted([l for l in bpy.data.objects if l.type == 'LIGHT' and l.name.startswith('FlowLight') and l.visible_get()],
                    key=lambda l: l.name)
    slots = []
    for c in CHANNELS:
        P = _paths[c['name']]
        n = max(1, round(P.L / 1.1))
        for k in range(n):
            slots.append((c['name'], P.L * (k + 0.5) / n))
    for l, (cn, s) in zip(lights, slots):
        p = _paths[cn].at(s)[0]
        l.location = (p.x, p.y, p.z + 0.45)
    for l in lights[len(slots):]:
        l.data.energy = 0.0
        l['unused'] = 1
    return o, len(me.vertices)


# ---------------------------------------------------------------- instalace

def bind_lights():
    """FlowLight* podel kanalu: max. energie (z jejich stare animace) a misto na ose."""
    _lights.clear()
    for o in bpy.data.objects:
        if o.type != 'LIGHT' or not o.name.startswith('FlowLight') or not o.visible_get() or o.get('unused'):
            continue
        if 'emax' not in o.data:
            e = o.data.energy
            ad = o.data.animation_data
            if ad and ad.action:
                for l in ad.action.layers:
                    for st in l.strips:
                        for cb in st.channelbags:
                            for fc in cb.fcurves:
                                if fc.data_path == 'energy':
                                    e = max(k.co[1] for k in fc.keyframe_points)
                o.data.animation_data_clear()
            o.data['emax'] = e
        p = o.matrix_world.translation
        best = None
        for c in CHANNELS:
            P = _paths[c['name']]
            d, i = P.nearest(p.x, p.y)
            if best is None or d < best[0]:
                best = (d, c['name'], P.s[i])
        if best and best[0] < 1.0:
            _lights.append((o, best[1], best[2], o.data['emax']))


def bind_mold():
    """Svetlo nad formou: max. energie z jeho stare animace, dal ho ridi update()."""
    ml = bpy.data.objects.get('MoldLight')
    if not ml:
        return
    if 'emax' not in ml.data:
        e = ml.data.energy
        ad = ml.data.animation_data
        if ad and ad.action:
            for l in ad.action.layers:
                for st in l.strips:
                    for cb in st.channelbags:
                        for fc in cb.fcurves:
                            if fc.data_path == 'energy':
                                e = max(k.co[1] for k in fc.keyframe_points)
            ml.data.animation_data_clear()
        ml.data['emax'] = e
    _mold['light'] = ml.data['emax']


def ensure_material():
    """MetalFlow = kopie MeltSurface, ale textura jede po atributu flowco (tece s kovem)."""
    if bpy.data.materials.get(MAT):
        return
    m = bpy.data.materials['MeltSurface'].copy()
    m.name = MAT
    nt = m.node_tree
    tc = next(n for n in nt.nodes if n.type == 'TEX_COORD')
    at = nt.nodes.new('ShaderNodeAttribute')
    at.attribute_name = 'flowco'
    at.location = tc.location
    for l in list(nt.links):
        if l.from_node == tc:
            nt.links.new(at.outputs['Vector'], l.to_socket)
    nt.nodes.remove(tc)


def install():
    ensure_material()
    hs = bpy.app.handlers.frame_change_post
    for h in list(hs):
        if getattr(h, '__name__', '') == 'metal_update':
            hs.remove(h)
    _paths.clear()
    _pour_T.clear()
    for ch in CHANNELS:
        _paths[ch['name']] = Path(ch)
    measure_pours()
    bind_lights()
    bind_mold()

    def metal_update(scene, *a):
        update(scene)
    hs.append(metal_update)
    update(bpy.context.scene)


install()
