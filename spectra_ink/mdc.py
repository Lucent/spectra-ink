"""Samsung EMDX control over Secure MDC (TCP 1515).  python -m spectra_ink.mdc HOST status     PIN = SAMSUNG_EINK, from the environment or .env.
One session at a time; exactly one PIN attempt per connection (the panel locks after 5 wrong ones)."""
import json, os, pathlib, re, socket, ssl, sys, time

class Error(Exception): pass
class PinRefused(Error): pass
SLEEP = {0: 0, 6: 5, 7: 10, 8: 20, 9: 30, 10: 60}            # code -> minutes, 0 = never
SOURCE = {0: 'battery', 1: 'ac', 2: 'usb', 3: 'wireless'}

def pin():
    if re.fullmatch(r'\d{6}', p := os.environ.get('SAMSUNG_EINK', '')): return p
    f = pathlib.Path(__file__).resolve().parent.parent / '.env'; m = f.exists() and re.search(r'^SAMSUNG_EINK=["\']?(\d{6})', f.read_text(), re.M)
    if not m: raise Error('SAMSUNG_EINK is not set to a 6-digit PIN')
    return m[1]
def probe(host, port=1515, timeout=6):          # the router takes 3 s to report a missing display; a shorter wait reads as 'asleep'
    """'online' answers; 'asleep' is on Wi-Fi but silent; 'off' is not on the network. Sends nothing, so it costs no PIN attempt."""
    try: socket.create_connection((host, port), timeout).close(); return 'online'
    except (TimeoutError, ConnectionRefusedError): return 'asleep'
    except OSError: return 'off'
def wake(host, mac):
    """Wake-on-LAN straight to the panel's address: works in light sleep only."""
    p = b'\xff' * 6 + bytes.fromhex(mac.replace(':', '')) * 16
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        for _ in range(3): s.sendto(p, (host, 9)); time.sleep(.1)

class MDC:
    def __init__(self, host, code=None, port=1515):
        code = code or pin(); s = socket.create_connection((host, port), 6)
        try:
            if b'MDCSTART<<TLS>>' not in self._until(s): raise Error('not a Samsung display')
            c = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
            c.check_hostname, c.verify_mode = False, ssl.CERT_NONE   # self-signed on the panel
            c.set_ciphers('DEFAULT:@SECLEVEL=0')
            self.s = s = c.wrap_socket(s); s.settimeout(8); s.sendall(code.encode()); r = self._until(s)
            if b'FAIL' in r: raise PinRefused('PIN refused' + (', and the display has locked PIN entry' if b'0x02' in r else ''))
            if b'PASS' not in r: raise Error(f'unexpected login answer {r!r}')
        except BaseException: s.close(); raise
    def __enter__(self): return self
    def __exit__(self, *a): self.s.close()
    @staticmethod
    def _until(s):
        b = b''
        while b'>>' not in b:
            d = s.recv(1)
            if not d: raise Error(f'closed by the display after {b!r}')
            b += d
        return b
    def _n(self, n):
        b = b''
        while len(b) < n:
            d = self.s.recv(n - len(b))
            if not d: raise Error('closed by the display')
            b += d
        return b
    def cmd(self, c, *data):
        time.sleep(.35)
        body = bytes([c, 0, len(data), *data])
        self.s.sendall(b'\xaa' + body + bytes([sum(body) & 255]))
        while True:
            h = self._n(4); p = self._n(h[3] + 1)
            if h[:2] != b'\xaa\xff' or (sum(h[1:]) + sum(p[:-1])) & 255 != p[-1]: raise Error('bad frame')
            if p[1] != c: continue
            if p[0] != 0x41: raise Error('refused ' + p[2:-1].hex())
            return p[2:-1]

    def factory(self, item):
        """One value from the hidden factory menu, as text. `item:1:1:0` only reads; a 2 in the second field sets or runs an item, and the menu holds Factory Reset."""
        time.sleep(.35); q = b'\x10%d:1:1:0' % item; body = b'\xd2\0' + len(q).to_bytes(2, 'big') + q; self.s.sendall(b'\xaa' + body + bytes([sum(body) & 255]))
        while True:
            h = self._n(5); p = self._n(int.from_bytes(h[3:], 'big') + 1)
            if h[:2] != b'\xaa\xff' or (sum(h[1:]) + sum(p[:-1])) & 255 != p[-1]: raise Error('bad frame')
            if p[1] != 0xD2: continue
            if p[0] != 0x41: raise Error('refused ' + p[2:-1].hex())
            return p[3:-1].decode(errors='replace').split(':', 3)[3].strip()

    def show(self, url): u = url.encode(); self.cmd(0xC7, 0x53, 0x80, len(u), *u)
    def sleep(self): self.cmd(0xB5, 0); self.cmd(0x11, 0)              # deep sleep now; its playlist still runs
    def redraw(self): self.cmd(0x1B, 0xB0, 0, 0)                      # full refresh, clears ghosting
    def set_mode(self, mode):
        """awake: never sleeps. light: sleeps after 10 min, Wake-on-LAN works. deep: off Wi-Fi between playlist changes."""
        self.cmd(0xB5, int(mode != 'deep')); self.cmd(0xC6, 0x81, {'awake': 0, 'light': 7, 'deep': 6}[mode]); self.cmd(0xC7, 0x53, 1, int(mode == 'deep'))
        got = self.status(); want = (mode != 'deep', {'awake': 0, 'light': 10, 'deep': 5}[mode], mode == 'deep')
        if (got.get('standby'), got.get('auto_sleep'), got.get('sleep_after_update')) != want: raise Error(f'the display did not keep the {mode} setting')
    def set_cleaning(self, hhmm): h, m = map(int, hhmm.split(':')); self.cmd(0x1B, 0xB0, 0x80, 2, h, m)
    def status(self):
        o = {}
        for k, (c, d, f) in STATUS.items():
            try: o[k] = f(self.cmd(c, *d))
            except (Error, IndexError, ValueError, TypeError): pass          # a field this model or state doesn't answer
        for k, i in FACTORY.items():
            try: o[k] = int(self.factory(i))
            except (Error, IndexError, ValueError): pass
        return o

