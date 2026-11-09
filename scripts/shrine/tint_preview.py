"""Puts the two layers together the way the browser does: base + magic * colour,
plus a soft bloom of the magic - to judge a frame in a given rarity colour.

    blender -b --factory-startup -P scripts/shrine/tint_preview.py -- <dir with base.png, magic.png> <out.png> <r,g,b>
"""

import sys

import bpy
import numpy as np

args = sys.argv[sys.argv.index('--') + 1:]
src, out, rgb = args[0], args[1], [float(x) for x in args[2].split(',')]


def load(path):
    img = bpy.data.images.load(path)
    w, h = img.size
    px = np.array(img.pixels[:], dtype=np.float32).reshape(h, w, 4)[:, :, :3]
    return px, w, h


base, w, h = load(f'{src}/base.png')
magic, _, _ = load(f'{src}/magic.png')
tint = magic * np.array(rgb, dtype=np.float32)


def blur(a, r):
    """A cheap box blur, three passes ~ gaussian."""
    for _ in range(3):
        for axis in (0, 1):
            c = np.cumsum(np.pad(a, [(r + 1, r) if i == axis else (0, 0) for i in range(3)], mode='edge'), axis=axis)
            a = (np.take(c, range(2 * r + 1, c.shape[axis]), axis=axis) - np.take(c, range(0, c.shape[axis] - 2 * r - 1), axis=axis)) / (2 * r + 1)
    return a


bloom = blur(tint, max(2, w // 90)) * 0.9 + blur(tint, max(4, w // 30)) * 0.6
result = 1 - (1 - base) * (1 - np.clip(tint + bloom, 0, 1))      # screen, like the canvas 'lighter' but softer
img = bpy.data.images.new('out', w, h)
img.pixels[:] = np.dstack([np.clip(result, 0, 1), np.ones((h, w), dtype=np.float32)]).ravel()
img.filepath_raw = out
img.file_format = 'PNG'
img.save()
print('WROTE', out)
