import io, json, os, pathlib, shutil, tempfile, threading, unittest, urllib.error, urllib.request, numpy as np
from http.server import ThreadingHTTPServer
from unittest import mock
from PIL import Image
from spectra_ink import inks, mdc
from spectra_ink.inks import INK, NATIVE, dither, gamut, refine, yycc
def seen(n, t, s=3):
    e = yycc(INK[(n[:, :, None] == NATIVE).all(-1).argmax(-1)]) - yycc(t); h, w = e.shape[:2]
    k = np.exp(-2 * np.pi ** 2 * s * s * (np.fft.fftfreq(h)[:, None] ** 2 + np.fft.fftfreq(w)[None] ** 2))[..., None]
    return float((np.fft.ifft2(np.fft.fft2(e, axes=(0, 1)) * k, axes=(0, 1)).real[8:-8, 8:-8] ** 2).mean())
class Ink(unittest.TestCase):
    def setUp(s): y, x = np.mgrid[0:96, 0:96]; s.im = np.stack([90 + x, 130 + y // 2, 220 - x], -1).astype(np.uint8)
    def test_only_inks(s): s.assertTrue((dither(s.im)[:, :, None] == NATIVE).all(-1).any(-1).all())
    def test_pure_codes_survive(s):
        im = s.im.copy(); im[10:20, 10:60] = 0; im[30:40, 10:60] = (255, 0, 0); n = dither(im)
        s.assertTrue((n[10:20, 10:60] == 0).all() and (n[30:40, 10:60] == (255, 0, 0)).all())
    def test_refine_improves_and_respects_lock(s):
        n, t = dither(s.im), gamut(s.im); lock = np.zeros((96, 96), bool); lock[:, :20] = True; r = refine(n, t, lock=lock)
        s.assertLess(seen(r, t), seen(n, t)); s.assertTrue((r[:, :20] == n[:, :20]).all())
    def test_speck_penalty_reaches_c(s): t = gamut(s.im); n = dither(s.im); s.assertTrue((refine(n, t, lam=0) != refine(n, t, lam=2)).any())
    def test_page_type_becomes_solid_ink(s):
        rng = np.random.default_rng(0); a = np.full((200, 300, 3), (250, 250, 250), np.uint8)
        for x in range(10, 200, 9): a[20:50, x:x + 2] = (110, 110, 110); a[60:90, x:x + 2] = (0, 90, 200); a[100:130, x:x + 2] = (34, 34, 34)       # gray, link-blue and near-black strokes
        a[140:190, 10:120] = (150, 190, 150); photo = rng.integers(60, 240, (150, 80, 3), np.uint8); a[20:170, 215:295] = photo; b = inks.settle(a)
        s.assertTrue((b[30, 10] == 0).all() and (b[110, 10] == 0).all() and (b[70, 10] == (0, 0, 255)).all() and (b[5, 5] == 255).all())
        t = np.full((60, 60, 3), (230, 240, 228), np.uint8); t[20:40, 30:32] = 0; t = inks.settle(t); s.assertTrue((t[30, 28:30] == 255).all() and (t[30, 5] == (230, 240, 228)).all())      # clear margin on a tint
        s.assertTrue((b[150, 50] == (150, 190, 150)).all() and (b[20:170, 215:295] == photo).all())             # a tint and a photo are left for dithering
    def test_keep(s): im = s.im.copy(); im[5:9] = (255, 255, 0); n = inks.keep(np.zeros_like(im), im); s.assertTrue((n[5:9] == (255, 255, 0)).all() and not n[20:].any())
    def test_manifest(s): m = json.loads(mdc.manifest([('http://h/x.png', 'ID', 7, None)], 'M')); c = m['schedule'][0]['contents'][0]; s.assertEqual((c['image_url'], c['file_size']), ('http://h/x.png', '7'))
class Server(unittest.TestCase):
    @classmethod
    def setUpClass(c):
        c.d = tempfile.TemporaryDirectory()
        (pathlib.Path(c.d.name) / 'panels.json').write_text('{"A": {"host": "192.0.2.1"}}')
        with mock.patch.dict(os.environ, BASE_URL='http://h', DATA=c.d.name, ALLOW='127.0.0.0/8', SCAN='192.0.2.0/30, 198.51.100.0/30', ART_URL='http://art/render'):
            from spectra_ink import server
        c.s = server; c.web = ThreadingHTTPServer(('127.0.0.1', 0), server.Handler); threading.Thread(target=c.web.serve_forever, daemon=True).start(); c.url = f'http://localhost:{c.web.server_port}'
    @classmethod
    def tearDownClass(c): c.web.shutdown(); c.web.server_close(); c.d.cleanup()
    def call(s, path, data=None, **h):
        try:
            with urllib.request.urlopen(urllib.request.Request(s.url + path, data, h), timeout=30) as r: b = r.read(); return r.status, json.loads(b) if 'json' in r.headers['Content-Type'] else b
        except urllib.error.HTTPError as e: return e.code, json.loads(e.read())
    def pic(s): im = Image.new('RGB', (2560, 1440), 'white'); im.paste((255, 0, 0), (0, 0, 100, 100)); b = io.BytesIO(); im.save(b, 'PNG'); return b.getvalue()
    def test_site(s):
        s.assertEqual(s.s.HOSTS, {'h', 'localhost'}); seen = []; s.assertTrue(s.call('/api/state')[1]['best'])
        def refuse(a, t): seen.append(a[0]); raise OSError
        with mock.patch.object(s.s.socket, 'create_connection', refuse): s.assertEqual(s.s.find(), [])
        s.assertEqual(sorted(seen), ['192.0.2.1', '192.0.2.2', '198.51.100.1', '198.51.100.2'])
        c, j = s.call('/api/add', b'{"host": "203.0.113.5"}'); s.assertEqual((c, j['error']), (400, 'displays live on 192.0.2.0/30, 198.51.100.0/30'))
        with mock.patch.object(s.s, 'ART', None): c, j = s.call('/show?panel=A&quality=best', s.pic()); s.assertEqual((c, j['error']), (400, 'best quality needs the art renderer')); s.assertFalse(s.call('/api/state')[1]['best'])
    def test_turns(s):
        src = s.s.Source(data=s.pic()); red = (255, 0, 0); f = lambda **q: s.s.layout(src, q)
        s.assertEqual(f().shape, (2560, 1440, 3)); s.assertEqual(tuple(f(landscape='1')[5, -5]), red); s.assertEqual(tuple(f(turn='90')[5, -5]), red); s.assertEqual(tuple(f(turn='270')[-5, 5]), red)
        for t in (90, 270): v = s.s.seen(s.s.convert(f(turn=str(t)), {}), t); s.assertEqual(v.size, (1280, 720)); s.assertGreater(v.getpixel((5, 5))[0], v.getpixel((5, 5))[1] + 80)      # shown upright
    def test_upload_look_send(s):
        c, j = s.call('/api/source?name=a.png', s.pic()); s.assertEqual((c, j['kind']), (200, 'image')); c, b = s.call(f"/api/look?source={j['source']}&turn=90"); s.assertEqual(Image.open(io.BytesIO(b)).size, (1280, 720))
        c, r = s.call(f"/api/send?source={j['source']}&to=A&turn=90", b''); s.assertEqual(c, 202); v = s.call('/api/state')[1]['panels'][0]; s.assertEqual((v['state'], v['pending'], v['turn']), ('waiting', r[0]['id'], 90))
        s.assertEqual(Image.open(io.BytesIO(s.call('/api/picture/A')[1])).size, (1280, 720)); s.assertEqual(Image.open(io.BytesIO(s.call(f"/c/{r[0]['id']}~2.png")[1])).size, (1440, 2560))
    def test_restart_resumes_a_drawing(s):
        p = s.s.fleet.panels['A']; native = s.s.convert(s.s.layout(s.s.Source(data=s.pic()), {}), {}); reply = mock.MagicMock(); reply.__enter__.return_value.read.return_value = s.s.png(Image.fromarray(native)); asked = threading.Event(); go = threading.Event()
        def art(req, timeout): asked.set(); go.wait(10); return reply
        with mock.patch.object(s.s.urllib.request, 'urlopen', art):
            s.s.send(p, s.s.Source(data=s.pic()), {'quality': 'best'}); s.s.jobs.pop('A'); s.assertTrue(s.s.unfinished(p).exists())          # as after a restart: the picture is on disk, nobody waits for it
            s.s.resume(p); s.assertIn('A', s.s.jobs); go.set()
            for _ in range(100):
                if 'A' not in s.s.jobs: break
                threading.Event().wait(.1)
        s.assertEqual(p.run['state'], 'waiting'); s.assertFalse(s.s.unfinished(p).exists()); p.run['state'] = 'rendering'; s.s.resume(p); s.assertEqual(p.run['state'], 'failed'); p.run['state'] = 'empty'; p.run['error'] = None
    @unittest.skipUnless(shutil.which(os.environ.get('CHROMIUM', 'chromium')), 'no browser')
    def test_browser_type_has_no_grays(s):
        with tempfile.TemporaryDirectory() as t:
            pathlib.Path(t, 'p.html').write_text('<body style="margin:9px;font:15px serif">' + 'The river crested at 31 feet on Sunday. ' * 40)
            for zoom in (1, 1.5): a = np.asarray(s.s.shoot(f'file://{t}/p.html', 600, 400, zoom)); s.assertEqual(a.shape, (400, 600, 3)); s.assertGreater((a == 0).sum(), 3000); s.assertTrue(((a == 0) | (a == 255)).all())
    def test_refusals(s):
        s.assertEqual(s.call('/api/source', b'junk')[0], 400); s.assertEqual(s.call('/api/find', b'', Origin='http://evil.example')[0], 403); s.assertEqual(s.call('/api/find', b'', Host='evil.example')[0], 403)
        s.assertEqual(s.call('/api/source?url=file:///etc/passwd', b'')[0], 400); s.assertEqual(s.call('/api/send?source=x&to=A', b'')[0], 400); s.assertEqual(s.call('/api/panel/A', b'{"every":5}')[0], 400); s.assertEqual(s.call('/c/../../etc/passwd.png')[0], 404)
    def test_settings(s): c, v = s.call('/api/panel/A', b'{"name":"Hall","mode":"deep","every":8,"at":"06:30"}'); s.assertEqual((c, v['name'], v['every'], v['apply']), (200, 'Hall', 8, ['mode', 'push'])); s.assertNotIn('pin', v)
if __name__ == '__main__': unittest.main()
