"""EMDX image server. Dithers pictures and web pages to the panel inks, then hands them over; if a panel sleeps, the newest picture waits for it.
  curl --data-binary @photo.jpg 'http://SERVER:8086/show?panel=ID'          photo or art (cropped to fill; fit=contain pads)
  ...&quality=best   for art: the Arc worker fits and places every dot; minutes, not seconds
  curl -X POST 'http://SERVER:8086/page?panel=ID&url=http://...'            web page (1440x2560 CSS px; landscape=1 for 2560x1440)
  curl http://SERVER:8086/status      GET /preview/ID.png = simulated look
Only Trusted may POST: Media can reach this port too."""
import io, ipaddress, json, os, pathlib, subprocess, tempfile, threading, time, urllib.request, uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit
import numpy as np
from PIL import Image, ImageOps
from . import inks, mdc
W, H = 1440, 2560
BASE = os.environ['BASE_URL']; PANELS = json.loads(os.environ['PANELS']); DATA = pathlib.Path('/data')
ALLOW = [ipaddress.ip_network(n) for n in os.environ.get('ALLOW', '192.168.1.0/24').split(',')]
state = {p: {'state': 'idle'} for p in PANELS}; pending, lock, work = {}, threading.Lock(), threading.Lock()
ART = os.environ.get('ART_URL', 'http://art/render'); jobs = {}      # newest request per panel
locked_out = False                      # a refused PIN stops everything: the panel locks after 5 wrong tries

def shape(im, q):
    im = ImageOps.exif_transpose(im)
    if im.mode in ('RGBA', 'LA', 'P'): im = im.convert('RGBA'); im = Image.alpha_composite(Image.new('RGBA', im.size, 'white'), im)
    im = im.convert('RGB')
    if q.get('landscape'): im = im.rotate(90 if q['landscape'] == '2' else -90, expand=True)     # 1 = portrait top on the left, 2 = on the right
    if im.size != (W, H): im = ImageOps.pad(im, (W, H), Image.LANCZOS, color='white') if q.get('fit') == 'contain' else ImageOps.fit(im, (W, H), Image.LANCZOS)
    return np.asarray(im)
def convert(rgb, q): return inks.dither(inks.snap_edges(rgb), float(q.get('chroma', 1)))
def best(panel, rgb, job):
    """Hand the picture to the art worker, then queue the result unless something newer was sent meanwhile."""
    try:
        b = io.BytesIO(); Image.fromarray(rgb).save(b, 'PNG')
        with urllib.request.urlopen(urllib.request.Request(ART, b.getvalue()), timeout=3600) as r: native = np.asarray(Image.open(io.BytesIO(r.read())).convert('RGB'))
        if native.shape != (H, W, 3) or not (native[:, :, None] == inks.NATIVE).all(-1).any(-1).all(): raise ValueError('art worker returned a bad picture')
        with work:
            if jobs.get(panel) == job: submit(panel, native)
    except Exception as e:
        if jobs.get(panel) == job: state[panel].update(state='failed', error=repr(e))
def shoot(url, q):
    if urlsplit(url).scheme not in ('http', 'https'): raise ValueError('url must be http(s)')
    w, h = (H, W) if q.get('landscape') else (W, H)
    with tempfile.TemporaryDirectory() as t:
        subprocess.run(['chromium', '--headless', '--no-sandbox', '--hide-scrollbars', '--disable-gpu', '--disable-lcd-text', '--disable-dev-shm-usage', f'--user-data-dir={t}/p',
                        f'--window-size={w},{h}', '--virtual-time-budget=8000', f'--screenshot={t}/s.png', url], check=True, timeout=50, capture_output=True)
        return Image.open(f'{t}/s.png').convert('RGB')
