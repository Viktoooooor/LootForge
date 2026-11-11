"""Kovani po naliti do formy: kladivo, cekani na klik, uder, finale (foundry.blend).

Rozhodnuti uzivatele: hrac kliká jako u truhly ve svatyni - kazdy klik = uder obriho
hextech kladiva do jeste zhave karty a rarita o stupen vys. Na konci forma praskne
a karta se zvedne ke kamere (appka pres ni polozi skutecnou kartu).

Casova osa (snimky, 30 fps) - kazdy zaber se renderuje zvlast:
  intro   1 .. LOOP0-1        kotle, kameny, forma; od IN0 prileti kladivo
  loop    LOOP0 .. +LOOP      kladivo visi nad formou (bezesva smycka)
  strike  STRIKE0 .. +STRIKE  jeden uder; zacina a konci presne v pozici smycky
  finale  FINALE0 .. +FINALE  posledni uder, forma praskne, karta se zvedne

V Blenderu:  exec(open(r'F:/.ABAS/LeagueAPI/gamba/scripts/foundry/forging.py').read())
"""
import math
import bpy
import bmesh
from mathutils import Vector, Euler, Matrix

COL = 'Foundry'
IN0, LOOP0, LOOP = 205, 240, 60
STRIKE0, STRIKE = 320, 24
FINALE0, FINALE = 360, 110
IMPACT = 11                    # snimek dopadu v uderu (relativne)

MOLD = Vector((-0.12, 0.0, 2.21))     # stred vrsku formy (anvil.py)
CAM = ((-0.35, -6.3, 3.35), (-0.05, 0.0, 3.95))   # zaber kovani: kamera, cil
FINAL_CAM = ((-0.55, -2.75, 3.45), (-0.12, -0.6, 3.22))   # konec finale: kamera u karty
CARD_END = (-0.12, -0.7, 3.2)                             # kam karta vystoupa

# buchar shora (hammer.py): vyska berana nad kartou [m]; 0 = uderna plocha na karte
READY = 1.35      # pist drzi berana nahore (cekani na klik)
LIFT = 1.47       # pred uvolnenim ho pist jeste kousek nadzvedne
BOUNCE = 0.045    # odpruzeni po dopadu
TOPOUT = 2.3      # finale: beran vyjede nahoru, at karta muze ven


def _fcurves(idb):
    out = []
    ad = idb.animation_data
    if ad and ad.action:
        for l in ad.action.layers:
            for st in l.strips:
                for cb in st.channelbags:
                    out += list(cb.fcurves)
    return out


def _key(o, f, loc=None, rot=None, interp='BEZIER'):
    if loc is not None:
        o.location = loc
        o.keyframe_insert('location', frame=f)
    if rot is not None:
        o.rotation_euler = rot
        o.keyframe_insert('rotation_euler', frame=f)


def _ease(t):
    return t * t * (3 - 2 * t)


def _lerp_pose(a, b, t):
    la, ra = a
    lb, rb = b
    return la.lerp(lb, t), tuple(x + (y - x) * t for x, y in zip(ra, rb))


def _strike_curve(final=False):
    """Vyska berana po snimcich uderu (relativne od 0)."""
    out = []
    for k in range(STRIKE + 1 if not final else FINALE + 1):
        if k <= 3:                                   # nadzvednuti
            z = READY + (LIFT - READY) * _ease(k / 3)
        elif k <= IMPACT:                            # volny pad - zrychluje
            t = (k - 3) / (IMPACT - 3)
            z = LIFT * (1 - t * t)
        elif k == IMPACT + 1:                        # odpruzeni
            z = BOUNCE
        elif k == IMPACT + 2:
            z = BOUNCE * 0.3
        elif not final:                              # pist vytahne berana zpet
            t = _ease((k - IMPACT - 2) / (STRIKE - IMPACT - 2))
            z = BOUNCE * 0.3 * (1 - t) + READY * t
        else:                                        # finale: chvili lezi, pak vyjede nahoru
            t = _ease(max(0.0, min((k - IMPACT - 8) / 24, 1.0)))
            z = BOUNCE * 0.3 * (1 - t) + TOPOUT * t
        out.append((k, z))
    return out


