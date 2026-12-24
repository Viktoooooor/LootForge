"""The orb: a gold sphere of big rounded plates laid round a flattened face in front - two rings
of six plates fanning out from the face, one big hexagonal plate at the back. The face: a thick glowing crystal ring, a segmented gold bezel and
a dark enamel medallion with our own emblem.
Opening: light leaks from every groove while the crystal ring winds up like a vault lock, then the
orb bursts - every plate flies off on its own tumbling path, the face shoots forward and its ring
breaks away, and a glowing heart of crystals is left in the middle.
Shape after the user's reference picture, modelled by hand (no game files, own emblem).

Same parts as build_chest() - see containers.py.
"""

import math

import bmesh
import bpy
from mathutils import Matrix, Quaternion, Vector

from chest import VEIN_GROUPS, chest_materials, hex_path, ribbon
from common import emission, place, set_smooth, take
from containers import _rig, _veins, disc, gem, lathe
from shrine import MAGIC

ORB_R = 0.46
ORB_C = 0.5
PORT = Vector((0.0, -math.cos(math.radians(40)), math.sin(math.radians(40))))   # smer celniho kruhu
PORT_A = 0.56         # uhlovy polomer celniho kruhu (rad)


def orb_radius(z):
    return math.sqrt(max(0.0, ORB_R ** 2 - (z - ORB_C) ** 2))


def orb_prof(a0, a1, n=36, r=ORB_R):
    """Profil koule od zemepisne sirky a0 do a1 (stupne)."""
    out = []
    for i in range(n + 1):
        a = math.radians(a0 + (a1 - a0) * i / n)
        out.append((r * math.cos(a), ORB_C + r * math.sin(a)))
    return out


def torus(name, R, r, mat, seg=128, ring=16):
    bpy.ops.mesh.primitive_torus_add(major_radius=R, minor_radius=r, major_segments=seg, minor_segments=ring)
    o = take(bpy.context.active_object)
    o.name = name
    o.data.materials.append(mat)
    set_smooth(o)
    return o


def frame_at(d, dist):
    """Matice: osa Z ve smeru d (od stredu koule), pocatek `dist` od stredu."""
    z = Vector(d).normalized()
    x = Vector((0, 0, 1)).cross(z)
    x = x.normalized() if x.length > 1e-4 else Vector((1, 0, 0))
    y = z.cross(x)
    m = Matrix((x, y, z)).transposed().to_4x4()
    m.translation = Vector((0, 0, ORB_C)) + z * dist
    return m


RING_A = 1.28        # hranice vnitrniho a vnejsiho vence plattu (uhel od osy celniho kruhu)
BACK = 2.2           # rohy zadniho sestiuhelniku


def port_dir(th, ph):
    """Smer na kouli v souradnicich celniho kruhu: th od jeho osy, ph kolem ni."""
    R3 = frame_at(PORT, 0.0).to_3x3()
    return (R3 @ Vector((math.sin(th) * math.cos(ph), math.sin(th) * math.sin(ph), math.cos(th)))).normalized()


def _arc(a, b, n):
    return [a.slerp(b, k / n) if hasattr(a, 'slerp') else a.lerp(b, k / n).normalized() for k in range(n)]


