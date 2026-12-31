"""Web console and image server for the displays. Open http://SERVER:8086/ or script it:
  curl --data-binary @photo.jpg 'http://SERVER:8086/show?panel=ID'      any image, SVG included; &landscape=1  &fit=contain  &quality=best
  curl -X POST 'http://SERVER:8086/page?panel=ID&url=http://...'        web page
Only the networks in ALLOW may use it; the displays may only fetch their pictures."""
import io, ipaddress, json, math, os, pathlib, re, socket, subprocess, tempfile, threading, time, urllib.request, uuid
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit
import numpy as np
from PIL import Image, ImageOps
from . import inks, mdc
from .panels import Fleet
try: import pillow_heif; pillow_heif.register_heif_opener()
except ImportError: pass
W, H = 1440, 2560; Image.MAX_IMAGE_PIXELS = 200_000_000
nets = lambda k: [ipaddress.ip_network(n.strip()) for n in os.environ[k].split(',')]; ALLOW, SCAN = nets('ALLOW'), nets('SCAN'); BASE = os.environ['BASE_URL'].rstrip('/')
HOSTS = {urlsplit(BASE).hostname, 'localhost', *os.environ.get('HOSTS', '').replace(',', ' ').split()}
DATA = pathlib.Path(os.environ.get('DATA', '/data')); ART = os.environ.get('ART_URL')          # none: no best quality
fleet = Fleet(DATA, BASE)
sources, jobs = {}, {}; work = threading.Lock(); browser = threading.Semaphore(2)     # uploads waiting to be sent; newest request per panel

# ---- pictures
class Source:
    """Something to show: an image, an SVG or a web address."""
    def __init__(s, data=None, url=None, name=''):
        s.url, s.data, s.name, s.at, s.shots = url, data, name, time.time(), {}; s.kind = 'page'
        if url:
            if urlsplit(url).scheme not in ('http', 'https') or not urlsplit(url).hostname: raise ValueError('the address must start with http:// or https://')
            if re.search(r'\.(jpe?g|png|svg|webp|gif|heic|avif)$', urlsplit(url).path, re.I):
                with urllib.request.urlopen(urllib.request.Request(url, headers={'User-Agent': 'Mozilla/5.0 (X11; Linux x86_64) spectra-ink'}), timeout=30) as r:
                    if r.headers.get_content_type().startswith('image/'): s.data = r.read(64 << 20)
        if s.data is not None:
            if re.search(rb'<svg[\s>]', s.data[:4096], re.I) and not s.data[:1] > b'\x7f': s.kind = 'svg'
            else: s.im = flat(Image.open(io.BytesIO(s.data))); s.kind = 'image'
    def canvas(s, w, h, q):
        """The picture upright at w*h."""
        if s.kind == 'image':
            if q.get('fit') == 'contain': return ImageOps.pad(s.im, (w, h), Image.LANCZOS, color='white')
            p = {'start': 0, 'end': 1}.get(q.get('crop'), .5); return ImageOps.fit(s.im, (w, h), Image.LANCZOS, centering=(p, p))
        fit = 'contain' if q.get('fit') == 'contain' else 'cover'; pos = {'start': '0% 0%', 'end': '100% 100%'}.get(q.get('crop'), '50% 50%'); zoom = min(4., max(.5, float(q.get('zoom', 1)))); key = (w, h, fit, pos, zoom)
        if key not in s.shots:
            with tempfile.TemporaryDirectory() as t:
                if s.kind == 'svg':      # as an <img>, so scripts and outside files in it stay off
                    pathlib.Path(t, 'p.svg').write_bytes(s.data); pathlib.Path(t, 'p.html').write_text(f'<body style="margin:0;background:#fff"><img src="p.svg" style="display:block;width:100vw;height:100vh;object-fit:{fit};object-position:{pos}">'); s.shots[key] = shoot(f'file://{t}/p.html', w, h, 1)
                else: s.shots[key] = shoot(s.url, w, h, zoom)
        return s.shots[key]
def flat(im):
    im = ImageOps.exif_transpose(im)
    if im.mode in ('RGBA', 'LA', 'P', 'PA'): im = im.convert('RGBA'); im = Image.alpha_composite(Image.new('RGBA', im.size, 'white'), im)
    if im.mode.startswith('I;16'): im = Image.fromarray((np.asarray(im) >> 8).astype(np.uint8))
    return im.convert('RGB')
