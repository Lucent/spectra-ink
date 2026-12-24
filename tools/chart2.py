"""Second chart: dashboard mock-up in pure inks and tints, then our dithering against the panel's. chart2.py OUT.png"""
import sys, colorsys, numpy as np
from PIL import Image, ImageDraw, ImageFont
sys.path.insert(0, str(__import__('pathlib').Path(__file__).resolve().parent.parent)); from spectra_ink.inks import *
W, H = 1440, 2560; F = '/usr/share/fonts/truetype/dejavu/DejaVuSans%s.ttf'
im = Image.new('RGB', (W, H), 'white'); d = ImageDraw.Draw(im); d.fontmode = '1'
C = {n: tuple(map(int, c)) for n, c in zip(NAMES, NATIVE)}
def T(x, y, s, z=24, c='K', a=None): d.text((x, y), s, font=ImageFont.truetype(F % '-Bold', z), fill=C[c], anchor=a)
def put(x, y, a): im.paste(Image.fromarray(np.asarray(a, np.uint8)), (x, y))
def card(x, y, w, h, mixture, title, bar):
    put(x, y, mix(*mixture, h, w)); d.rectangle((x, y, x + w - 1, y + 51), fill=C[bar]); T(x + 18, y + 26, title, 26, 'K' if bar == 'Y' else 'W', 'lm')
T(40, 26, 'Thursday, December 24', 60); T(1400, 60, 'SAMPLE DATA', 26, 'R', 'rm')
card(40, 120, 670, 330, ('W', 'B', 4), 'WEATHER', 'B'); T(66, 190, '46F', 120); T(400, 210, 'High 52', 34); T(400, 260, 'Low 33', 34); T(400, 310, 'Rain 20%', 34, 'B'); T(66, 380, 'Clearing by evening', 30)
card(730, 120, 670, 330, ('W', 'Y', 6), 'TODAY', 'Y')
for i, t in enumerate(('9:00   School drop-off', '11:30  Dentist', '3:30   Team meeting', '6:00   Dinner')): T(756, 196 + i * 60, t, 32)
card(40, 470, 670, 330, ('W', 'R', 4), 'ALERTS', 'R'); T(66, 545, 'Garage door open', 38, 'R'); T(66, 605, 'Scanner battery 12%', 30); T(66, 655, 'Trash pickup tomorrow', 30)
card(730, 470, 670, 330, ('W', 'G', 6), 'ENERGY  (kW by hour)', 'G')
v = [2, 2, 3, 5, 7, 4, 3, 3, 4, 6, 9, 8, 5, 3]
for i, k in enumerate(v): x = 760 + i * 44; h = k * 21; put(x, 780 - h, mix(*(('R', 'Y', 0) if k > 7 else ('R', 'Y', 8) if k > 5 else ('G', 'B', 0)), h, 34)); d.rectangle((x, 780 - h, x + 33, 780), outline=C['K'])
T(40, 824, 'Mixed solids for charts'); names = [('R','Y',4),('R','Y',8),('R','Y',12),('R','B',4),('R','B',8),('R','B',12),('G','B',8),('Y','G',8),('K','Y',12),('R','G',8)]
for i, m in enumerate(names): x = 40 + i * 136; put(x, 860, mix(*m, 90, 128)); T(x + 64, 968, f'{m[0]}{m[1]} {m[2]}', 20, a='mm')
T(40, 1000, 'Neutral grey test, light to dark:  top black+white   middle OURS   bottom PANEL')
for i, g in enumerate((230, 205, 180, 155, 130, 105, 80, 55)):
    x = 40 + i * 170; a = np.full((80, 162, 3), g, np.uint8); s = round(16 * (1 - lin(g))); put(x, 1036, mix('W', 'K', s, 80, 162)); put(x, 1120, dither(a)); put(x, 1204, a)
y = 1304; T(40, y, 'OUR new dithering'); T(740, y, "PANEL's own dithering"); y += 36
u = np.linspace(0, 1, 660); hue = lambda s, v: np.array([colorsys.hsv_to_rgb(h, s, v) for h in u]) * 255; ramp = np.repeat(u[:, None], 3, 1)
rows = [ramp * 255, ramp * 80, hue(.25, .95), hue(.5, .75), hue(1, 1), hue(.9, .4), np.array([90, 50, 35]) + u[:, None] * np.array([150, 150, 140])]
bh = (H - 24 - y) // 7
for i, c in enumerate(rows): a = np.tile(c.round().astype(np.uint8)[None], (bh - 10, 1, 1)); put(40, y + i * bh, dither(a)); put(740, y + i * bh, a)
im.save(sys.argv[1]); print(im.size)