def plate_cells(n=6, N=10):
    """Bunky platu: (stred, obrys). Vnitrni venec od kruhu do RING_A, vnejsi od RING_A k zadnimu
    sestiuhelniku (posunuty o pul), zadni sestiuhelnik."""
    step = 2 * math.pi / n
    cells = []
    th0 = PORT_A + 0.03
    for k in range(n):
        p0, p1 = k * step, (k + 1) * step
        pts = [port_dir(th0, p0 + (p1 - p0) * q / N) for q in range(N)]
        pts += [port_dir(th0 + (RING_A - th0) * q / N, p1) for q in range(N)]
        pts += [port_dir(RING_A, p1 - (p1 - p0) * q / N) for q in range(N)]
        pts += [port_dir(RING_A - (RING_A - th0) * q / N, p0) for q in range(N)]
        cells.append((port_dir((th0 + RING_A) / 2, (p0 + p1) / 2), pts))
    corner = [port_dir(BACK, (k + 0.5) * step) for k in range(n)]
    for k in range(n):
        p0, p1 = (k - 0.5) * step, (k + 0.5) * step
        pts = [port_dir(RING_A, p0 + (p1 - p0) * q / N) for q in range(N)]
        pts += [port_dir(RING_A + (BACK - RING_A) * q / N, p1) for q in range(N)]
        pts += _arc(corner[k], corner[k - 1], N)
        pts += [port_dir(BACK - (BACK - RING_A) * q / N, p0) for q in range(N)]
        cells.append((port_dir((RING_A + BACK) / 2, k * step), pts))
    back = []
    for k in range(n):
        back += _arc(corner[k], corner[(k + 1) % n], N)
    cells.append((-PORT, back))
    return cells


# profil platu: (podil cesty od stredu k okraji, vyska nad koulí) od okraje dovnitr
PANEL = ((1.0, -0.03), (1.0, 0.004), (0.985, 0.016), (0.92, 0.02), (0.89, 0.008), (0.85, 0.008), (0.82, 0.02),
         (0.5, 0.026), (0.0, 0.03))


def _mesh(name, bm, mats):
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    me = bpy.data.meshes.new(name)
    bm.to_mesh(me)
    bm.free()
    o = bpy.data.objects.new(name, me)
    for mt in mats:
        o.data.materials.append(mt)
    set_smooth(o)
    return o


def plate(name, c, bound, mats, val):
    """Jeden zaobleny plat s obrubou, vnitrnim stupnem a rubem (pri vybuchu je videt z obou stran).
    Vraci (plat, linka v drazce = zilky 2, linka na hrane = zilky 3, podklad ve spare = svetlo zevnitr)."""
    c0 = Vector((0, 0, ORB_C))
    full = [q.normalized() for q in bound]
    bound = [c.lerp(q, 0.975).normalized() for q in bound]      # spara mezi platy

    def ring(sh, h, src=bound):
        return [c.lerp(q, sh).normalized() * (ORB_R + h) + c0 for q in src]

    bm = bmesh.new()
    lay = bm.faces.layers.float.new('tile')
    rings = [[bm.verts.new(p_) for p_ in ring(sh, h)] for sh, h in PANEL[:-1]]
    tip = bm.verts.new(c * (ORB_R + PANEL[-1][1]) + c0)
    faces = []
    for r0, r1 in zip(rings, rings[1:]):
        m = len(r0)
        for k in range(m):
            q = (k + 1) % m
            faces.append(bm.faces.new((r0[k], r0[q], r1[q], r1[k])))
    m = len(rings[-1])
    for k in range(m):
        faces.append(bm.faces.new((rings[-1][k], rings[-1][(k + 1) % m], tip)))
    # rub: tmave zlato
    back = bm.verts.new(c * (ORB_R - 0.03) + c0)
    for k in range(m):
        f = bm.faces.new((rings[0][(k + 1) % m], rings[0][k], back))
        f.material_index = 1
        faces.append(f)
    for f in faces:
        f[lay] = val
    body = _mesh(name, bm, mats[:2])
    mod = body.modifiers.new('bevel', 'BEVEL')
    mod.width = 0.003
    mod.segments = 2
    mod.limit_method = 'ANGLE'
    mod.angle_limit = math.radians(20)

    def strip(nm, a, b_, h, mat):
        bm_ = bmesh.new()
        lo = [bm_.verts.new(p_) for p_ in ring(a, h)]
        hi = [bm_.verts.new(p_) for p_ in ring(b_, h)]
        for k in range(len(lo)):
            q = (k + 1) % len(lo)
            bm_.faces.new((lo[k], lo[q], hi[q], hi[k]))
        return _mesh(nm, bm_, [mat])
    v2 = strip(name + 'V2', 0.885, 0.855, 0.0095, mats[2])
    v3 = strip(name + 'V3', 0.96, 0.94, 0.0195, mats[3])
    # podklad ve spare: cely obrys bez zmenseni, kousek pod povrchem
    bm = bmesh.new()
    rs = [[bm.verts.new(c.lerp(q, sh).normalized() * (ORB_R - 0.006) + c0) for q in full] for sh in (1.0, 0.7, 0.4)]
    tp = bm.verts.new(c * (ORB_R - 0.006) + c0)
    for r0, r1 in zip(rs, rs[1:]):
        for k in range(len(r0)):
            q = (k + 1) % len(r0)
            bm.faces.new((r0[k], r0[q], r1[q], r1[k]))
    for k in range(len(rs[-1])):
        bm.faces.new((rs[-1][k], rs[-1][(k + 1) % len(rs[-1])], tp))
    under = _mesh(name + 'Seam', bm, [mats[4]])
    return body, v2, v3, under