def submit(panel, native):
    fid = str(uuid.uuid4()).upper(); b = io.BytesIO(); Image.fromarray(native).save(b, 'PNG'); (DATA / f'{fid}.png').write_bytes(b.getvalue())
    lin = np.zeros(native.shape)
    for k in range(6): lin[(native == inks.NATIVE[k]).all(-1)] = inks.INK[k]
    s = lin.reshape(H // 2, 2, W // 2, 2, 3).mean((1, 3)); Image.fromarray((255 * np.clip(s, 0, 1) ** (1 / 2.2)).astype(np.uint8)).save(DATA / f'preview-{panel}.png')
    with lock: pending[panel] = fid; state[panel] = {'state': 'waiting', 'id': fid, 'since': time.strftime('%F %T')}
    return fid
def deliver():
    global locked_out
    while True:
        for panel, fid in list(pending.items()):
            if locked_out: break
            try:
                m = mdc.MDC(PANELS[panel])
                try: u = f'{BASE}/c/{fid}.json'.encode(); m.cmd(0xC7, 0x53, 0x80, len(u), *u)
                finally: m.s.close()
                with lock:
                    if pending.get(panel) == fid: del pending[panel]
                    if state[panel].get('id') == fid and state[panel]['state'] == 'waiting': state[panel]['state'] = 'accepted'
                for f in DATA.glob('*-*-*-*-*.png'):
                    if f.stat().st_mtime < time.time() - 7 * 86400: f.unlink()
            except SystemExit as e:
                locked_out |= 'login refused' in str(e); state[panel]['error'] = str(e)
            except Exception as e: state[panel]['error'] = repr(e)
        time.sleep(5)
class Handler(BaseHTTPRequestHandler):
    def send(self, code, body, ctype='application/json'):
        body = body if isinstance(body, bytes) else (json.dumps(body, indent=1) + '\n').encode()
        self.send_response(code); self.send_header('Content-Type', ctype); self.send_header('Content-Length', str(len(body))); self.end_headers()
        if self.command != 'HEAD': self.wfile.write(body)
    def do_GET(self):
        p = urlsplit(self.path).path
        if p in ('/', '/status'): return self.send(200, {'panels': state, 'pin_refused': locked_out})
        if p.startswith('/preview/') and p[9:-4] in PANELS and (f := DATA / f'preview-{p[9:-4]}.png').exists(): return self.send(200, f.read_bytes(), 'image/png')
        if p.startswith('/c/'):
            stem, _, ext = p[3:].rpartition('.')
            try: fid = str(uuid.UUID(stem)).upper()
            except ValueError: return self.send(404, {})
            f = DATA / f'{fid}.png'
            if f.exists() and ext == 'json': return self.send(200, mdc.manifest(f'{BASE}/c/{fid}.png', fid, f.stat().st_size))
            if f.exists() and ext == 'png':
                self.send(200, f.read_bytes(), 'image/png')
                for n, s in state.items():
                    if s.get('id') == fid and self.client_address[0] == PANELS[n]: s.update(state='downloaded', at=time.strftime('%F %T')); s.pop('error', None)
                return
        self.send(404, {})
    do_HEAD = do_GET
    def do_POST(self):
        if self.path == '/content-transfer-progress': self.rfile.read(min(int(self.headers.get('Content-Length', 0)), 65536)); return self.send(200, {})   # panel's download reports
        if not any(ipaddress.ip_address(self.client_address[0]) in n for n in ALLOW): return self.send(403, {'error': 'not allowed from here'})
        u = urlsplit(self.path); q = {k: v[0] for k, v in parse_qs(u.query).items()}; panel = q.get('panel')
        if panel not in PANELS: return self.send(400, {'error': f'panel must be one of {list(PANELS)}'})
        try:
            if u.path == '/show':
                n = int(self.headers.get('Content-Length', 0))
                if not 0 < n < 64 << 20: return self.send(413, {'error': 'image must be 1 byte to 64 MB'})
                im = Image.open(io.BytesIO(self.rfile.read(n)))
            elif u.path == '/page': im = shoot(q['url'], q)
            else: return self.send(404, {})
            job = jobs[panel] = str(uuid.uuid4()); rgb = shape(im, q)
            if q.get('quality') == 'best':
                with lock: pending.pop(panel, None); state[panel] = {'state': 'rendering', 'since': time.strftime('%F %T')}
                threading.Thread(target=best, args=(panel, rgb, job), daemon=True).start(); return self.send(202, {'panel': panel, 'state': 'rendering'})
            with work: fid = submit(panel, convert(rgb, q))
            self.send(202, {'panel': panel, 'id': fid})
        except Exception as e: self.send(400, {'error': repr(e)})
if __name__ == '__main__':
    inks.lut(); threading.Thread(target=deliver, daemon=True).start(); ThreadingHTTPServer(('', 80), Handler).serve_forever()