def animate_hammer():
    ram = bpy.data.objects['PressRam']
    ram.animation_data_clear()

    def key(f, z):
        ram.location = (0, 0, z)
        ram.keyframe_insert('location', index=2, frame=f)

    # uvod a smycka: beran drzeny nahore (ve smycce se nehybe)
    key(1, READY)
    key(LOOP0, READY)
    key(LOOP0 + LOOP, READY)
    for k, z in _strike_curve():
        key(STRIKE0 + k, z)
    for k, z in _strike_curve(final=True):
        key(FINALE0 + k, z)
    for fc in _fcurves(ram):
        for kp in fc.keyframe_points:
            kp.interpolation = 'LINEAR'


def animate_camera():
    cam = bpy.data.objects['CamShort']
    tgt = bpy.data.objects['CamShortTgt']
    for o in (cam, tgt):
        for fc in _fcurves(o):
            kps = fc.keyframe_points
            for i in reversed(range(len(kps))):
                if kps[i].co[0] >= IN0:
                    kps.remove(kps[i])
    # konec plneni formy (zaber z metal casti), odtud kamera odjede na kovani
    for o, p in ((cam, (-0.6, -1.2, 3.1)), (tgt, (-0.12, 0.02, 2.2))):
        o.location = p
        o.keyframe_insert('location', frame=IN0)
    c0, t0 = Vector(CAM[0]), Vector(CAM[1])
    view = (t0 - c0).normalized()
    cd = cam.data
    cd.animation_data_clear()
    cd.shift_x = cd.shift_y = 0.0
    cd.keyframe_insert('shift_x', frame=1)
    cd.keyframe_insert('shift_y', frame=1)

    def put(f, dc=Vector(), dt=Vector(), sh=(0.0, 0.0)):
        cam.location = c0 + dc
        tgt.location = t0 + dt
        cam.keyframe_insert('location', frame=f)
        tgt.keyframe_insert('location', frame=f)
        cd.shift_x, cd.shift_y = sh
        cd.keyframe_insert('shift_x', frame=f)
        cd.keyframe_insert('shift_y', frame=f)

    for f in (LOOP0, LOOP0 + LOOP):
        put(f)
    # uder: kamera se pri padu berana zrychlene priblizi a skloni za nim, pri dopadu
    # se otrese (doznivajici) a pak se vrati - konec = zacatek smycky
    for f0, final in ((STRIKE0, False), (FINALE0, True)):
        n = STRIKE if not final else 40
        for k, dc, dt, sh in camera_shake(n, final):
            put(f0 + k, dc, dt, sh)
    # finale: kamera se priblizi ke karte, ktera stoupa
    cam.location = FINAL_CAM[0]
    tgt.location = FINAL_CAM[1]
    cam.keyframe_insert('location', frame=FINALE0 + FINALE)
    tgt.keyframe_insert('location', frame=FINALE0 + FINALE)
    for o in (cam, tgt):
        for fc in _fcurves(o):
            for kp in fc.keyframe_points:
                if kp.co[0] >= LOOP0:
                    in_hit = (STRIKE0 <= kp.co[0] <= STRIKE0 + STRIKE) or (FINALE0 <= kp.co[0] < FINALE0 + 40)
                    kp.interpolation = 'LINEAR' if in_hit else 'BEZIER'
                    kp.handle_left_type = kp.handle_right_type = 'AUTO_CLAMPED'
            fc.update()