def rivets(name, points, r, mat):
    """Nyty: male polokoule v bodech (pozice, normala)."""
    bm = bmesh.new()
    for pos, nrm in points:
        z = Vector(nrm).normalized()
        x = Vector((0, 0, 1)).cross(z)
        x = x.normalized() if x.length > 1e-4 else Vector((1, 0, 0))
        y = z.cross(x)
        M = Matrix((x, y, z)).transposed().to_4x4()
        M.translation = Vector(pos)
        bmesh.ops.create_uvsphere(bm, u_segments=10, v_segments=6, radius=r, matrix=M @ Matrix.Diagonal((1, 1, 0.6, 1)))
    me = bpy.data.meshes.new(name)
    bm.to_mesh(me)
    bm.free()
    obj = bpy.data.objects.new(name, me)
    obj.data.materials.append(mat)
    set_smooth(obj)
    return obj


def boxes(name, mats, mat):
    """Hranolky (zarezy, vystupky) - kazdy dany matici (posun, natoceni, rozmery)."""
    bm = bmesh.new()
    for M in mats:
        bmesh.ops.create_cube(bm, size=1.0, matrix=M)
    me = bpy.data.meshes.new(name)
    bm.to_mesh(me)
    bm.free()
    obj = bpy.data.objects.new(name, me)
    obj.data.materials.append(mat)
    mod = obj.modifiers.new('bevel', 'BEVEL')
    mod.width = 0.002
    mod.segments = 2
    return obj


