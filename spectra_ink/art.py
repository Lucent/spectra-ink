"""Best-quality art: a VGG network fits the picture to what the six inks can show, annealing places every dot, a swap pass polishes.
Runs on CUDA, Intel XPU or CPU. Output is a 2560x1440 (or --portrait 1440x2560) PNG in pure ink codes."""
import argparse, itertools, math, pathlib, sys, time
import numpy as np, torch, torch.nn.functional as F, torchvision
from PIL import Image, ImageOps
from . import inks
from .inks import INK, NATIVE, gamut, refine

def pick():
    if torch.cuda.is_available(): return 'cuda'
    return 'xpu' if hasattr(torch, 'xpu') and torch.xpu.is_available() else 'cpu'

def load(path, box, size):
    Image.MAX_IMAGE_PIXELS = None; im = Image.open(path).convert('RGB'); w, h = im.size
    if box:
        x0, y0, x1, y1 = box
        if not (0 <= x0 < x1 <= 1 and 0 <= y0 < y1 <= 1): raise SystemExit('--box is x0,y0,x1,y1 in fractions of the image')
        im = im.crop((round(x0 * w), round(y0 * h), round(x1 * w), round(y1 * h)))
    return ImageOps.fit(im, size, Image.LANCZOS)

class Fit:
    """Stage 1. Each pixel is a mix of the six inks, so every result is reachable. Returns linear RGB, h*w*3."""
    def __init__(s, rgb, dev, grain):
        s.dev, s.grain = dev, grain; t = lambda a: torch.tensor(np.asarray(a), dtype=torch.float32, device=dev)
        s.I = t(INK); s.M1, s.M2, s.Yk = t(inks._M1), t(inks._M2), (s.I @ t(inks._XYZ[1]))[:, None, None]
        s.white = s.I[1][:, None, None]; s.base = t(gamut(rgb)).permute(2, 0, 1); s.ref = t(rgb / 255.).permute(2, 0, 1)
        s.vgg = torchvision.models.vgg16(weights='IMAGENET1K_V1').features[:16].eval().to(dev).requires_grad_(False)
        s.mu, s.sd = t([.485, .456, .406])[:, None, None], t([.229, .224, .225])[:, None, None]
        lin = torch.where(s.ref <= .04045, s.ref / 12.92, ((s.ref + .055) / 1.055) ** 2.4)
        rl, bl = s.lab(lin), s.lab(s.base / s.white); s.pr = s.pyramid(rl[0]); n = rl[1:].norm(dim=0)
        s.goal = torch.cat([bl[:1], rl[1:] / (n + .004) * torch.maximum(bl[1:].norm(dim=0), .75 * n.clamp(max=.09))])   # the original's hue, at a strength the inks can reach
    def lab(s, l): return torch.einsum('ij,jhw->ihw', s.M2, torch.einsum('ij,jhw->ihw', s.M1, l).clamp(min=1e-5) ** (1 / 3))
    def pyramid(s, L):
        o, x = [], L[None, None]
        for _ in range(5): d = F.avg_pool2d(x, 2); o.append(x - F.interpolate(d, size=x.shape[2:], mode='bilinear', align_corners=False)); x = d
        return o
    def feats(s, x):
        o = []; x = ((x - s.mu) / s.sd)[None]
        for i, l in enumerate(s.vgg):
            x = l(x)
            if i in (3, 8, 15): f = x.float(); o.append(f / (f.pow(2).sum(1, keepdim=True) + 1e-6).sqrt())
        return o
    def vgg_grad(s, T, tile):
        """VGG distance and its gradient on T, tile by tile, on a grid that moves every step so no seam can form."""
        h, w = T.shape[1:]; g = torch.zeros_like(T); tot = 0.; amp = torch.autocast(s.dev, torch.bfloat16)      # not float16: small gradients round to zero there
        oy, ox = (int(v) * 8 for v in torch.randint(0, tile // 8, (2,)))
        for y, x in itertools.product(range(-oy, h, tile), range(-ox, w, tile)):
            a, b, c, d = max(y, 0), min(y + tile, h), max(x, 0), min(x + tile, w)
            if b - a < 16 or d - c < 16: continue
            p = T[:, a:b, c:d].detach().requires_grad_(True); v = (p / s.white).clamp(0, 1.3)
            v = torch.where(v <= .0031308, 12.92 * v, 1.055 * v.clamp(min=.0031308) ** (1 / 2.4) - .055)
            with amp:
                with torch.no_grad(): r = s.feats(s.ref[:, a:b, c:d])
                f = s.feats(v)
            e = sum(((i - j) ** 2).sum(1).mean() for i, j in zip(f, r)) * ((b - a) * (d - c) / (h * w))
            g[:, a:b, c:d], = torch.autograd.grad(e, p); tot += float(e.detach())
        return tot, g
    def run(s, steps, tile, log):
        z = torch.zeros(6, *s.ref.shape[1:], device=s.dev, requires_grad=True); mk = lambda w: torch.einsum('khw,kc->chw', w, s.I)
        opt = torch.optim.Adam([z], lr=.25)
        for _ in range(120):
            l = ((mk(torch.softmax(z, 0)).clamp(min=1e-5) ** .5 - s.base.clamp(min=1e-5) ** .5) ** 2).mean(); opt.zero_grad(set_to_none=True); l.backward(); opt.step()
        opt = torch.optim.Adam([z])
        for i in range(steps):
            opt.param_groups[0]['lr'] = .08 * (.1 + .9 * math.cos(math.pi / 2 * i / steps))      # large steps first, settling at the end
            w = torch.softmax(z, 0); T = mk(w); L = s.lab(T / s.white); v, g = s.vgg_grad(T, tile)
            contrast = sum((a - b).abs().mean() for a, b in zip(s.pyramid(L[0]), s.pr)); lo = F.avg_pool2d(L[None] - s.goal[None], 16)
            color = (lo[:, 1:] ** 2).mean() * 1200 + (lo[:, :1] ** 2).mean() * 48 + ((L[1:] - s.goal[1:]) ** 2).mean() * 120
            grain = (w * (s.Yk - (w * s.Yk).sum(0)) ** 2).sum(0).mean()
            loss = contrast * 2 + color + s.grain * grain + (T * g).sum() * .15
            opt.zero_grad(set_to_none=True); loss.backward(); opt.step()
            if i % 40 == 0 or i == steps - 1: log(f'fit {i + 1}/{steps}: vgg {v:.4f} contrast {contrast.item():.4f} color {color.item():.4f} grain {grain.item():.4f}')
        return mk(torch.softmax(z, 0)).detach()

@torch.no_grad()
def anneal(T, dev, sweeps, wy, speck, log):
    """Stage 2. Gibbs sampling on an 8-pixel lattice under exponential eye filters (Nasanen brightness, Mullen color) blended over 0.5, 0.8 and 1.6 m."""
    t = lambda a: torch.tensor(np.asarray(a), dtype=torch.float32, device=dev); P = 32; S = 8
    Ti = t(inks.yycc(T.permute(1, 2, 0).cpu().numpy())).permute(2, 0, 1); Ii = t(inks.yycc(INK)); Tp = F.pad(Ti[None], (P,) * 4, mode='reflect')[0]; h, w = Tp.shape[1:]
    f = torch.sqrt(torch.fft.fftfreq(h, device=dev)[:, None] ** 2 + torch.fft.rfftfreq(w, device=dev)[None] ** 2); G = torch.zeros(3, h, w // 2 + 1, device=dev)
    for mm, g in ((500, .3), (800, .4), (1600, .3)):
        c = f / math.degrees(.272 / mm); G[0] += g * wy * torch.exp(-2 * .193 * c); G[1:] += g * torch.exp(-2 * .419 * c)
    K0 = torch.fft.irfft2(G, s=(h, w))[:, 0, 0]; field = lambda q: torch.fft.irfft2(torch.fft.rfft2(Ii[q].permute(2, 0, 1) - Tp) * G, s=(h, w))
    gap = (Ii[:, 0][:, None, None] - Tp[0]) ** 2 * speck * K0[0]; q = ((Tp[None] - Ii[:, :, None, None]) ** 2).sum(1).argmin(0); D = Ii[:, None] - Ii[None]; own = (D ** 2 * K0).sum(-1)
    t0 = time.time()
    for s in range(sweeps):
        tau = 16 * (.2 / 16) ** (s / max(1, sweeps - 1))
        for k in torch.randperm(S * S).tolist():
            a, b = divmod(k, S); C = field(q)[:, a::S, b::S]; o = q[a::S, b::S]
            dE = own[:, o] + 2 * torch.einsum('nhwc,chw->nhw', D[:, o], C) + gap[:, a::S, b::S]
            q[a::S, b::S] = (-dE / tau - torch.log(-torch.log(torch.rand_like(dE).clamp(1e-9, 1 - 1e-7)))).argmax(0)
        if s % 50 == 0: int(q[0, 0]); log(f'sweep {s + 1}/{sweeps}, {time.time() - t0:.0f}s')
    e = Ii[q].permute(2, 0, 1) - Tp; log(f'annealed {sweeps} sweeps, energy {float((e * field(q)).sum() / (h * w)):.3f}'); return q[P:-P, P:-P].cpu().numpy()

def render(rgb, dev=None, steps=160, sweeps=260, wy=4., speck=.2, grain=.3, tile=512, log=print):
    dev = dev or pick(); torch.manual_seed(0); T = Fit(rgb, dev, grain).run(steps, tile, log)
    if dev != 'cpu': getattr(torch, dev).empty_cache()
    q = anneal(T, dev, sweeps, wy, speck, log); Tn = T.permute(1, 2, 0).cpu().numpy()
    return refine(NATIVE[q], Tn, mm=700, wy=wy, passes=6, lam=speck), Tn

def main():
    p = argparse.ArgumentParser(prog='spectra-ink', description=__doc__); a = p.add_argument
    a('image'); a('out'); a('--box', help='crop first: x0,y0,x1,y1 in fractions of the image'); a('--portrait', action='store_true'); a('--device', choices=['cuda', 'xpu', 'cpu'])
    a('--steps', type=int, default=160, help='neural fit steps'); a('--sweeps', type=int, default=260, help='annealing passes'); a('--speck', type=float, default=.2, help='penalty on lone light or dark dots')
    a('--grain', type=float, default=.3, help='how hard to avoid grainy tones'); a('--tile', type=int, default=512, help='smaller uses less GPU memory'); a('--size', help='WxH, for tests'); o = p.parse_args(); t0 = time.time()
    size = tuple(map(int, o.size.split('x'))) if o.size else (1440, 2560) if o.portrait else (2560, 1440); log = lambda m: print(f'{time.time() - t0:6.1f}s {m}', flush=True)
    im = load(o.image, [float(v) for v in o.box.split(',')] if o.box else None, size); dev = o.device or pick(); log(f'{dev}, {size[0]}x{size[1]}')
    n, _ = render(np.asarray(im), dev, o.steps, o.sweeps, speck=o.speck, grain=o.grain, tile=o.tile, log=log); Image.fromarray(n).save(o.out); log(f'wrote {o.out}')
if __name__ == '__main__': main()