def camera_shake(n, final):
    """(snimek, posun kamery, posun cile, posun obrazu) pro uder dlouhy n snimku."""
    c0, t0 = Vector(CAM[0]), Vector(CAM[1])
    view = (t0 - c0).normalized()
    side = view.cross(Vector((0, 0, 1))).normalized()
    push = 0.9 if final else 0.6
    amp = 0.11 if final else 0.07
    out = []
    for k in range(n + 1):
        if k <= 3:                                  # beran se nadzvedne - kamera se nadechne
            a = -0.08 * _ease(k / 3)
            drop = 0.0
        elif k <= IMPACT:                           # pad - najezd zrychluje jako beran
            t = (k - 3) / (IMPACT - 3)
            a = -0.08 + (push + 0.08) * t * t
            drop = 0.6 * t * t
        else:                                       # po dopadu: drzi, pak se vrati
            t = _ease(min((k - IMPACT - 2) / max(n - IMPACT - 2, 1), 1.0)) if k > IMPACT + 2 else 0.0
            if final:
                t = 0.0                              # ve finale se nevraci (navaze najezd ke karte)
            a = push * (1 - t)
            drop = 0.6 * (1 - t)
        dc = view * a
        dt = Vector((0, 0, -drop))
        sh = (0.0, 0.0)
        if k >= IMPACT:
            e = math.exp(-(k - IMPACT) / 2.6)
            # pevne "nahodne" smery otresu, at je kazdy render stejny
            jx = math.sin(k * 12.9898) * 0.5 + math.sin(k * 4.1) * 0.5
            jz = math.cos(k * 78.233) * 0.5 + math.cos(k * 2.7) * 0.5
            dc = dc + (side * jx + Vector((0, 0, jz))) * amp * e
            sh = (0.018 * jx * e * (1.6 if final else 1.0), 0.03 * abs(jz) * e * (1.6 if final else 1.0))
        if k == n and not final:
            dc, dt, sh = Vector(), Vector(), (0.0, 0.0)
        out.append((k, dc, dt, sh))
    return out


def setup_fog():
    """Mlha za kovanim: podle hloubky (mist pass) ztmavne vse za kovadlinou.
    Do IN0 zadna, do LOOP0 zhoustne; ve finale se s kamerou priblizi."""
    sc = bpy.context.scene
    sc.view_layers[0].use_pass_mist = True
    w = sc.world
    ms = w.mist_settings
    ms.falloff = 'LINEAR'
    nt = sc.compositing_node_group
    rl = nt.nodes['Render Layers']
    gl = nt.nodes['Glare']
    out = nt.nodes['Group Output']
    mix = nt.nodes.get('FogMix') or nt.nodes.new('ShaderNodeMix')
    mix.name = 'FogMix'
    mix.data_type = 'RGBA'
    mix.blend_type = 'MIX'
    amt = nt.nodes.get('FogAmount') or nt.nodes.new('ShaderNodeValue')
    amt.name = 'FogAmount'
    mul = nt.nodes.get('FogMul') or nt.nodes.new('ShaderNodeMath')
    mul.name = 'FogMul'
    mul.operation = 'MULTIPLY'
    mul.use_clamp = True
    rgba = [i for i in mix.inputs if i.type == 'RGBA']
    rgba_out = [o for o in mix.outputs if o.type == 'RGBA'][0]
    for l in list(nt.links):
        if l.to_node == out:
            nt.links.remove(l)
    nt.links.new(rl.outputs['Mist'], mul.inputs[0])
    nt.links.new(amt.outputs[0], mul.inputs[1])
    nt.links.new(mul.outputs[0], mix.inputs['Factor'])
    nt.links.new(gl.outputs['Image'], rgba[0])
    rgba[1].default_value = (0.012, 0.008, 0.006, 1.0)       # tmavy teply kour
    nt.links.new(rgba_out, out.inputs['Image'])
    # klice
    if w.animation_data:
        w.animation_data_clear()
    if nt.animation_data:
        nt.animation_data_clear()
    for f, st, dp, a in ((1, 6.9, 3.2, 0.0), (IN0, 6.9, 3.2, 0.0), (LOOP0, 6.9, 3.2, 0.93),
                         (FINALE0 + 40, 6.9, 3.2, 0.93), (FINALE0 + FINALE, 3.4, 2.6, 0.93)):
        ms.start, ms.depth = st, dp
        w.keyframe_insert('mist_settings.start', frame=f)
        w.keyframe_insert('mist_settings.depth', frame=f)
        amt.outputs[0].default_value = a
        amt.outputs[0].keyframe_insert('default_value', frame=f)