def gold_material(name):
    """Zlato brneni: v zahybech patina (AO), kazdy plat trochu jiny odstin a lesk, jemne skrabance."""
    mat = bpy.data.materials.new(name)
    mat.use_nodes = True
    nt = mat.node_tree
    b = next(n for n in nt.nodes if n.type == 'BSDF_PRINCIPLED')
    b.inputs['Metallic'].default_value = 1.0
    L = nt.links.new

    ao = nt.nodes.new('ShaderNodeAmbientOcclusion')
    ao.samples = 8
    ao.inputs['Distance'].default_value = 0.03
    attr = nt.nodes.new('ShaderNodeAttribute')
    attr.attribute_name = 'tile'
    coord = nt.nodes.new('ShaderNodeTexCoord')

    def mix(fac, a, b_):
        n = nt.nodes.new('ShaderNodeMix')
        n.data_type = 'RGBA'
        if isinstance(fac, float):
            n.inputs[0].default_value = fac
        else:
            L(fac, n.inputs[0])
        for sock, v in ((n.inputs[6], a), (n.inputs[7], b_)):
            if isinstance(v, tuple):
                sock.default_value = (*v, 1)
            else:
                L(v, sock)
        return n.outputs[2]

    def math_(op, a, b_=None):
        n = nt.nodes.new('ShaderNodeMath')
        n.operation = op
        for sock, v in ((n.inputs[0], a), (n.inputs[1], b_)):
            if v is None:
                continue
            if isinstance(v, float):
                sock.default_value = v
            else:
                L(v, sock)
        return n.outputs[0]

    # odstin platu: od tmavsiho cervenaveho zlata po svetle
    tint = mix(attr.outputs['Fac'], (0.95, 0.42, 0.09), (1.0, 0.6, 0.18))
    # patina v zahybech (kde je AO nizke)
    dirt = math_('MULTIPLY', math_('POWER', math_('SUBTRACT', 1.0, ao.outputs['AO']), 1.6), 0.75)
    col = mix(dirt, tint, (0.09, 0.05, 0.02))
    L(col, b.inputs['Base Color'])
    # lesk: plat od platu, v zahybech matnejsi, jemny sum
    noise = nt.nodes.new('ShaderNodeTexNoise')
    noise.inputs['Scale'].default_value = 90
    noise.inputs['Detail'].default_value = 6
    L(coord.outputs['Object'], noise.inputs['Vector'])
    rough = math_('ADD', math_('MULTIPLY', attr.outputs['Fac'], 0.12), 0.16)
    rough = math_('ADD', rough, math_('MULTIPLY', noise.outputs['Fac'], 0.12))
    rough = math_('ADD', rough, math_('MULTIPLY', dirt, 0.3))
    L(rough, b.inputs['Roughness'])
    # skrabance: hodne jemny protahly sum jako vyska
    scr = nt.nodes.new('ShaderNodeTexNoise')
    scr.inputs['Scale'].default_value = 700
    scr.inputs['Detail'].default_value = 2
    scr.inputs['Distortion'].default_value = 3.0
    L(coord.outputs['Object'], scr.inputs['Vector'])
    bump = nt.nodes.new('ShaderNodeBump')
    bump.inputs['Strength'].default_value = 0.06
    bump.inputs['Distance'].default_value = 0.0004
    L(scr.outputs['Fac'], bump.inputs['Height'])
    L(bump.outputs['Normal'], b.inputs['Normal'])
    return mat


def _principled(name, color, metal, rough, coat=0.0):
    mat = bpy.data.materials.new(name)
    mat.use_nodes = True
    b = next(n for n in mat.node_tree.nodes if n.type == 'BSDF_PRINCIPLED')
    b.inputs['Base Color'].default_value = (*color, 1)
    b.inputs['Metallic'].default_value = metal
    b.inputs['Roughness'].default_value = rough
    b.inputs['Coat Weight'].default_value = coat
    return mat


