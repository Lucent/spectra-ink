import json, os, sys, unittest, numpy as np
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
    def test_manifest(s): m = json.loads(mdc.manifest('http://h/x.png', 'ID', 7)); c = m['schedule'][0]['contents'][0]; s.assertEqual((c['image_url'], c['file_size']), ('http://h/x.png', '7'))
class Server(unittest.TestCase):
    def test_landscape_turns(s):
        with mock.patch.dict(os.environ, BASE_URL='http://h', PANELS='{"A":"192.0.2.1"}'): from spectra_ink import server
        im = Image.new('RGB', (2560, 1440), 'white'); im.paste((255, 0, 0), (0, 0, 100, 100)); s.assertEqual(server.shape(im, {}).shape, (2560, 1440, 3))
        s.assertEqual(tuple(server.shape(im, {'landscape': '1'})[5, -5]), (255, 0, 0)); s.assertEqual(tuple(server.shape(im, {'landscape': '2'})[-5, 5]), (255, 0, 0))
if __name__ == '__main__': unittest.main()