txt = lambda p: p.split(b'\0')[0].decode(errors='replace').strip()
def clock(p):
    """[day, hour 1-12, minute, month, year hi, year lo, 1 = AM] -> 'YYYY-MM-DD HH:MM'"""
    return '%04d-%02d-%02d %02d:%02d' % (p[4] << 8 | p[5], p[3], p[0], p[1] % 12 + (0 if p[6] == 1 else 12), p[2])
FACTORY = {'refreshes': 21, 'cycles': 31, 'soh': 32, 'watchdog': 20}          # screen refreshes ever; the panel's own battery cycle and health figures, not yet trusted; watchdog resets
STATUS = {
    'serial': (0x0B, (), txt), 'firmware': (0x0E, (), txt),
    'battery': (0x1B, (0x73,), lambda p: p[4]),
    'source': (0x1B, (0x73,), lambda p: SOURCE.get(p[6])),       # the panel's own "charging" flag reads False while charging: ignored
    'battery_ok': (0x1B, (0x73,), lambda p: p[2:4] == b'\1\1'),       # present and healthy
    'battery_raw': (0x1B, (0x73,), lambda p: p.hex()),       # 73, charging, present, healthy, %, unknown, source
    'clock': (0xA7, (), clock),
    'mac': (0x1B, (0x81,), lambda p: ':'.join(re.findall('..', re.search(r'[0-9a-f]{12}', p[1:].decode(errors='replace').lower().replace(':', ''))[0]))),
    'standby': (0xB5, (), lambda p: p[0] == 1),
    'auto_sleep': (0xC6, (0x81,), lambda p: p[2] << 8 | p[3] if p[1] == 0xF0 else SLEEP.get(p[1])),
    'sleep_after_update': (0xC7, (0x53,), lambda p: p[1:3] == b'\1\1'),
    'player': (0xC7, (0x81,), lambda p: {1: 'custom_app', 3: 'usb', 4: 'mobile', 5: 'vxt'}.get(p[1])),
    'cleaning': (0x1B, (0xB0,), lambda p: '%02d:%02d' % tuple(p[p.index(0x81) + 2:][:2])),
}
def manifest(items, mid):
    """items = [(url, file id, bytes, seconds or None)]. Several items play as a loop, each for its own time, counted from the push."""
    c = [{'image_url': u, 'file_id': f, 'file_path': f'/home/owner/content/Downloads/vxtplayer/epaper/mobile/contents/{f}/{f}.png',
          'duration': 91326 if t is None else int(t * 1000), 'file_size': str(n), 'file_name': f + '.png'} for u, f, n, t in items]
    return json.dumps({'schedule': [{'start_date': '1970-01-01', 'stop_date': '2999-12-31', 'start_time': '00:00:00', 'contents': c}], 'name': 'emdx', 'version': 1,
        'create_time': time.strftime('%Y-%m-%d %H:%M:%S'), 'id': mid, 'program_id': 'com.samsung.ios.ePaper',
        'content_type': 'ImageContent' if len(c) == 1 else 'PlaylistContent', 'deploy_type': 'MOBILE'}).replace('/', '\\/').encode()

if __name__ == '__main__':
    if len(sys.argv) != 3 or sys.argv[2] != 'status': sys.exit(__doc__)
    with MDC(sys.argv[1]) as m:
        for k, v in m.status().items(): print(f'  {k:19}{v}')