def build_orb(col):
    m = chest_materials()
    gold = gold_material('OrbGold')
    enamel = _principled('OrbEnamel', (0.005, 0.03, 0.12), 0.25, 0.22, coat=1.0)
    ent = enamel.node_tree
    wave = ent.nodes.new('ShaderNodeTexWave')
    wave.wave_type = 'RINGS'
    wave.rings_direction = 'Z'
    wave.inputs['Scale'].default_value = 40
    ent.links.new(ent.nodes.new('ShaderNodeTexCoord').outputs['Object'], wave.inputs['Vector'])
    eb = ent.nodes.new('ShaderNodeBump')
    eb.inputs['Strength'].default_value = 0.2
    eb.inputs['Distance'].default_value = 0.0006
    ent.links.new(wave.outputs['Fac'], eb.inputs['Height'])
    ent.links.new(eb.outputs['Normal'], next(n for n in ent.nodes if n.type == 'BSDF_PRINCIPLED').inputs['Normal'])
    # krystalovy prstenec: modre sklo, ktere svitit samo (jako na predloze)
    ring_mat = _principled('OrbCrystalRing', (0.0, 0.09, 0.6), 0.0, 0.14, coat=0.4)
    rb = next(n for n in ring_mat.node_tree.nodes if n.type == 'BSDF_PRINCIPLED')
    rb.inputs['Transmission Weight'].default_value = 0.0
    rb.inputs['IOR'].default_value = 1.5
    rb.inputs['Emission Color'].default_value = (0.0, 0.22, 1.0, 1)
    rb.inputs['Emission Strength'].default_value = 1.8

    import random
    rnd = random.Random(11)
    hinge = (0.0, 0.0, ORB_C)
    root, pivot, put = _rig(col, 'Orb', hinge)
    vein, veins = _veins()
    seam_mat = emission('SeamGlow', strength=0.0)
    c0 = Vector((0, 0, ORB_C))

    def hub_at(name, P, parent=root, parent_P=None):
        """Prazdny objekt v bode P (prostor korene), otaci se osou a uhlem."""
        h = bpy.data.objects.new(name, None)
        col.objects.link(h)
        h.rotation_mode = 'AXIS_ANGLE'
        h.parent = parent
        if parent_P is not None:
            h.matrix_parent_inverse = Matrix.Translation(parent_P).inverted()
        h.location = P
        return h

    def attach(obj, hub, P):
        col.objects.link(obj)
        obj.parent = hub
        obj.matrix_parent_inverse = Matrix.Translation(P).inverted()
        return obj

    # --- platy: kazdy na vlastnim hubu, pri vybuchu odleti po sve draze ---
    plates = []
    seam = None
    for k, (c, bound) in enumerate(plate_cells()):
        P = c0 + c * ORB_R
        h = hub_at(f'Plate{k}', P)
        body, v2, v3, under = plate(f'OrbPlate{k}', c, bound, [gold, m['gold_dark'], bpy.data.materials['VeinGlow2'],
                                                              bpy.data.materials['VeinGlow3'], seam_mat], rnd.random())
        attach(body, h, P)
        under.lightgroup = MAGIC
        attach(under, h, P)
        seam = seam or under
        vein(2, v2, lambda o, *_a, h=h, P=P: attach(o, h, P), False)
        vein(3, v3, lambda o, *_a, h=h, P=P: attach(o, h, P), False)
        axis = Vector((rnd.uniform(-1, 1), rnd.uniform(-1, 1), rnd.uniform(-1, 1))).normalized()
        plates.append((h, P, c, axis, rnd.uniform(2.5, 5.0) * rnd.choice((-1, 1)), 0.08 * c.angle(PORT) / math.pi))

    # --- celni kruh: zplostela tvar koule, krystalovy prstenec, obruba, medailon ---
    cr = ORB_R * math.sin(PORT_A)
    cz = ORB_R * math.cos(PORT_A)
    F = frame_at(PORT, cz)
    at = lambda h: F @ Matrix.Translation((0, 0, h))
    Pf = F.translation.copy()
    face_hub = hub_at('OrbFaceHub', Pf)
    spin_hub = hub_at('OrbSpinHub', Pf)        # prstenec a obruba: toci se jako zamek, po vybuchu vodorovny portal
    spin_hub.rotation_mode = 'QUATERNION'
    on_face = lambda o, *_a: attach(o, face_hub, Pf)
    on_spin = lambda o, *_a: attach(o, spin_hub, Pf)
    face = disc('OrbFace', cr - 0.01, 0.05, m['gold_dark'], seg=96)
    face.matrix_basis = at(-0.02)
    on_face(face)
    crystal_ring = torus('OrbCrystalRing', cr - 0.03, 0.036, ring_mat, seg=96, ring=20)
    crystal_ring.matrix_basis = at(0.012)
    on_spin(crystal_ring)
    outer = torus('OrbFaceRim', cr + 0.004, 0.014, gold, seg=96, ring=12)
    outer.matrix_basis = at(0.0)
    on_face(outer)
    bez = torus('OrbBezel', cr - 0.085, 0.022, gold, seg=96, ring=14)
    bez.matrix_basis = at(0.03)
    on_spin(bez)
    on_spin(boxes('OrbBezelSeg', [at(0.05) @ Matrix.Rotation(q * math.pi / 6, 4, 'Z') @ Matrix.Translation((cr - 0.085, 0, 0))
                              @ Matrix.Diagonal((0.05, 0.03, 0.012, 1)) for q in range(12)], gold))
    on_spin(boxes('OrbBezelCut', [at(0.046) @ Matrix.Rotation((q + 0.5) * math.pi / 6, 4, 'Z') @ Matrix.Translation((cr - 0.085, 0, 0))
                              @ Matrix.Diagonal((0.055, 0.008, 0.01, 1)) for q in range(12)], m['gold_dark']))
    med_r = cr - 0.11
    med = lathe('OrbMedallion', [(med_r, 0.0), (med_r, 0.03)] + [(med_r * math.cos(a), 0.03 + 0.03 * math.sin(a))
                                                                 for a in (math.pi / 2 * i / 10 for i in range(1, 11))], enamel, 96)
    med.matrix_basis = at(0.0)
    on_face(med)
    rim = torus('OrbMedRim', med_r, 0.01, gold, seg=96, ring=10)
    rim.matrix_basis = at(0.03)
    on_face(rim)
    # vlastni znak: zlaty sestiuhelnik, tri paprsky a krystal uprostred
    emb_h = 0.062
    emb = ribbon('OrbEmblem', hex_path(0.055, rot=0), 0.018, 0.016, gold, closed=True)
    emb.matrix_basis = at(emb_h)
    on_face(emb)
    for q in range(3):
        a = math.pi / 2 + q * 2 * math.pi / 3
        spoke = ribbon('OrbSpoke', [(0.072 * math.cos(a), 0.072 * math.sin(a)), (0.1 * math.cos(a), 0.1 * math.sin(a))],
                       0.02, 0.014, gold)
        spoke.matrix_basis = at(emb_h - 0.008)
        on_face(spoke)
    crystal = gem('Crystal', 0.034, 0.045, m['crystal'])
    crystal.matrix_basis = at(emb_h) @ Matrix.Rotation(math.radians(-90), 4, 'X')
    on_face(crystal)
    v1 = torus('Vein1', cr - 0.03, 0.006, m['gold'], seg=96, ring=8)      # linka v krystalu sviti barvou rarity
    v1.matrix_basis = at(0.05)
    vein(1, v1, on_spin, True)
    v1b = torus('Vein1', med_r - 0.012, 0.004, m['gold'], seg=96, ring=8)
    v1b.matrix_basis = at(0.034)
    vein(1, v1b, on_face, True)

    # --- srdce: koule svetla v kruhu krystalu, schovane uvnitr - po vybuchu zustane ve stredu ---
    heart = hub_at('OrbHeart', c0)
    bm = bmesh.new()
    bmesh.ops.create_icosphere(bm, subdivisions=3, radius=0.16)
    core = attach(_mesh('OrbCore', bm, [emission('CoreGlow', strength=0.0)]), heart, c0)
    core.matrix_basis = Matrix.Translation(c0)
    dirs = [Vector((math.cos(a) * math.cos(e), math.sin(a) * math.cos(e), math.sin(e)))
            for a, e in [(k * math.pi / 3 + (0.5 if k % 2 else 0), (0.35 if k % 2 else -0.25)) for k in range(6)]
            + [(0, 1.45), (1.0, -1.4)]]
    for k, d in enumerate(dirs):
        g = gem('OrbHeartGem', 0.05 + 0.015 * (k % 3), 0.17 + 0.05 * (k % 2), m['crystal'])
        g.matrix_basis = frame_at(d, 0.1) @ Matrix.Rotation(math.radians(-90), 4, 'X')
        attach(g, heart, c0)

    lid_at = [1.2]

    def pose(t, lid, fps):
        lid_at[0] = lid
        return Vector(hinge), (0, 0, 0)        # nic se neodklapi - vsechno dela vybuch (extra)

    def ex(u, fast, slow):
        return (1 - math.exp(-u * fast)) if u > 0 else 0.0

    def extra(f, t, key):
        lid = lid_at[0]
        side = PORT.cross(Vector((0, 0, 1))).normalized()
        if t is None or t < lid:
            a = 0.0 if t is None else (t / lid) ** 1.6
            tt = 0.0 if t is None else t
            # vzpirani: platy se chveji ven, prstenec se roztaci jako zamek trezoru
            for i, (h, P, c, axis, spin, _d) in enumerate(plates):
                d = 0.012 * a * (0.5 + 0.5 * math.sin(tt * 41 + i * 1.7))
                key(h, 'location', f, P + c * d)
                key(h, 'rotation_axis_angle', f, (0.04 * a * math.sin(tt * 33 + i), *axis))
            key(face_hub, 'location', f, Pf + PORT * 0.015 * a)
            key(face_hub, 'rotation_axis_angle', f, (0.0, *side))
            key(spin_hub, 'location', f, Pf + PORT * 0.015 * a)
            key(spin_hub, 'rotation_quaternion', f, Quaternion(PORT, math.radians(900) * a * a))
            key(spin_hub, 'scale', f, (1, 1, 1))
            key(heart, 'rotation_axis_angle', f, (tt * 0.8, 0, 0, 1))
            key(heart, 'location', f, c0)
            sc = 0.85 + 0.15 * a
            key(heart, 'scale', f, (sc, sc, sc))
            return
        u0 = t - lid
        for i, (h, P, c, axis, spin, delay) in enumerate(plates):
            u = max(0.0, u0 - delay)
            d = 0.8 * ex(u, 5.5, 0) + 0.16 * u
            key(h, 'location', f, P + c * d + Vector((0, 0, 0.1 * u)))
            key(h, 'rotation_axis_angle', f, (spin * ex(u, 2.2, 0) + 0.35 * u * math.copysign(1, spin), *axis))
        # medailon odleti dopredu a dolu a prevraci se
        dist = 0.55 * ex(u0, 4.5, 0) + 0.1 * u0
        key(face_hub, 'location', f, Pf + PORT * dist - Vector((0, 0, 0.35 * ex(u0, 1.6, 0) + 0.08 * u0)))
        key(face_hub, 'rotation_axis_angle', f, (math.radians(70) * ex(u0, 2.0, 0) + 0.6 * u0, *side))
        # krystalovy prstenec se oddeli, sklopi do vodorovne a vystoupa nad srdce jako portal
        k = ex(u0, 3.2, 0)
        tilt = Quaternion((1, 0, 0, 0)).slerp(PORT.rotation_difference(Vector((0, 0, 1))), k)
        spin = Quaternion(PORT, math.radians(900) + math.radians(1440) * ex(u0, 1.5, 0) + 0.8 * u0)
        key(spin_hub, 'rotation_quaternion', f, tilt @ spin)
        key(spin_hub, 'location', f, Pf.lerp(c0 + Vector((0, 0, 0.42)), k) + PORT * 0.12 * math.sin(math.pi * min(1.0, u0 * 1.6)))
        sc = 1 + 0.9 * ex(u0, 3.5, 0)
        key(spin_hub, 'scale', f, (sc, sc, sc))
        key(heart, 'rotation_axis_angle', f, (t * 0.8 + math.radians(200) * ex(u0, 2.5, 0), 0, 0, 1))
        key(heart, 'location', f, c0 + Vector((0, 0, 0.16 * ex(u0, 2.5, 0))))      # srdce po vybuchu vystoupa
        sc = 1.25 + 0.5 * math.exp(-u0 * 4)
        key(heart, 'scale', f, (sc, sc, sc))

    return {'root': root, 'pivot': pivot, 'seam': seam, 'core': core, 'crystal': crystal, 'veins': veins,
            'pose': pose, 'extra': extra, 'mouth': ORB_C + 0.05, 'centre': ORB_C, 'light_z': ORB_C}