def _flash_obj():
    o = bpy.data.objects.get('ForgeFlash')
    if o is None:
        ld = bpy.data.lights.new('ForgeFlash', 'POINT')
        ld.color = (1.0, 0.72, 0.35)
        ld.shadow_soft_size = 0.3
        o = bpy.data.objects.new('ForgeFlash', ld)
        bpy.data.collections[COL].objects.link(o)
    o.location = MOLD + Vector((0, -0.25, 0.45))
    return o


def _shock_obj():
    o = bpy.data.objects.get('ForgeShock')
    if o is None:
        bm = bmesh.new()
        bmesh.ops.create_circle(bm, cap_ends=False, radius=1.0, segments=96)
        ring = bm.verts[:]
        inner = [bm.verts.new(v.co * 0.9) for v in ring]
        for i in range(len(ring)):
            j = (i + 1) % len(ring)
            bm.faces.new((ring[i], ring[j], inner[j], inner[i]))
        me = bpy.data.meshes.new('ForgeShock')
        bm.to_mesh(me)
        bm.free()
        o = bpy.data.objects.new('ForgeShock', me)
        bpy.data.collections[COL].objects.link(o)
        m = bpy.data.materials.get('ForgeShock') or bpy.data.materials.new('ForgeShock')
        m.use_nodes = True
        nt = m.node_tree
        nt.nodes.clear()
        out = nt.nodes.new('ShaderNodeOutputMaterial')
        em = nt.nodes.new('ShaderNodeEmission')
        em.inputs['Color'].default_value = (1.0, 0.75, 0.4, 1)
        tr = nt.nodes.new('ShaderNodeBsdfTransparent')
        mix = nt.nodes.new('ShaderNodeMixShader')
        nt.links.new(tr.outputs[0], mix.inputs[1])
        nt.links.new(em.outputs[0], mix.inputs[2])
        nt.links.new(mix.outputs[0], out.inputs[0])
        mix.name = 'fade'
        me.materials.append(m)
    o.location = MOLD + Vector((0, 0, 0.012))
    return o


def animate_impacts():
    fl = _flash_obj()
    sh = _shock_obj()
    fl.data.animation_data_clear()
    sh.animation_data_clear()
    mix = sh.data.materials[0].node_tree.nodes['fade']
    mix.inputs[0].default_value = 0.0
    if mix.id_data.animation_data:
        mix.id_data.animation_data_clear()
    fl.data.energy = 0
    fl.data.keyframe_insert('energy', frame=1)
    sh.scale = (0.01, 0.01, 1)
    sh.keyframe_insert('scale', frame=1)
    mix.inputs[0].keyframe_insert('default_value', frame=1)
    for f0, big in ((STRIKE0, 1.0), (FINALE0, 2.2)):
        fi = f0 + IMPACT
        for f, e in ((fi - 1, 0), (fi, 3500 * big), (fi + 2, 1400 * big), (fi + 8, 0)):
            fl.data.energy = e
            fl.data.keyframe_insert('energy', frame=f)
        for f, s, a in ((fi - 1, 0.01, 0.0), (fi, 0.3, 1.0), (fi + 9, 2.6 * big, 0.0)):
            sh.scale = (s, s, 1)
            sh.keyframe_insert('scale', frame=f)
            mix.inputs[0].default_value = a
            mix.inputs[0].keyframe_insert('default_value', frame=f)


