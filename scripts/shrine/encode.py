"""Packs the rendered shots for the browser.

    blender -b --factory-startup -P scripts/shrine/encode.py -- --src dist/shrine --out public/shrine

  intro / loop / finale  ->  {shot}.webm   base on top, magic below (one file keeps the layers in sync;
                                           a keyframe every 30 frames, so the loop's jump back is instant)
  chest                  ->  chest.webp    the 72 turns of the chest in a grid (RGBA)
                             chest-magic.webp   their veins, lossless (lossy WebP would bleed the
                                                tiers' channels into each other)
  everything             ->  shrine.json   timing, the chest's crop, the mouth track of the finale

  A container model (render.py --model orb|capsule) is packed into its own folder:

    blender -b --factory-startup -P scripts/shrine/encode.py -- --src dist/shrine-models/orb
            --out public/shrine/orb --meta model.json --only chest,finale --bake dist/shrine-empty

  finale  ->  the shrine's finale without the chest (--bake) with the model's opening (open/) laid
              over it, baked into one finale.webm - two videos side by side would drift apart
"""

import argparse
import glob
import json
import os
import shutil
import sys

import bpy
import numpy as np

argv = sys.argv[sys.argv.index('--') + 1:] if '--' in sys.argv else []
ap = argparse.ArgumentParser()
ap.add_argument('--src', required=True)
ap.add_argument('--out', required=True)
ap.add_argument('--quality', default='MEDIUM')
ap.add_argument('--only', default='')
ap.add_argument('--meta', default='shrine.json')     # forge: --meta forge.json --only seek,lock,idle
ap.add_argument('--bake', default='')                # model: svatyne bez truhly, pres jejiz finale se polozi otevreni
a = ap.parse_args(argv)
a.src, a.out = os.path.abspath(a.src), os.path.abspath(a.out)
os.makedirs(a.out, exist_ok=True)
W, H = 1280, 720
COLS = 9


def frames(folder, name):
    files = sorted(glob.glob(os.path.join(folder, f'{name}[0-9]*.png')))
    if not files:
        sys.exit(f'no {name} frames in {folder}')
    return files


