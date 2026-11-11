"""Bakes the liquid simulation domains of foundry.blend headless (Mantaflow runs on the CPU).

    blender -b dist/foundry/fluid_test.blend -P scripts/foundry/bake.py -- --domain FluidDomainT

Kov je skutecna simulace (FLIP) po usecich, ne protahovana trubka (rozhodnuti uzivatele).
"""
import sys, time
import bpy

argv = sys.argv[sys.argv.index('--') + 1:] if '--' in sys.argv else []
name = argv[argv.index('--domain') + 1] if '--domain' in argv else None
dom = bpy.data.objects[name]
ds = dom.modifiers['Fluid'].domain_settings
# rychla kontrola: --res 110 --end 300 --cache //cache_Q
# POZOR: Git Bash prevede '//cache_Q' na '/cache_Q' (= C:\cache_Q) - poustet s MSYS_NO_PATHCONV=1.
# POZOR: zmena cache_directory smaze obsah puvodni slozky cache - plnou cache predem zkopiruj.
if '--res' in argv:
    ds.resolution_max = int(argv[argv.index('--res') + 1])
if '--end' in argv:
    ds.cache_frame_end = int(argv[argv.index('--end') + 1])
if '--cache' in argv:
    ds.cache_directory = bpy.path.abspath(argv[argv.index('--cache') + 1])
ctx = bpy.context.copy()
bpy.context.view_layer.objects.active = dom
for o in bpy.context.view_layer.objects:
    o.select_set(o == dom)
t0 = time.time()
with bpy.context.temp_override(active_object=dom, object=dom):
    bpy.ops.fluid.free_all()
    bpy.ops.fluid.bake_all()
if '--save' in argv:
    bpy.ops.wm.save_mainfile()
print('BAKED', name, round(time.time() - t0), 's')
