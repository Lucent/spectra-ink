"""Samsung EMDX control over Secure MDC (TCP 1515).  python -m spectra_ink.mdc HOST status     PIN = SAMSUNG_EINK, from the environment or .env.
One session at a time; exactly one PIN attempt per connection (the panel locks after 5 wrong ones)."""
import json, os, pathlib, re, socket, ssl, sys, time

class Error(Exception): pass
class PinRefused(Error): pass
class Refused(Error): pass          # the panel said no to one command; the session goes on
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
    def _ask(self, c, data, large=False):
        time.sleep(.35); n = 5 if large else 4
        body = bytes([c, 0]) + len(data).to_bytes(n - 3, 'big') + data
        self.s.sendall(b'\xaa' + body + bytes([sum(body) & 255]))
        while True:
            h = self._n(n); p = self._n(int.from_bytes(h[3:], 'big') + 1)
            if h[:2] != b'\xaa\xff' or (sum(h[1:]) + sum(p[:-1])) & 255 != p[-1]: raise Error('bad frame')
            if p[1] != c: continue
            if p[0] != 0x41: raise Refused('refused ' + p[2:-1].hex())
            return p[2:-1]
    def cmd(self, c, *data): return self._ask(c, bytes(data))
    def factory(self, item, choices=False):
        """One value (or its choices) from the hidden factory menu, as text. A 1 in the second field only reads; a 2 sets or runs an item, and the menu holds Factory Reset.
        Item 0 with choices=True lists the menu."""
        return self._ask(0xD2, b'\x10%d:1:%d:0' % (item, 2 if choices else 1), True)[1:].decode(errors='replace').split(':', 3)[3].strip()
    def option(self, key, value=None):
        """Read an option, or set it and read it back."""
        o = OPTIONS[key]
        if value is not None: self.cmd(*o['set'](value))
        return o['get'](self.cmd(*o['ask']))
    def options(self):
        out = {}
        for k in OPTIONS:
            try: out[k] = self.option(k)
            except (Refused, IndexError, ValueError): pass
        return out
    def set_clock(self, t): self.cmd(0xA7, t.day, t.hour % 12 or 12, t.minute, t.month, t.year >> 8, t.year & 255, int(t.hour < 12))
    def inspect(self):
        """Ask everything that is known to be a plain question. Rows of [group, name, sent, reply, meaning]."""
        rows = []
        def row(group, name, q, f):
            sent = bytes(q).hex(' ')
            try: r = self.cmd(*q)
            except Refused as e: return rows.append([group, name, sent, str(e), 'Not supported'])
            try: v = f(r)
            except (IndexError, ValueError, TypeError): v = None
            rows.append([group, name, sent, r.hex(' '), '' if v is None else str(v)])
        for k, (c, d, f) in STATUS.items(): row('Status', k.replace('_', ' '), (c, *d), f)
        for k, o in OPTIONS.items(): row('Options', o['label'], o['ask'], o['get'])
        for name, q, f in ASIDES: row('Other', name, q, f)
        r = self._ask(0xD2, b'\0', True)[1:]; i = 0
        while i + 3 <= len(r) and 0x80 <= r[i] < 0xC0:
            n = r[i + 2]; v = r[i + 3:i + 3 + n].decode(errors='replace').strip('\0'); rows.append(['Identity', IDS.get(r[i + 1], r[i:i + 2].hex()), 'd2 00', r[i:i + 3 + n].hex(' '), v]); i += 3 + n
        f = self.factory(0, True).split(":")
        for num, name, kind in zip(f[::3], f[1::3], f[2::3]):
            if not num.isdigit(): continue
            if kind == '2': rows.append(['Factory menu', name, '', '', 'Runs an action, so it is never asked']); continue
            try: v = self.factory(int(num)); more = self.factory(int(num), True).replace(':', ', ') if kind == '3' else ''
            except (Refused, IndexError) as e: v, more = str(e), ''
            rows.append(['Factory menu', name, f'd2 10 "{num}:1:1:0"', v, f'Choices: {more}' if more else ''])
        return rows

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
FACTORY = {'refreshes': 21, 'gauge': 32, 'watchdog': 20}          # screen refreshes ever; the battery's own charge gauge (the menu calls it SOH, and item 31 'cycle count' reads the same; the level shown is 1.08 x it, capped at 100); watchdog resets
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
yes = lambda p: p[0] == 1
def pick(d): return dict(kind='choice', choices=[[k, v] for k, v in d.items()])
def span(a, b): return dict(kind='range', min=a, max=b)
PLAYERS = {'mobile': 4, 'usb': 3, 'custom_app': 1, 'vxt': 5}; PICTURES = {'vivid': 0x24, 'text': 0x25, 'custom': 0x22}; COLORS = ['white', 'black', 'red', 'green', 'blue', 'yellow']
back = lambda d, v: next(k for k, x in d.items() if x == v)
def name(v):
    b = str(v).strip().encode()
    if not 1 <= len(b) <= 64: raise ValueError('the name must be 1 to 64 bytes')
    return b