def build_card():
    """Hotova karta (zlato ztuhle ve tvaru dutiny formy) - ve finale vystoupa z formy
    zhava a cestou chladne. Na lici je relief sestiuhelniku z formy."""
    o = bpy.data.objects.get('ForgedCard')
    W, D, T, R = 0.88, 0.60, 0.045, 0.055
    if o is None:
        bm = bmesh.new()
        pts = []
        for c, (sx, sy) in enumerate(((1, 1), (-1, 1), (-1, -1), (1, -1))):
            cx, cy = sx * (W / 2 - R), sy * (D / 2 - R)
            for k in range(9):
                a = math.pi / 2 * c + math.pi / 2 * k / 8
                pts.append((cx + R * math.cos(a), cy + R * math.sin(a)))
        top = [bm.verts.new((x, y, T / 2)) for x, y in pts]
        bot = [bm.verts.new((x, y, -T / 2)) for x, y in pts]
        bm.faces.new(top)
        bm.faces.new(bot[::-1])
        for i in range(len(pts)):
            j = (i + 1) % len(pts)
            bm.faces.new((bot[i], bot[j], top[j], top[i]))
        bmesh.ops.bevel(bm, geom=[e for e in bm.edges if len(e.link_faces) == 2 and
                                  abs(e.verts[0].co.z - e.verts[1].co.z) < 1e-6],
                        offset=0.008, segments=3, affect='EDGES')
        me = bpy.data.meshes.new('ForgedCard')
        bm.to_mesh(me)
        bm.free()
        o = bpy.data.objects.new('ForgedCard', me)
        bpy.data.collections[COL].objects.link(o)
        me.materials.append(bpy.data.materials.get('ForgedGold') or bpy.data.materials.new('ForgedGold'))
    m = o.data.materials[0]
    m.use_nodes = True
    b = next(n for n in m.node_tree.nodes if n.type == 'BSDF_PRINCIPLED')
    b.inputs['Base Color'].default_value = (0.82, 0.43, 0.09, 1)
    b.inputs['Metallic'].default_value = 1.0
    b.inputs['Roughness'].default_value = 0.32
    b.inputs['Emission Color'].default_value = (1.0, 0.4, 0.1, 1)
    # relief: sestiuhelnik (obrys) a zlaty lem kolem okraje licni strany
    em = bpy.data.objects.get('ForgedEmblem')
    if em is None:
        bm = bmesh.new()
        for r_out, r_in in ((0.19, 0.165), (0.075, 0.0)):
            n = 6
            if r_in:
                outer = [bm.verts.new((r_out * math.cos(math.pi / 3 * i), r_out * math.sin(math.pi / 3 * i), T / 2 + 0.004)) for i in range(n)]
                inner = [bm.verts.new((r_in * math.cos(math.pi / 3 * i), r_in * math.sin(math.pi / 3 * i), T / 2 + 0.004)) for i in range(n)]
                for i in range(n):
                    j = (i + 1) % n
                    bm.faces.new((outer[i], outer[j], inner[j], inner[i]))
            else:
                bm.faces.new([bm.verts.new((r_out * math.cos(math.pi / 3 * i), r_out * math.sin(math.pi / 3 * i), T / 2 + 0.004)) for i in range(n)])
        me = bpy.data.meshes.new('ForgedEmblem')
        bm.to_mesh(me)
        bm.free()
        em = bpy.data.objects.new('ForgedEmblem', me)
        bpy.data.collections[COL].objects.link(em)
        sol = em.modifiers.new('tl', 'SOLIDIFY')
        sol.thickness = 0.008
        me.materials.append(o.data.materials[0])
    em.parent = o
    em.matrix_parent_inverse = Matrix.Identity(4)
    o.animation_data_clear()
    o.rotation_mode = 'XYZ'
    base = MOLD + Vector((0, 0, -0.02))
    # do finale skryta (ve forme je kov z metal.py), pak vystoupa a natoci se ke kamere
    show = FINALE0 + IMPACT + 6
    for ob in (o, em):
        ob.animation_data_clear()
        ob.hide_render = ob.hide_viewport = True
        ob.keyframe_insert('hide_render', frame=1)
        ob.keyframe_insert('hide_viewport', frame=1)
        ob.hide_render = ob.hide_viewport = False
        ob.keyframe_insert('hide_render', frame=show)
        ob.keyframe_insert('hide_viewport', frame=show)
    end = Vector(CARD_END)
    look = (Vector(FINAL_CAM[0]) - end).normalized()
    # lic (+z) ke kamere, dlouha strana (x) svisle - karta konci na vysku jako karty v appce
    rot_end = look.to_track_quat('Z', 'X').to_euler()
    rise = FINALE0 + IMPACT + 18           # beran je uz napul nahore
    o.location = base
    o.rotation_euler = (0, 0, 0)
    o.keyframe_insert('location', frame=show)
    o.keyframe_insert('rotation_euler', frame=show)
    for k, t in ((0, 0.0), (12, 0.04), (45, 0.62), (72, 1.0)):
        e = _ease(t)
        o.location = base.lerp(end, e) + Vector((0, 0, 0.22 * math.sin(math.pi * e)))
        o.rotation_euler = (rot_end.x * e, rot_end.y * e, rot_end.z * e)
        o.keyframe_insert('location', frame=rise + k)
        o.keyframe_insert('rotation_euler', frame=rise + k)
    # zhava -> vychladla
    em_in = b.inputs['Emission Strength']
    if m.node_tree.animation_data:
        m.node_tree.animation_data_clear()
    for f, v in ((show, 6.0), (rise + 20, 3.0), (rise + 72, 0.25)):
        em_in.default_value = v
        em_in.keyframe_insert('default_value', frame=f)
    return o