def shoot(url, w, h, zoom=1):
    """zoom is the browser's device pixel ratio: the page lays out at w/zoom and is drawn at full panel pixels. Any part pixel over is cut off, never resampled."""
    with browser, tempfile.TemporaryDirectory() as t:
        try: subprocess.run([os.environ.get('CHROMIUM', 'chromium'), '--headless', '--no-sandbox', '--hide-scrollbars', '--disable-gpu', '--disable-lcd-text', '--disable-dev-shm-usage', f'--user-data-dir={t}/p', f'--force-device-scale-factor={zoom}',
                             f'--window-size={math.ceil(w / zoom)},{math.ceil(h / zoom)}', '--virtual-time-budget=8000', f'--screenshot={t}/s.png', url], check=True, timeout=60, capture_output=True, env={**os.environ, 'FONTCONFIG_FILE': str(pathlib.Path(__file__).with_name('fonts.conf'))})
        except subprocess.TimeoutExpired: raise ValueError('the page took over a minute to load') from None
        if not os.path.exists(f'{t}/s.png'): raise ValueError('the page could not be drawn')
        im = Image.open(f'{t}/s.png').convert('RGB'); return Image.fromarray(inks.settle(np.asarray(im.crop((0, 0, w, h)))))
def turned(q):
    if q.get('landscape'): return 270 if q['landscape'] == '2' else 90          # 90 = the panel's top is on the left
    t = int(q.get('turn', 0))
    if t not in (0, 90, 180, 270): raise ValueError('turn must be 0, 90, 180 or 270')
    return t
def layout(src, q):
    """h*w*3 as the panel is wired: 1440x2560 portrait."""
    t = turned(q); im = src.canvas(*((H, W) if t in (90, 270) else (W, H)), q); return np.asarray(im.rotate(-t, expand=True) if t else im)