OPTIONS = {          # settings Samsung's app has, beyond the sleep mode's three (network standby, auto sleep, sleep after update) and the cleaning time
    'picture_mode': dict(label='Picture mode', ask=(0x71,), get=lambda p: back(PICTURES, p[0]), set=lambda v: (0x71, PICTURES[v]), **pick({'vivid': 'Vivid', 'text': 'Text', 'custom': 'Custom'}), help='Our pictures are made for Vivid. The four sliders below only count in Custom.'),
    'brightness': dict(label='Brightness', ask=(0x21, 0x4F), get=lambda p: p[1] - 256 * (p[1] > 127), set=lambda v: (0x21, 0x4F, v & 255), **span(-5, 5)),
    'contrast': dict(label='Contrast', ask=(0x24,), get=lambda p: p[0], set=lambda v: (0x24, v), **span(0, 50)),
    'color': dict(label='Color', ask=(0x27,), get=lambda p: p[0], set=lambda v: (0x27, v), **span(0, 50)),
    'gamma': dict(label='Gamma', ask=(0x96,), get=lambda p: 16 - p[0] if p[0] > 16 else p[0], set=lambda v: (0x96, 16 - v if v < 0 else v), **span(-3, 3)),
    'background': dict(label='Background color', ask=(0x21, 0x90), get=lambda p: COLORS[p[2]], set=lambda v: (0x21, 0x90, 0, COLORS.index(v)), **pick({c: c.title() for c in COLORS}), help='Shown around a picture that does not fill the screen. Ours always do.'),
    'orientation': dict(label='Orientation', ask=(0xC8, 0x81), get=lambda p: 'portrait' if p[1] == 1 else 'landscape', set=lambda v: (0xC8, 0x81, int(v == 'portrait')), **pick({'portrait': 'Portrait', 'landscape': 'Landscape'}), help='For the panel\'s own menus. Our pictures arrive already turned.'),
    'player': dict(label='Content source', ask=(0xC7, 0x81), get=lambda p: back(PLAYERS, p[1]), set=lambda v: (0xC7, 0x81, PLAYERS[v]), **pick({'mobile': 'Phone (what this server uses)', 'usb': 'USB', 'custom_app': 'Custom app', 'vxt': 'Samsung VXT'}), help='On anything but Phone, pictures sent from here do not show.'),
    'button_lock': dict(label='Lock the buttons', ask=(0x5F,), get=yes, set=lambda v: (0x5F, int(v)), kind='switch', help='Not allowed in deep sleep, where the power button is the only way to wake it.'),
    'usb_lock': dict(label='Lock the USB port', ask=(0x1B, 0x75), get=lambda p: p[2] == 1, set=lambda v: (0x1B, 0x75, 0, int(v)), kind='switch', help='Whether a locked port still charges is unknown.'),
    'device_name': dict(label='Name on the network', ask=(0x67,), get=txt, set=lambda v: (0x67, *name(v)), kind='text'),
}
def valid(key, v):
    o = OPTIONS.get(key)
    if not o: raise ValueError(f'unknown option {key}')
    if o['kind'] == 'choice' and v in [c[0] for c in o['choices']] or o['kind'] == 'switch' and isinstance(v, bool): return v
    if o['kind'] == 'range' and type(v) is int and o['min'] <= v <= o['max']: return v
    if o['kind'] == 'text': return name(v).decode()
    raise ValueError(f"{o['label']}: {v!r} is not allowed")
OPTION_FORM = {k: {x: y for x, y in o.items() if x in ('label', 'kind', 'choices', 'min', 'max', 'help')} for k, o in OPTIONS.items()}
ASIDES = [('Model code', (0x10,), lambda p: None), ('Low-power Wi-Fi', (0xCB,), lambda p: 'yes' if p[1] & 1 else 'no'), ('On timer', (0x25,), lambda p: 'off' if p[0] == 0 else None), ('PoE+', (0x1B, 0x71), lambda p: 'on' if p[-1] else 'off'),
    ('Network in use', (0x1B, 0x8C), lambda p: 'Wi-Fi' if p[-1] else 'wired'), ('Setup finished', (0x1B, 0xB1), lambda p: 'yes' if p[-1] else 'no'), ('Power state', (0x11,), lambda p: p[0]), ('Fault status', (0x0D,), lambda p: None), ('Hours on', (0x83,), lambda p: int.from_bytes(p, 'big') / 6), ('Model name', (0x8A,), txt)]
IDS = {0: 'Model', 1: 'Serial number', 2: 'Firmware', 3: 'Status code', 4: 'Standby controller firmware', 5: 'Wired MAC', 6: 'Wi-Fi MAC', 7: 'Bluetooth MAC', 8: 'Unique ID', 9: 'Unique device ID'}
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
