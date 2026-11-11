"""A quick animatic of the foundry (reroll): EEVEE, low resolution, straight to a video.

    blender -b dist/foundry/foundry.blend -P scripts/foundry/metal.py -P scripts/foundry/animatic.py -- --out dist/foundry/animatic.mp4 [--scale 50]

metal.py musi jit pred animatic.py - kov stavi handler kazdy snimek.

Rychla kontrola strihu, tempa a pohybu kamery - ne kvalita. Scena je v foundry.blend
(stavi se v Blenderu pres MCP, modely a textury z Poly Havenu jsou zabalene v souboru).
"""

import argparse
import os
import sys

import bpy

argv = sys.argv[sys.argv.index('--') + 1:] if '--' in sys.argv else []
ap = argparse.ArgumentParser()
ap.add_argument('--out', required=True)
ap.add_argument('--scale', type=int, default=50)
ap.add_argument('--engine', default='cycles')     # eevee je rychlejsi, ale scena je nasvicena pro Cycles (v EEVEE skoro cerna)
ap.add_argument('--samples', type=int, default=8)
ap.add_argument('--comp', type=int, default=1)
ap.add_argument('--range', default='')       # napr. 205,470 = jen cast casove osy
a = ap.parse_args(argv)

sc = bpy.context.scene
if a.range:
    sc.frame_start, sc.frame_end = (int(x) for x in a.range.split(','))
if a.engine == 'cycles':
    sc.render.engine = 'CYCLES'
    sc.cycles.samples = a.samples
    sc.cycles.use_denoising = True
    sc.cycles.volume_step_rate = 4
    prefs = bpy.context.preferences.addons['cycles'].preferences
    prefs.compute_device_type = 'OPTIX'
    prefs.get_devices()
    for d in prefs.devices:
        d.use = d.type == 'OPTIX'
    sc.cycles.device = 'GPU'
else:
    for engine in ('BLENDER_EEVEE', 'BLENDER_EEVEE_NEXT'):
        try:
            sc.render.engine = engine
            break
        except TypeError:
            continue
sc.render.resolution_x, sc.render.resolution_y = 1280, 720
sc.render.resolution_percentage = a.scale
sc.render.use_compositing = bool(a.comp)
s = sc.render.image_settings
if hasattr(s, 'media_type'):
    s.media_type = 'VIDEO'
s.file_format = 'FFMPEG'
sc.render.ffmpeg.format = 'MPEG4'
sc.render.ffmpeg.codec = 'H264'
sc.render.ffmpeg.constant_rate_factor = 'MEDIUM'
sc.render.ffmpeg.audio_codec = 'NONE'
out = os.path.abspath(a.out)
sc.render.filepath = out
sc.render.use_lock_interface = True  # handler metal.py meni site behem renderu
bpy.ops.render.render(animation=True)
print('WROTE', out)
