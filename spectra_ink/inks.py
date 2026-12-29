"""Spectra 6 inks and dithering for the EM32DX. NATIVE = codes the panel shows untouched. INK = linear RGB of each ink relative to the
panel's white: geometric mean of our panel (phone photo, 2700 K 92 CRI) and a published spectrophotometer reading of another Spectra 6 panel."""
import ctypes, itertools, pathlib, subprocess, tempfile
import numpy as np
NAMES = 'KWRYGB'
NATIVE = np.array([[0,0,0],[255,255,255],[255,0,0],[255,255,0],[0,255,0],[0,0,255]], np.uint8)
PHOTO = np.array([[.036,.024,.053],[1,1,1],[.476,.004,.009],[1.102,.762,.001],[.117,.221,.246],[.018,.147,.706]])
def lin(a): a = np.asarray(a) / 255.; return np.where(a <= .04045, a / 12.92, ((a + .055) / 1.055) ** 2.4)
_s = lin([[32,21,42],[147,160,165],[118,21,16],[164,159,20],[35,84,84],[19,59,113]])
INK = np.sqrt(PHOTO * (_s / _s[1])) * .8                     # .8 keeps yellow's red channel under 1
MEASURED = np.round(255 * np.where(INK <= .0031308, 12.92 * INK, 1.055 * INK ** (1 / 2.4) - .055)).astype(np.uint8)
_M1 = np.array([[.4122214708,.5363325363,.0514459929],[.2119034982,.6806995451,.1073969566],[.0883024619,.2817188376,.6299787005]])
_M2 = np.array([[.2104542553,.793617785,-.0040720468],[1.9779984951,-2.428592205,.4505937099],[.0259040371,.7827717662,-.808675766]])
def oklab(c): return np.cbrt(np.maximum(c, 0) @ _M1.T) @ _M2.T
_lut = {}
def lut(chroma=1.0, n=25, steps=14):
    """n^3 table, sRGB -> linear target inside the ink gamut. Lightness is kept, with a soft floor at black ink, and greys aim for true neutral.
    An unreachable color becomes a soft minimum over ink mixes that protects hue first, then chroma, then lightness; averaging mixes stays reachable."""
    if (chroma, n) in _lut: return _lut[chroma, n]
    mixes = np.array([np.diff((-1, *c, steps + 5)) - 1 for c in itertools.combinations(range(steps + 5), 5)]) / steps
    P = mixes @ INK; Q = oklab(P); Lk, Lw = oklab(INK[0])[0], oklab(INK[1])[0]
    g = np.linspace(0, 255, n); src = np.stack(np.meshgrid(g, g, g, indexing='ij'), -1).reshape(-1, 3)
    t = oklab(lin(src)); t[:, 0] = np.minimum(((t[:, 0] * Lw) ** 4 + Lk ** 4) ** .25, Lw); t[:, 1:] *= chroma
    out = np.empty_like(t)
    for i in range(0, len(t), 512):
        q = t[i:i + 512, None]; C = np.hypot(q[..., 1], q[..., 2]); D = np.hypot(Q[:, 1], Q[:, 2])
        dL = Q[:, 0] - q[..., 0]; dC = D - C; dH2 = np.maximum((Q[:, 1] - q[..., 1]) ** 2 + (Q[:, 2] - q[..., 2]) ** 2 - dC ** 2, 0)
        e = .3 * dL ** 2 + dC ** 2 + 2.5 * dH2; w = np.exp(-(e - e.min(1, keepdims=True)) / 2e-4); out[i:i + 512] = (w @ P) / w.sum(1, keepdims=True)
    T = out.reshape(n, n, n, 3)
    for k in (0, 1, 2, 3, 5): T[tuple(NATIVE[k].astype(int) // 255 * (n - 1))] = INK[k]   # not green: the ink is teal, yellow+green is truer
    _lut[chroma, n] = T; return _lut[chroma, n]
def gamut(rgb, chroma=1.0, n=25):
    T = lut(chroma, n); f = np.asarray(rgb, np.float32) / 255 * (n - 1); i = np.minimum(f.astype(int), n - 2); f = f - i; out = 0
    for c in itertools.product((0, 1), repeat=3):
        out = out + np.prod(np.where(c, f, 1 - f), -1)[..., None] * T[tuple(i[..., k] + c[k] for k in range(3))]
    return out
_lib = None
def dither(rgb, chroma=1.0):
    """sRGB h*w*3 uint8 -> native ink RGB. Pixels already in a pure ink code keep that ink, so text and lines stay solid."""
    global _lib
    if _lib is None:
        so = pathlib.Path(tempfile.mkdtemp()) / 'fs.so'
        d = pathlib.Path(__file__).resolve().parent; subprocess.run(['cc', '-O3', '-march=native', '-ffast-math', '-shared', '-fPIC', str(d / 'fs.c'), str(d / 'dbs.c'), '-o', str(so), '-lm'], check=True)
        _lib = ctypes.CDLL(str(so))
    t = np.ascontiguousarray(gamut(rgb, chroma), np.float32); h, w = t.shape[:2]; out = np.empty((h, w), np.uint8); ink = INK.astype(np.float32)
    P = lambda a: a.ctypes.data_as(ctypes.c_void_p)
    _lib.fs(P(t), w, h, P(ink), 6, P(out))
    for k in range(6): out[(rgb == NATIVE[k]).all(-1)] = k
    return NATIVE[out]
BAYER = np.array([[0,8,2,10],[12,4,14,6],[3,11,1,9],[15,7,13,5]])
def mix(a, b, sixteenths, h, w):
    """Ordered two-ink tint: `sixteenths`/16 of ink b on ink a."""
    m = np.tile(BAYER, (h // 4 + 1, w // 4 + 1))[:h, :w] < sixteenths
    return NATIVE[np.where(m, NAMES.index(b), NAMES.index(a))]
def snap_edges(rgb):
    """Smoothed text edges -> solid ink: a pixel touching two or more pure inks becomes the nearer of them. Photos rarely contain pure codes."""
    a = np.asarray(rgb, np.uint8); pure = np.stack([(a == c).all(-1) for c in NATIVE]); near = np.zeros_like(pure); p = np.pad(pure, ((0, 0), (1, 1), (1, 1)))
    for dy in range(3):
        for dx in range(3): near |= p[:, dy:dy + a.shape[0], dx:dx + a.shape[1]]
    m = (near.sum(0) >= 2) & ~pure.any(0); d = ((a[m][None].astype(int) - NATIVE[:, None].astype(int)) ** 2).sum(-1); d[~near[:, m]] = 1 << 30
    out = a.copy(); out[m] = NATIVE[d.argmin(0)]; return out
def _grow(m, r):
    """Boolean dilation by r pixels, square."""
    for ax in (0, 1):
        c = np.cumsum(np.pad(m, [(r + 1, r) if a == ax else (0, 0) for a in (0, 1)]).astype(np.int32), ax); n = m.shape[ax]
        m = np.take(c, range(2 * r + 1, n + 2 * r + 1), ax) > np.take(c, range(n), ax)
    return m
def settle(rgb, most=48):
    """A drawn page's near-black and near-white areas, and its thin single-color lettering on a plain ground, become solid ink: dithering would break them up."""
    a = np.asarray(rgb, np.uint8); code = (a.astype(np.int32) << [16, 8, 0]).sum(-1); vals, n = np.unique(code, return_counts=True); pure = {int((c.astype(int) << [16, 8, 0]).sum()) for c in NATIVE}; out = a.copy()
    for v in vals[np.argsort(-n)][:most]:
        v = int(v); m = code == v
        if v in pure or m.sum() < 150: continue
        c = np.array([v >> 16, v >> 8 & 255, v & 255]); lo, hi = int(c.min()), int(c.max())
        if hi <= 56: out[m] = 0; continue
        if lo >= 246: out[m] = 255; continue
        y, x = np.where(m); box = slice(max(y.min() - 1, 0), y.max() + 2), slice(max(x.min() - 1, 0), x.max() + 2); b = m[box]
        if (~_grow(~b, 2) & b).sum() > .03 * b.sum(): continue                    # wider than a stroke: a filled area
        ring = code[box][_grow(b, 1) & ~b]
        if not len(ring) or np.unique(ring, return_counts=True)[1].max() < .6 * len(ring): continue     # a photo, not type
        if hi - lo < 40: k = 0 if hi < 175 else 1
        else: k = int(((oklab(INK) - oklab(lin(c)[None])) ** 2).sum(-1).argmin())
        ground = int(np.bincount(np.searchsorted(vals, ring)).argmax()); g = int(vals[ground])
        if k != 1 or min(g >> 16, g >> 8 & 255, g & 255) < 200: out[m] = NATIVE[k]      # never white on white
    for v in vals[np.argsort(-n)][:most]:                                         # a clear margin round letters on a pale or dark tint
        v = int(v); c = (v >> 16, v >> 8 & 255, v & 255); ink = 0 if min(c) >= 190 else 1 if max(c) <= 100 else None
        if v in pure or ink is None or min(c) >= 246 or max(c) <= 56: continue
        out[(code == v) & _grow((out == NATIVE[ink]).all(-1), 2)] = NATIVE[1 - ink]
    return out
def keep(native, rgb):
    """Solid ink in the source stays solid whatever the art renderer made of it."""
    out = native.copy(); m = (np.asarray(rgb)[:, :, None] == NATIVE).all(-1).any(-1); out[m] = rgb[m]; return out
_XYZ = np.array([[.4124,.3576,.1805],[.2126,.7152,.0722],[.0193,.1192,.9505]])
def yycc(c):
    """linear RGB -> YyCxCz relative to panel white: linear, so averaging it is averaging light."""
    t = (np.asarray(c) @ _XYZ.T) / (INK[1] @ _XYZ.T); return np.stack([116 * t[..., 1], 500 * (t[..., 0] - t[..., 1]), 200 * (t[..., 1] - t[..., 2])], -1)
def eye(mm): px = np.degrees(.272 / mm); return .193 / (2 * np.pi) / px, .419 / (2 * np.pi) / px      # blur sigmas in pixels: brightness, color
def refine(native, target, lock=None, mm=700, wy=4.0, passes=12, lam=0.0):
    """Direct Binary Search on a native-ink image toward a linear-RGB target. lock = pixels to leave alone."""
    q = np.ascontiguousarray((native[:, :, None] == NATIVE).all(-1).argmax(-1).astype(np.uint8)); h, w = q.shape
    t = np.ascontiguousarray(yycc(target), np.float32); ink = np.ascontiguousarray(yycc(INK), np.float32); k = np.zeros((h, w), np.uint8) if lock is None else np.ascontiguousarray(lock, np.uint8)
    if _lib is None: dither(np.zeros((2, 2, 3), np.uint8))
    P = lambda a: a.ctypes.data_as(ctypes.c_void_p); F = ctypes.c_float; sy, sc = eye(mm)
    _lib.dbs(P(t), w, h, P(ink), 6, P(k), F(sy), F(sc), F(wy), F(lam), passes, P(q)); return NATIVE[q]