def convert(rgb, q): return inks.dither(inks.snap_edges(rgb), float(q.get('chroma', 1)))
def seen(native, turn=0):
    """How the ink dots look from a step back, upright, half size."""
    lin = inks.INK[(native[:, :, None] == inks.NATIVE).all(-1).argmax(-1)]; a = lin.reshape(H // 2, 2, W // 2, 2, 3).mean((1, 3)) / inks.INK[1]
    im = Image.fromarray((255 * np.clip(a, 0, 1) ** (1 / 2.2)).astype(np.uint8)); return im.rotate(turn, expand=True) if turn else im
def png(im): b = io.BytesIO(); im.save(b, 'PNG', compress_level=3); return b.getvalue()
def submit(p, native, turn):
    fid = str(uuid.uuid4()).upper(); (DATA / f'{fid}.png').write_bytes(png(Image.fromarray(native))); (DATA / f'{fid}.view.png').write_bytes(png(seen(native, turn))); p.show(fid); return fid
def best(p, rgb, turn, job):
    """The art worker takes minutes; queue its result unless something newer was sent meanwhile."""
    try:
        with urllib.request.urlopen(urllib.request.Request(ART, png(Image.fromarray(rgb))), timeout=7200) as r: native = np.asarray(Image.open(io.BytesIO(r.read())).convert('RGB'))
        if native.shape != (H, W, 3) or not (native[:, :, None] == inks.NATIVE).all(-1).any(-1).all(): raise ValueError('the art renderer returned a bad picture')
        native = inks.keep(native, rgb)
        if jobs.get(p.id) == job: submit(p, native, turn)
    except Exception as e:
        if jobs.get(p.id) == job: p.run.update(state='failed', error=f'Best-quality render failed: {e}')
    finally:
        if jobs.get(p.id) == job: jobs.pop(p.id); unfinished(p).unlink(missing_ok=True)
def unfinished(p): return DATA / f'job-{p.id}.png'          # what is being drawn, kept so a restart can start it again
def resume(p):
    if p.run['state'] != 'rendering': return
    if not unfinished(p).exists(): p.run.update(state='failed', error='The server restarted while drawing this picture. Send it again.'); return
    job = jobs[p.id] = str(uuid.uuid4()); p.run['since'] = time.time(); threading.Thread(target=best, args=(p, np.asarray(Image.open(unfinished(p)).convert('RGB')), p.cfg['turn'], job), daemon=True).start()
def send(p, src, q, repeat=None):
    if q.get('quality') == 'best' and not ART: raise ValueError('best quality needs the art renderer')
    with work: rgb = layout(src, q); t = turned(q); native = None if q.get('quality') == 'best' else convert(rgb, q)
    job = jobs[p.id] = str(uuid.uuid4()); p.cfg['turn'] = t; p.cfg['repeat'] = repeat
    if native is not None: jobs.pop(p.id, None); unfinished(p).unlink(missing_ok=True); return {'panel': p.id, 'id': submit(p, native, t)}
    unfinished(p).write_bytes(png(Image.fromarray(rgb))); p.run.update(state='rendering', since=time.time(), error=None, pending=None); fleet.save(); threading.Thread(target=best, args=(p, rgb, t, job), daemon=True).start(); return {'panel': p.id, 'state': 'rendering'}
def repeats():
    """Redraw repeating web pages; a display in deep sleep gets its fresh copy ready 3 minutes before it wakes."""
    while True:
        for p in list(fleet.panels.values()):
            r = p.cfg['repeat']; wake = p.run['next_wake'] if p.cfg['mode'] == 'deep' else None
            if not r or time.time() < max(r['last'] + r['minutes'] * 60 if not wake else max(wake - 180, r['last'] + 600), r.get('hold', 0)): continue
            try:
                n = convert(layout(Source(url=r['url']), r['q']), r['q']); cur = p.run['pending'] or p.run['current']; old = DATA / f'{cur}.png'
                if p.cfg['repeat'] is not r: continue            # replaced while drawing
                r.pop('error', None); r['last'] = time.time()
                if not (cur and old.exists() and np.array_equal(np.asarray(Image.open(old).convert('RGB')), n)): submit(p, n, p.cfg['turn'])
            except Exception as e: r['error'] = str(e)[:200]; r['hold'] = time.time() + 300
            fleet.save()
        keep = fleet.in_use()
        for f in DATA.glob('*-*-*-*-*.*'):
            if f.name.split('.')[0] not in keep and f.stat().st_mtime < time.time() - 7 * 86400 and f.suffix in ('.png', '.json'): f.unlink(missing_ok=True)
        for k in [k for k, s in sources.items() if s.at < time.time() - 6 * 3600]: sources.pop(k, None)
        time.sleep(15)
def find():
    """Addresses on the displays' network that greet like a Samsung display. No PIN is sent."""
    def hello(ip):
        try:
            with socket.create_connection((ip, 1515), 1.5) as c: c.settimeout(2); return ip if c.recv(32).startswith(b'MDCSTART<<TLS>>') else None
        except OSError: return None
    with ThreadPoolExecutor(32) as x: got = [i for i in x.map(hello, (str(h) for n in SCAN for h in n.hosts())) if i]
    return [{'host': i, 'panel': next((p.id for p in fleet.panels.values() if p.cfg['host'] == i), None)} for i in got]

# ---- web
class Handler(BaseHTTPRequestHandler):
    protocol_version = 'HTTP/1.1'
    def log_message(s, f, *a):
        if 'GET /api/state' not in str(a[0] if a else ''): super().log_message(f, *a)
    def send(s, code, body, ctype='application/json', cache='no-store'):
        body = body if isinstance(body, bytes) else (json.dumps(body, indent=1) + '\n').encode()
        s.send_response(code); s.send_header('Content-Type', ctype); s.send_header('Content-Length', str(len(body))); s.send_header('Cache-Control', cache); s.send_header('X-Content-Type-Options', 'nosniff'); s.end_headers()
        if s.command != 'HEAD': s.wfile.write(body)
    def allowed(s): return any(ipaddress.ip_address(s.client_address[0]) in n for n in ALLOW)
    def do_GET(s):
        u = urlsplit(s.path); p = u.path; q = {k: v[0] for k, v in parse_qs(u.query).items()}
        if m := re.fullmatch(r'/c/([0-9A-Fa-f-]{36})(~\d)?\.(json|png)', p):
            f = DATA / f'{m[1].upper()}.{m[3]}'
            if not f.exists(): return s.send(404, {})
            s.send(200, f.read_bytes(), 'image/png' if m[3] == 'png' else 'application/json')
            if s.command == 'GET':
                for d in fleet.panels.values(): d.fetched(s.client_address[0], m[1].upper())
            return
        if not s.allowed(): return s.send(403, {'error': 'not allowed from here'})
        try:
            if p == '/': return s.send(200, pathlib.Path(__file__).with_name('console.html').read_bytes(), 'text/html; charset=utf-8')
            if p == '/api/state': return s.send(200, {'now': time.time(), 'best': bool(ART), 'panels': [{**d.view(), 'rendering': d.id in jobs} for d in fleet.panels.values()]})
            if p == '/status': return s.send(200, {'panels': {d.id: {k: d.run[k] for k in ('state', 'current', 'pending', 'error')} for d in fleet.panels.values()}})
            if m := re.fullmatch(r'/(?:api/)?(picture|preview|battery|events|story|report)/(\w+)(?:\.png)?', p):
                d = fleet.panels.get(m[2])
                if not d: return s.send(404, {'error': 'no such display'})
                if m[1] == 'battery': return s.send(200, d.samples[-3000:])
                if m[1] == 'events': return s.send(200, d.events())
                if m[1] in ('story', 'report'): return s.send(200, getattr(d, m[1])())
                f = DATA / f"{d.run['pending'] or d.run['current']}.view.png"; return s.send(200, f.read_bytes(), 'image/png') if f.exists() else s.send(404, {})
            if p == '/api/options': return s.send(200, mdc.OPTION_FORM)
            if p == '/api/look':
                with work: t = turned(q); im = seen(convert(layout(sources[q['source']], q), q), t)
                return s.send(200, png(im), 'image/png')
        except KeyError: return s.send(410, {'error': 'That upload has expired. Choose the file again.'})
        except Exception as e: return s.send(400, {'error': str(e) or repr(e)})
        s.send(404, {})
    do_HEAD = do_GET
    def body(s, cap=64 << 20):
        n = int(s.headers.get('Content-Length', 0))
        if not 0 <= n <= cap: s.close_connection = True; raise ValueError('files can be up to 64 MB')
        return s.rfile.read(n)
    def do_POST(s):
        if s.path == '/content-transfer-progress': s.body(1 << 16); return s.send(200, {})          # the panels' own download reports
        host = (s.headers.get('Host') or '').rsplit(':', 1)[0]; origin = s.headers.get('Origin')
        if not s.allowed() or host not in HOSTS or origin and urlsplit(origin).netloc != s.headers.get('Host'): s.close_connection = True; return s.send(403, {'error': 'not allowed from here'})
        u = urlsplit(s.path); q = {k: v[0] for k, v in parse_qs(u.query).items()}; parts = u.path.strip('/').split('/')
        try:
            data = s.body()
            if u.path in ('/show', '/page'):
                if q.get('panel') not in fleet.panels: raise ValueError(f'panel must be one of {list(fleet.panels)}')
                return s.send(202, send(fleet.panels[q['panel']], Source(url=q['url']) if u.path == '/page' else Source(data=data), q))
            if u.path == '/api/source':
                try: src = Source(url=q['url']) if 'url' in q else Source(data=data, name=q.get('name', ''))
                except (Image.UnidentifiedImageError, Image.DecompressionBombError): raise ValueError('That file is not a picture this can read. JPEG, PNG, SVG, WebP, GIF and HEIC work.') from None
                k = uuid.uuid4().hex; sources[k] = src
                for old in sorted(sources, key=lambda i: sources[i].at)[:-12]: sources.pop(old)
                return s.send(200, {'source': k, 'kind': src.kind, 'size': getattr(src, 'im', None) and src.im.size})
            if u.path == '/api/send':
                src = sources.get(q.get('source'))
                if not src: raise ValueError('That upload has expired. Choose the file again.')
                to = [fleet.panels[i] for i in q['to'].split(',')]; n = int(q.get('repeat', 0)); keep = {k: v for k, v in q.items() if k in ('turn', 'fit', 'zoom', 'crop')}
                if n and (src.kind != 'page' or not 5 <= n <= 10080): raise ValueError('only web pages can repeat')
                return s.send(202, [send(p, src, q, {'url': src.url, 'q': keep, 'minutes': n, 'last': time.time()} if n else None) for p in to])
            if u.path == '/api/find': return s.send(200, find())
            if u.path == '/api/add':
                j = json.loads(data); ip = str(ipaddress.ip_address(j['host']))
                if not any(ipaddress.ip_address(ip) in n for n in SCAN): raise ValueError(f"displays live on {', '.join(map(str, SCAN))}")
                return s.send(200, {'panel': fleet.adopt(ip, code(j.get('pin')))})
            if len(parts) == 3 and parts[:2] == ['api', 'panel']:
                p = fleet.panels[parts[2]]; j = json.loads(data)
                if 'action' in j: p.ask(j['action'])
                elif 'options' in j: p.choose(j['options'])
                elif j.get('stop_repeat'): p.set(repeat=None)
                else:
                    new = {k: j[k] for k in ('name', 'mode', 'every', 'at', 'cleaning') if k in j}
                    if 'name' in new: new['name'] = str(new['name']).strip()[:40] or p.id
                    if j.get('pin'): new['pin'] = code(j['pin'])
                    p.set(**new)
                return s.send(200, p.view())
            s.send(404, {'error': 'no such address'})
        except KeyError as e: s.send(400, {'error': f'missing or unknown: {e}'})
        except mdc.PinRefused as e: s.send(400, {'error': f'{e}. Check the PIN on the display before trying again: five wrong tries lock it.'})
        except Exception as e: s.send(400, {'error': str(e) or repr(e)})
def code(p):
    if p and not re.fullmatch(r'\d{6}', str(p)): raise ValueError('the PIN is 6 digits')
    return str(p) if p else None
if __name__ == '__main__':
    inks.lut(); [(resume(p), fleet.start(p)) for p in fleet.panels.values()]; threading.Thread(target=repeats, daemon=True).start(); ThreadingHTTPServer(('', 80), Handler).serve_forever()
