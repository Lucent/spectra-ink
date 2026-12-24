"""Test chart: chart.py LABEL OUT.png (1440x2560)."""
import sys, itertools, colorsys, numpy as np
from PIL import Image, ImageDraw, ImageFont
sys.path.insert(0, str(__import__('pathlib').Path(__file__).resolve().parent.parent)); from spectra_ink.inks import *
W, H = 1440, 2560; F = '/usr/share/fonts/truetype/dejavu/DejaVuSans%s.ttf'
im = Image.new('RGB', (W, H), 'white'); d = ImageDraw.Draw(im); d.fontmode = '1'
f = lambda s, b='-Bold': ImageFont.truetype(F % b, s)
def T(x, y, s, size=22, fill=(0,0,0), b='-Bold', a=None): d.text((x, y), s, font=f(size, b), fill=fill, anchor=a)
def put(x, y, a): im.paste(Image.fromarray(a.astype(np.uint8)), (x, y))
T(40, 24, 'TOP   ' + sys.argv[1], 40)
T(40, 84, '1  Solid inks')
for i, n in enumerate(NAMES):
    x = 40 + i * 228; d.rectangle((x, 118, x + 217, 268), fill=tuple(map(int, NATIVE[i])), outline=(0,0,0)); T(x + 108, 290, n, 24, a='mm')
T(40, 316, '2  Two-ink mixes: 25 / 50 / 75 % of the second ink')
for i, (a, b) in enumerate(itertools.combinations(NAMES, 2)):
    x = 40 + i * 91
    for r, s in enumerate((4, 8, 12)): put(x, 350 + r * 84, mix(a, b, s, 80, 86))
    T(x + 43, 616, a + b, 20, a='mm')
T(40, 644, '3  Tinted cards for dashboards: 2, 4 and 6 sixteenths of ink on white')
for r, s in enumerate((2, 4, 6)):
    for c, n in enumerate('KRYGB'):
        x, y = 40 + c * 274, 678 + r * 104; put(x, y, mix('W', n, s, 96, 264)); d.rectangle((x, y, x + 263, y + 95), outline=(0,0,0))
        T(x + 14, y + 10, f'{n} {s}/16  72F', 30); T(x + 14, y + 54, 'Meeting 3:30 PM', 20, b='')
T(40, 1000, '4  Text: pure ink, no smoothing'); T(740, 1000, 'Smoothed edges (panel dithers them)')
y = 1036
for s in (14, 16, 18, 22, 28, 36):
    t = f'{s}px News summary 0123'; d.fontmode = '1'; T(40, y, t, s, b=''); T(400 if s < 28 else 480, y, t[:18], s) if s < 28 else None
    d.fontmode = 'L'; T(740, y, t, s, b=''); d.fontmode = '1'; y += int(s * 1.5) + 4
y += 6
for i, (bg, fg) in enumerate((('K','W'),('R','W'),('G','W'),('B','W'),('Y','K'),('W','R'),('W','G'),('W','B'))):
    x = 40 + i * 170; d.rectangle((x, y, x + 162, y + 62), fill=tuple(map(int, NATIVE[NAMES.index(bg)])), outline=(0,0,0)); T(x + 81, y + 31, f'{fg} on {bg}', 24, tuple(map(int, NATIVE[NAMES.index(fg)])), a='mm')
y += 82; T(40, y, '5  OUR dithering'); T(740, y, "PANEL's own dithering"); y += 34
u = np.linspace(0, 1, 660); hue = lambda s, v: np.array([colorsys.hsv_to_rgb(h, s, v) for h in u]) * 255
rows = [('grey', np.repeat(u[:, None], 3, 1) * 255), ('dark', np.repeat(u[:, None], 3, 1) * 80), ('pastel', hue(.25, .95)), ('mid', hue(.5, .75)), ('vivid', hue(1, 1)), ('deep', hue(.9, .4)), ('skin/earth', np.array([90, 50, 35]) + u[:, None] * np.array([150, 150, 140]))]
bh = (H - 30 - y) // len(rows)
for i, (n, c) in enumerate(rows):
    a = np.tile(c.round().astype(np.uint8)[None], (bh - 10, 1, 1)); put(40, y + i * bh, dither(a)); put(740, y + i * bh, a)
im.save(sys.argv[2]); a = np.asarray(im); print(im.size, 'non-ink px in left half below 4:', int((~(a[y:, :720, None] == NATIVE).all(-1).any(-1)).sum()))