def build_sparks():
    """Jiskry pri dopadu: emitor na karte, jeden system na uder a jeden na finale.
    Uder: jiskry zhasnou do konce zaberu (smycka musi navazat)."""
    spark = bpy.data.objects.get('ForgeSpark')
    if spark is None:
        bm = bmesh.new()
        bmesh.ops.create_icosphere(bm, subdivisions=1, radius=1.0)
        me = bpy.data.meshes.new('ForgeSpark')
        bm.to_mesh(me)
        bm.free()
        spark = bpy.data.objects.new('ForgeSpark', me)
        bpy.data.collections[COL].objects.link(spark)
        mt = bpy.data.materials.get('ForgeSparkHot') or bpy.data.materials.new('ForgeSparkHot')
        mt.use_nodes = True
        bs = next(n for n in mt.node_tree.nodes if n.type == 'BSDF_PRINCIPLED')
        bs.inputs['Emission Color'].default_value = (1.0, 0.55, 0.18, 1)
        bs.inputs['Emission Strength'].default_value = 40.0
        me.materials.append(mt)
    spark.location = (0, 0, -60)
    spark.hide_render = False
    em = bpy.data.objects.get('ForgeSparkEmitter')
    if em is None:
        bm = bmesh.new()
        bmesh.ops.create_circle(bm, cap_ends=True, radius=0.45, segments=24)
        me = bpy.data.meshes.new('ForgeSparkEmitter')
        bm.to_mesh(me)
        bm.free()
        em = bpy.data.objects.new('ForgeSparkEmitter', me)
        bpy.data.collections[COL].objects.link(em)
    em.location = MOLD + Vector((0, 0, 0.05))
    em.scale = (1.3, 0.75, 1)
    em.show_instancer_for_render = False
    em.show_instancer_for_viewport = False
    while em.particle_systems:
        em.modifiers.remove(em.modifiers[-1])
    for name, f0, n, vel, life in (('strike', STRIKE0 + IMPACT, 70, 2.6, 10),
                                   ('finale', FINALE0 + IMPACT, 180, 3.6, 22)):
        mod = em.modifiers.new('sparks_' + name, 'PARTICLE_SYSTEM')
        ps = mod.particle_system
        st = bpy.data.particles.get('ForgeSparks_' + name) or bpy.data.particles.new('ForgeSparks_' + name)
        ps.settings = st
        st.count = n
        st.frame_start = f0
        st.frame_end = f0 + 1.5
        st.lifetime = life
        st.lifetime_random = 0.45
        st.emit_from = 'FACE'
        st.normal_factor = vel
        st.factor_random = vel * 0.55
        st.tangent_factor = 0.0
        st.render_type = 'OBJECT'
        st.instance_object = spark
        st.particle_size = 0.011
        st.size_random = 0.6
        st.use_rotations = False
        st.effector_weights.gravity = 1.0
        ps.seed = 7
    return em


