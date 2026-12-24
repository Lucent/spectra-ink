#!/usr/bin/env python3
"""Samsung EMDX control over Secure MDC (TCP 1515). PIN = SAMSUNG_EINK in .env.
python -m spectra_ink.mdc HOST status | awake
(awake = never auto-sleep, network standby on, no sleep after updates)
One session at a time; exactly one PIN attempt per run (the panel locks after 5 wrong ones)."""
import json, os, pathlib, re, socket, ssl, sys, time

NAMES = {'player': {1: 'custom_app', 3: 'usb', 4: 'mobile', 5: 'vxt'}, 'mode': {0x24: 'vivid', 0x25: 'text', 0x22: 'custom'}}
SLEEP = {0: 'never', 6: '5 min', 7: '10 min', 8: '20 min', 9: '30 min', 10: '60 min'}

def pin():
    if re.fullmatch(r'\d{6}', p := os.environ.get('SAMSUNG_EINK', '')): return p
    m = re.search(r'^SAMSUNG_EINK=["\']?(\d{6})["\']?\s*$', (pathlib.Path(__file__).resolve().parent.parent / '.env').read_text(), re.M)
    return m[1] if m else sys.exit('SAMSUNG_EINK is not a 6-digit PIN')

class MDC:
    def __init__(self, host):
        s = socket.create_connection((host, 1515), 6)
        if b'MDCSTART<<TLS>>' not in self._until(s): sys.exit('unexpected banner')
        c = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        c.check_hostname, c.verify_mode = False, ssl.CERT_NONE   # self-signed on the panel
        c.set_ciphers('DEFAULT:@SECLEVEL=0')
        self.s = c.wrap_socket(s); self.s.settimeout(8)
        self.s.sendall(pin().encode())
        r = self._until(self.s)
        if b'PASS' not in r: sys.exit(f'login refused: {r!r} - do not retry blindly')
    @staticmethod
    def _until(s):
        b = b''
        while b'>>' not in b:
            d = s.recv(1)
            if not d: sys.exit(f'closed by panel after {b!r}')
            b += d
        return b
    def _n(self, n):
        b = b''
        while len(b) < n:
            d = self.s.recv(n - len(b))
            if not d: raise OSError('closed by panel')
            b += d
        return b
    def cmd(self, c, *data):
        time.sleep(.35)
        body = bytes([c, 0, len(data), *data])
        self.s.sendall(b'\xaa' + body + bytes([sum(body) & 255]))
        while True:
            h = self._n(4); p = self._n(h[3] + 1)
            if h[:2] != b'\xaa\xff' or (sum(h[1:]) + sum(p[:-1])) & 255 != p[-1]: raise OSError('bad frame')
            if p[1] != c: continue
            if p[0] != 0x41: raise ValueError('NAK ' + p[2:-1].hex())
            return p[2:-1]

txt = lambda p: p.split(b'\0')[0].decode(errors='replace').strip()
STATUS = {
    'name': (0x67, (), txt), 'serial': (0x0B, (), txt), 'firmware': (0x0E, (), txt), 'model': (0x8A, (), txt),
    'battery': (0x1B, (0x73,), lambda p: f'{p[4]}% charging={p[1] == 1} source={ {0: "battery", 1: "ac", 2: "usb", 3: "wireless"}.get(p[6]) if len(p) > 6 else "?"}'),
    'network_standby': (0xB5, (), lambda p: p[0] == 1),
    'auto_sleep': (0xC6, (0x81,), lambda p: f'{p[2] << 8 | p[3]} min' if p[1] == 0xF0 else SLEEP.get(p[1], p.hex())),
    'sleep_after_update': (0xC7, (0x53,), lambda p: p[1:3] == b'\1\1'),
    'player': (0xC7, (0x81,), lambda p: NAMES['player'].get(p[1], p.hex())),
    'portrait': (0xC8, (0x81,), lambda p: p[1] == 1),
    'picture_mode': (0x71, (), lambda p: NAMES['mode'].get(p[0], p.hex())),
    'daily_cleaning': (0x1B, (0xB0,), lambda p: '%02d:%02d' % tuple(p[p.index(0x81) + 2:][:2])),
}
def status(m):
    for k, (c, d, f) in STATUS.items():
        try: v = f(m.cmd(c, *d))
        except (ValueError, IndexError) as e: v = f'n/a ({e})'
        print(f'  {k:19}{v}', flush=True)

def manifest(url, fid, size):
    return json.dumps({'schedule': [{'start_date': '1970-01-01', 'stop_date': '2999-12-31', 'start_time': '00:00:00', 'contents': [{
        'image_url': url, 'file_id': fid, 'file_path': f'/home/owner/content/Downloads/vxtplayer/epaper/mobile/contents/{fid}/{fid}.png',
        'duration': 91326, 'file_size': str(size), 'file_name': fid + '.png'}]}], 'name': 'emdx', 'version': 1, 'create_time': time.strftime('%Y-%m-%d %H:%M:%S'),
        'id': fid, 'program_id': 'com.samsung.ios.ePaper', 'content_type': 'ImageContent', 'deploy_type': 'MOBILE'}).replace('/', '\\/').encode()

if __name__ == '__main__':
    if len(sys.argv) != 3 or sys.argv[2] not in ('status', 'awake'): sys.exit(__doc__)
    m = MDC(sys.argv[1]); print('logged in'); status(m)
    if sys.argv[2] == 'awake':
        for label, c in (('standby on', (0xB5, 1)), ('auto-sleep never', (0xC6, 0x81, 0)), ('no sleep after update', (0xC7, 0x53, 1, 0))):
            try: m.cmd(*c); print('set', label)
            except ValueError as e: print('REFUSED', label, e)
        print('now:'); status(m)