def video(shot):
    folder = os.path.join(a.src, shot)
    bpy.ops.wm.read_factory_settings(use_empty=True)
    scene = bpy.context.scene
    layers = {n: [os.path.basename(p) for p in frames(folder, n)] for n in ('base', 'magic')}
    count = min(len(v) for v in layers.values())
    scene.render.resolution_x = W
    scene.render.resolution_y = H * 2
    scene.render.resolution_percentage = 100
    scene.render.fps = 30
    scene.frame_start = 1
    scene.frame_end = count
    # the frames already carry the look - the sequencer must not add a second view transform
    scene.view_settings.view_transform = 'Standard'
    scene.view_settings.look = 'None'
    sed = scene.sequence_editor_create()
    for channel, (name, offset) in enumerate((('base', H / 2), ('magic', -H / 2)), start=1):
        files = layers[name][:count]
        strip = sed.strips.new_image(name, os.path.join(folder, files[0]), channel, 1, fit_method='ORIGINAL')
        for f in files[1:]:
            strip.elements.append(f)
        strip.frame_final_duration = count
        strip.transform.offset_y = offset
    r = scene.render
    if hasattr(r.image_settings, 'media_type'):      # Blender 5 sorts formats by media type
        r.image_settings.media_type = 'VIDEO'
    r.image_settings.file_format = 'FFMPEG'
    r.ffmpeg.format = 'WEBM'
    r.ffmpeg.codec = 'WEBM'                 # VP9
    r.ffmpeg.constant_rate_factor = a.quality
    r.ffmpeg.ffmpeg_preset = 'GOOD'
    r.ffmpeg.gopsize = 30
    r.ffmpeg.use_max_b_frames = False
    r.ffmpeg.audio_codec = 'NONE'
    tmp = os.path.join(folder, 'encoded_')
    for old in glob.glob(tmp + '*'):
        os.remove(old)
    r.filepath = tmp
    bpy.ops.render.render(animation=True)
    made = sorted(glob.glob(tmp + '*.webm'))
    if not made:
        sys.exit('the encoder wrote nothing')
    out = os.path.join(a.out, f'{shot}.webm')
    shutil.move(made[-1], out)
    print('WROTE', out, os.path.getsize(out) // 1024, 'kB')


def load(path):
    img = bpy.data.images.load(path)
    img.colorspace_settings.name = 'Non-Color'      # raw values, no colour transform on the way through
    img.alpha_mode = 'CHANNEL_PACKED'               # and no premultiplying
    w, h = img.size
    px = np.empty(w * h * 4, dtype=np.float32)
    img.pixels.foreach_get(px)
    bpy.data.images.remove(img)
    return px.reshape(h, w, 4)                      # bottom row first, like Blender


def atlas(name, files, out, quality, opaque):
    first = load(files[0])
    h, w = first.shape[:2]
    rows = (len(files) + COLS - 1) // COLS
    grid = np.zeros((rows * h, COLS * w, 4), dtype=np.float32)
    if opaque:
        grid[..., 3] = 1.0
    for i, f in enumerate(files):
        px = first if i == 0 else load(f)
        r, c = divmod(i, COLS)
        y = (rows - 1 - r) * h                      # Blender counts rows from the bottom
        grid[y:y + h, c * w:(c + 1) * w] = px
        if opaque:
            grid[y:y + h, c * w:(c + 1) * w, 3] = 1.0
    img = bpy.data.images.new(name, COLS * w, rows * h, alpha=True)
    img.colorspace_settings.name = 'Non-Color'
    img.alpha_mode = 'CHANNEL_PACKED'
    img.pixels.foreach_set(grid.ravel())
    s = bpy.context.scene.render.image_settings
    if hasattr(s, 'media_type'):
        s.media_type = 'IMAGE'
    s.file_format = 'WEBP'
    s.color_mode = 'RGBA'
    s.quality = quality
    img.save_render(out)
    print('WROTE', out, os.path.getsize(out) // 1024, 'kB', f'{COLS}x{rows} of {w}x{h}')
    return {'cols': COLS, 'rows': rows, 'w': w, 'h': h, 'count': len(files)}


def sprites():
    folder = os.path.join(a.src, 'chest')
    bpy.ops.wm.read_factory_settings(use_empty=True)
    info = atlas('ChestBase', frames(folder, 'base'), os.path.join(a.out, 'chest.webp'), 88, False)
    atlas('ChestMagic', frames(folder, 'magic'), os.path.join(a.out, 'chest-magic.webp'), 100, True)
    return info


def save_png(px, path):
    h, w = px.shape[:2]
    img = bpy.data.images.new('Bake', w, h, alpha=False)
    img.colorspace_settings.name = 'Non-Color'      # surova cisla, zadna transformace pri zapisu
    img.pixels.foreach_set(px.ravel())
    img.filepath_raw = path
    img.file_format = 'PNG'
    img.save()
    bpy.data.images.remove(img)


def bake():
    """Otevreni modelu (RGBA, rovna alfa) pres finale svatyne bez truhly -> src/finale/."""
    bg_dir = os.path.join(os.path.abspath(a.bake), 'finale')
    fg_dir = os.path.join(a.src, 'open')
    out = os.path.join(a.src, 'finale')
    os.makedirs(out, exist_ok=True)
    bpy.ops.wm.read_factory_settings(use_empty=True)
    files = frames(fg_dir, 'base')
    for i, f in enumerate(files, start=1):
        fb = load(f)
        fm = load(os.path.join(fg_dir, f'magic{i:04d}.png'))
        bb = load(os.path.join(bg_dir, f'base{i:04d}.png'))
        bm = load(os.path.join(bg_dir, f'magic{i:04d}.png'))
        al = fb[..., 3:4]
        base = bb.copy()
        base[..., :3] = bb[..., :3] * (1 - al) + fb[..., :3] * al
        # magie je svetlo: model zakryje magii svatyne za sebou a prida svou
        mag = bm.copy()
        mag[..., :3] = np.clip(bm[..., :3] * (1 - al) + fm[..., :3], 0, 1)
        base[..., 3] = mag[..., 3] = 1
        save_png(base, os.path.join(out, f'base{i:04d}.png'))
        save_png(mag, os.path.join(out, f'magic{i:04d}.png'))
        if i % 40 == 0:
            print('BAKED', i, '/', len(files))
    # casy finale svatyne, stopa usti z modelu
    info = json.load(open(os.path.join(bg_dir, 'finale.json')))
    info['mouth'] = json.load(open(os.path.join(fg_dir, 'open.json')))['mouth']
    info['model'] = json.load(open(os.path.join(fg_dir, 'open.json'))).get('model')
    with open(os.path.join(out, 'finale.json'), 'w') as fh:
        json.dump(info, fh)


shots = a.only.split(',') if a.only else ['intro', 'loop', 'finale', 'chest']
meta_path = os.path.join(a.out, a.meta)
meta = json.load(open(meta_path)) if os.path.exists(meta_path) else {}
for shot in shots:
    if shot == 'finale' and a.bake:
        bake()
    info = json.load(open(os.path.join(a.src, shot, f'{shot}.json')))
    if shot == 'chest':
        info['atlas'] = sprites()
    else:
        video(shot)
    meta[shot] = info
with open(meta_path, 'w') as fh:
    json.dump(meta, fh, separators=(',', ':'))
print('WROTE', meta_path)