def build_cracks():
    """Finale: po poslednim uderu se po ramu formy od stredu rozbehnou zhnouci praskliny."""
    mold = bpy.data.objects.get('MoldNew')
    if mold is None:
        return
    base = bpy.data.materials['MoldIron']
    m = bpy.data.materials.get('MoldIronCrack')
    if m is None:
        m = bpy.data.materials.new('MoldIronCrack')
        m.use_nodes = True
        nt = m.node_tree
        nt.nodes.clear()
        N = nt.nodes.new
        out = N('ShaderNodeOutputMaterial')
        bsdf = N('ShaderNodeBsdfPrincipled')
        bb = next(n for n in base.node_tree.nodes if n.type == 'BSDF_PRINCIPLED')
        for k in ('Base Color', 'Metallic', 'Roughness'):
            bsdf.inputs[k].default_value = bb.inputs[k].default_value
        tc = N('ShaderNodeTexCoord')
        vor = N('ShaderNodeTexVoronoi')
        vor.feature = 'DISTANCE_TO_EDGE'
        vor.inputs['Scale'].default_value = 7.0
        line = N('ShaderNodeMapRange')
        line.inputs['From Min'].default_value = 0.0
        line.inputs['From Max'].default_value = 0.03
        line.inputs['To Min'].default_value = 1.0
        line.inputs['To Max'].default_value = 0.0
        sep = N('ShaderNodeSeparateXYZ')
        dx = N('ShaderNodeMath')
        dx.operation = 'SUBTRACT'
        dx.inputs[1].default_value = MOLD.x
        ln = N('ShaderNodeVectorMath')
        ln.operation = 'LENGTH'
        cmb = N('ShaderNodeCombineXYZ')
        rad = N('ShaderNodeValue')
        rad.name = 'CrackRadius'
        grow = N('ShaderNodeMath')
        grow.operation = 'SUBTRACT'
        front = N('ShaderNodeMapRange')
        front.inputs['From Min'].default_value = -0.05
        front.inputs['From Max'].default_value = 0.05
        mul = N('ShaderNodeMath')
        mul.operation = 'MULTIPLY'
        strength = N('ShaderNodeMath')
        strength.operation = 'MULTIPLY'
        strength.inputs[1].default_value = 30.0
        bbody = N('ShaderNodeBlackbody')
        bbody.inputs['Temperature'].default_value = 1400
        L = nt.links.new
        L(tc.outputs['Object'], vor.inputs['Vector'])
        L(vor.outputs['Distance'], line.inputs['Value'])
        L(tc.outputs['Object'], sep.inputs['Vector'])
        L(sep.outputs['X'], dx.inputs[0])
        L(dx.outputs[0], cmb.inputs['X'])
        L(sep.outputs['Y'], cmb.inputs['Y'])
        L(cmb.outputs[0], ln.inputs[0])
        L(rad.outputs[0], grow.inputs[0])
        L(ln.outputs['Value'], grow.inputs[1])
        L(grow.outputs[0], front.inputs['Value'])
        L(line.outputs['Result'], mul.inputs[0])
        L(front.outputs['Result'], mul.inputs[1])
        L(mul.outputs[0], strength.inputs[0])
        L(strength.outputs[0], bsdf.inputs['Emission Strength'])
        L(bbody.outputs[0], bsdf.inputs['Emission Color'])
        L(bsdf.outputs[0], out.inputs[0])
    mats = mold.data.materials
    if mats[0] != m:
        mats[0] = m
    rad = m.node_tree.nodes['CrackRadius']
    if m.node_tree.animation_data:
        m.node_tree.animation_data_clear()
    f0 = FINALE0 + IMPACT
    for f, r in ((1, -0.2), (f0, -0.2), (f0 + 3, 0.15), (f0 + 16, 0.9)):
        rad.outputs[0].default_value = r
        rad.outputs[0].keyframe_insert('default_value', frame=f)


def install():
    setup_fog()
    animate_hammer()
    animate_camera()
    animate_impacts()
    build_card()
    build_sparks()
    build_cracks()
    sc = bpy.context.scene
    sc.frame_end = FINALE0 + FINALE
    # kov ve forme zmizi, kdyz se objevi karta (metal.py ho jinak drzi)
    mm = bpy.data.objects.get('MetalMold')
    if mm is not None:
        mm['hide_from'] = FINALE0 + IMPACT + 6


install()
