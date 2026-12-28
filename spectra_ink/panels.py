"""The displays: what each should show, how it sleeps, when it wakes, and how long its battery will last.

A panel takes no "wake at 6:00" command. In deep sleep it plays a picture playlist by itself and comes online for a minute or so after each change, so timed
wakes are a playlist of the same picture whose durations end at the wanted times. A fresh playlist goes out at every wake: a panel left alone after one gets
stuck before the next (docs/panel.md)."""
import datetime as dt, json, pathlib, threading, time, uuid
from . import mdc
QUIET = 900; LINGER = 1500; RETRY = 1800        # s: hands off before a wake (panel cleaning runs then); longest a panel may stay on Wi-Fi after one
MODES = ('awake', 'light', 'deep'); EVERY = (1, 2, 3, 4, 6, 8, 12, 24)
CFG = dict(name='', host=None, mac=None, serial=None, pin=None, mode='awake', every=24, at='06:00', cleaning='05:50', turn=0, repeat=None)
RUN = dict(current=None, pending=None, push=None, held=None, state='empty', since=None, error=None, link=None, seen=None, status={}, status_at=0, next_wake=None, apply=[], tries=0, pushed_at=0, missed=None, up=None, stuck=None, slept=0, pin_refused=False, options={}, want={})

def clock(s):
    h, m = map(int, s.split(':'))
    if not (0 <= h < 24 and 0 <= m < 60): raise ValueError('time must be HH:MM')
    return h * 60 + m
def clear(at, cleaning):
    """A wake works 10 minutes or more after the daily panel cleaning, or 15 or more before it."""
    return 10 <= (at - cleaning) % 1440 <= 1425
def wakes(now, every, at, cleaning, n=4):
    """The next n wake times (epoch). Slots repeat every `every` hours through `at`; any too near the daily panel cleaning, or under 5 min away, is skipped."""
    a, c = clock(at), clock(cleaning); day = dt.datetime.fromtimestamp(now).replace(hour=0, minute=0, second=0, microsecond=0); out = []
    for d in range(-1, 2 * n + 2):
        for k in range(24 // every):
            m = (a + k * every * 60) % 1440; t = day + dt.timedelta(days=d); t = t.replace(hour=m // 60, minute=m % 60).timestamp()
            if t >= now + 300 and (clear(m, c) or every == 24): out.append(t)
    return sorted(set(out))[:n]
def drain(samples, mode, every, now=None):
    """Battery outlook from (time, percent, source, mode) samples: measured once the level has dropped 2 points over 2 hours, else a published figure if one fits."""
    if not samples: return {'kind': 'unknown'}
    if samples[-1][2] != 'battery': return {'kind': 'power'}
    run = [samples[-1]]
    for s in reversed(samples[:-1]):
        if s[2] != 'battery' or s[3] != samples[-1][3] or s[1] < run[-1][1]: break
        run.append(s)
    run.reverse(); pct = run[-1][1]; hours = (run[-1][0] - run[0][0]) / 3600; drop = run[0][1] - pct; end = lambda r: run[-1][0] + pct / r * 3600
    if run[-1][3] == mode and hours >= 2 and drop >= 2:
        mt = sum(s[0] for s in run) / len(run); mp = sum(s[1] for s in run) / len(run)
        r = -3600 * sum((s[0] - mt) * (s[1] - mp) for s in run) / sum((s[0] - mt) ** 2 for s in run)
        if r > 0: return {'kind': 'measured', 'per_day': r * 24, 'empty': end(r), 'soonest': end((drop + 1) / hours), 'latest': end((drop - 1) / hours), 'hours': hours}
    r = {'light': 1.5, 'deep': 1.6 / every}.get(mode)       # % an hour, other owners' measurements: Wi-Fi left up; 1.6 % a wake
    return {'kind': 'typical', 'per_day': r * 24, 'empty': end(r)} if r else {'kind': 'learning'}

def story(events, samples):
    """What the battery chart draws. points = [time, percent, on power, gauge]; links = [time, state]; marks = [time, what]; spells = runs on battery or on power.
    A run on battery lasts until power is first seen, so charge lost while nobody could ask still counts."""
    reads = [e for e in events if e['what'] == 'reading' and e.get('battery') is not None]; t0 = reads[0]['t'] if reads else 9e99
    points = [[t, b, src != 'battery', None] for t, b, src, _ in samples if t < t0] + [[e['t'], e['battery'], e.get('source') != 'battery', e.get('gauge', e.get('soh'))] for e in reads]
    fresh = {e['t']: e.get('refreshes') for e in reads}; spells = []
    for p in points:
        if not spells or spells[-1]['power'] != p[2]:
            if spells and not spells[-1]['power']: spells[-1].update(end=p[0], to=p[1], shown=fresh.get(p[0], spells[-1]['shown']))
            spells.append(dict(power=p[2], start=p[0], frm=p[1], shown0=fresh.get(p[0])))
        spells[-1].update(end=p[0], to=p[1], shown=fresh.get(p[0]))
    out = []
    for i, x in enumerate(spells):
        h = (x['end'] - x['start']) / 3600; a, b = x.pop('shown0'), x.pop('shown'); full = next((p[0] for p in points if x['power'] and x['start'] <= p[0] <= x['end'] and p[1] >= 100), None)
        out.append({**x, 'now': i == len(spells) - 1, 'full': full, 'per_hour': (x['to'] - x['frm']) / ((full or x['end']) - x['start']) * 3600 if h >= .15 and (full or x['end']) > x['start'] else None, 'refreshes': b - a if None not in (a, b) else None})
    return {'points': points, 'links': [[e['t'], e['value']] for e in events if e['what'] == 'link'], 'marks': [[e['t'], e['what'], e.get('value') or ''] for e in events if e['what'] not in ('reading', 'link', 'fetched')], 'spells': out}

class Panel:
    def __init__(s, pid, cfg, fleet):
        s.id, s.fleet, s.lock = pid, fleet, threading.RLock(); s.cfg = {**CFG, 'name': pid, **{k: v for k, v in cfg.items() if k in CFG}}; s.run = {**RUN, 'status': {}, 'apply': [], 'options': {}, 'want': {}, **{k: v for k, v in cfg.get('run', {}).items() if k in RUN}}
        s.samples = []; s.next_probe = 0; s.last_wol = 0; s.log = fleet.data / f'battery-{pid}.jsonl'; s.diary = fleet.data / f'events-{pid}.jsonl'; s.facts = fleet.data / f'facts-{pid}.json'; s.told = {}; s.settle = None; s.nudged = 0
        if s.log.exists(): s.samples = [json.loads(l) for l in s.log.read_text().splitlines() if l.strip()]
    def note(s, now, what, **x):
        """Append to the display's log: every contact, loss of contact and reading, so a gap in the battery history can be explained later."""
        with s.lock, s.diary.open('a') as f: f.write(json.dumps({'t': round(now), 'what': what, **x}) + '\n')
    def note_change(s, now, what, value):
        """The same, only when it differs from last time."""
        if s.told.get(what, 0) != value:
            s.told[what] = value
            if value is not None: s.note(now, what, value=value)
    def events(s, n=3000): return [json.loads(l) for l in s.diary.read_text().splitlines()[-n:] if l.strip()] if s.diary.exists() else []
    def set(s, **kw):
        """Change settings. What the panel itself must hear waits in run['apply'] until it is next reachable."""
        with s.lock:
            new = {**s.cfg, **{k: v for k, v in kw.items() if k in CFG}}
            if new['mode'] not in MODES: raise ValueError('unknown mode')
            if new['every'] not in EVERY: raise ValueError(f'wake interval must be one of {EVERY} hours')
            clock(new['at']); clock(new['cleaning'])
            if new['turn'] not in (0, 90, 180, 270): raise ValueError('bad orientation')
            if new['mode'] == 'deep' and not clear(clock(new['at']), clock(new['cleaning'])): raise ValueError('put the panel cleaning 10 minutes or more before the first wake, or 15 or more after it')
            if new['mode'] == 'deep' and (s.run['want'].get('button_lock') or s.run['options'].get('button_lock') and 'button_lock' not in s.run['want']): raise ValueError('Unlock the buttons first: in deep sleep the power button is the only way to wake the display between wakes.')
            ch = {k for k in new if new[k] != s.cfg[k]}; was = s.cfg['mode']; s.cfg = new; todo = set(s.run['apply'])
            if 'mode' in ch: todo.add('mode')
            if 'cleaning' in ch: todo.add('cleaning')
            if ch & {'mode', 'every', 'at', 'cleaning'} and 'deep' in (new['mode'], was): todo.add('push')
            if ch & {'host', 'pin'}: s.run.update(pin_refused=False, error=None, link=None)
            s.run['apply'] = sorted(todo); s.next_probe = 0; s.fleet.save()
    def ask(s, action):
        if action not in ('check', 'redraw', 'inspect', 'clock', 'sleep'): raise ValueError('unknown action')
        with s.lock: s.run['apply'] = sorted({*s.run['apply'], action}); s.next_probe = 0
    def choose(s, new):
        """Queue changes to the panel's own options; they are sent at the next contact and read back."""
        new = {k: mdc.valid(k, v) for k, v in new.items()}
        with s.lock:
            if new.get('button_lock') and s.cfg['mode'] == 'deep': raise ValueError('The buttons stay unlocked in deep sleep: the power button is the only way to wake the display between wakes.')
            s.run['want'] = {**s.run['want'], **new}; s.run['apply'] = sorted({*s.run['apply'], 'options'}); s.next_probe = 0; s.fleet.save()
    def show(s, fid):
        with s.lock: s.run.update(pending=fid, state='waiting', since=time.time(), error=None, tries=0); s.next_probe = 0; s.fleet.save()
    def fetched(s, ip, got):
        """The panel downloaded a picture, or the manifest of one it already holds: it caches by file id and won't ask for the file again."""
        with s.lock:
            if ip != s.cfg['host']: return
            s.note(time.time(), 'fetched', file=got)
            if got == s.run['current']: s.run['held'] = got
            if s.run['state'] == 'sent' and s.run['held'] == s.run['current'] and got in (s.run['current'], s.run['push']): s.run.update(state='shown', since=time.time(), error=None); s.fleet.save()
    def step(s, now=None):
        """One look at the panel. Called every few seconds from its own thread."""
        now = now or time.time(); r, c = s.run, s.cfg
        if not c['host'] or r['pin_refused'] or now < s.next_probe: return
        due = c['mode'] == 'deep' and r['next_wake'] and now >= r['next_wake']; retry = r['state'] == 'sent' and now - r['pushed_at'] > 180 and r['tries'] < 3
        link = s.fleet.probe(c['host']); came = link == 'online' and r['link'] not in ('online', None); r['link'] = link; s.note_change(now, 'link', link)
        if link == 'online': r['seen'] = now
        r['up'] = None if link == 'off' else r['up'] or now
        if link == 'off' or c['mode'] != 'deep': r['stuck'] = None
        if c['mode'] == 'deep' and r['next_wake'] and 0 < r['next_wake'] - now < QUIET: s.next_probe = now + 15; return
        linger = c['mode'] == 'deep' and r['up'] and r['status'].get('source') == 'battery' and now - max(r['up'], r['pushed_at']) > LINGER
        if linger: r['stuck'] = r['stuck'] or now
        nap = linger and now - r['slept'] > 1800
        if due and now > r['next_wake'] + 1200 and link != 'online': r['missed'] = r['next_wake']
        stale = now - r['status_at'] > {'awake': 600, 'light': 3600, 'deep': 1e12}[c['mode']]
        if came and c['mode'] != 'deep': s.settle = now + 120          # the first reading after a gap may be an old one, so read again
        if s.settle and now >= s.settle: stale = True
        want = r['pending'] or r['apply'] or due or retry or nap; s.next_probe = now + (5 if want else 15)
        if link != 'online':
            if link == 'asleep' and c['mode'] == 'awake' and c['mac'] and now - max(r['status_at'], s.nudged) > RETRY: s.nudged = now; s.note(now, 'wake signal'); s.fleet.wol(c['host'], c['mac'])          # it should be answering
            if link == 'asleep' and (nap or (r['pending'] or r['apply']) and r['status'].get('standby')) and c['mac'] and now - s.last_wol > 20: s.last_wol = now; s.fleet.wol(c['host'], c['mac'])
            return
        if not (want or stale or came): return
        try:
            with s.fleet.connect(c['host'], c['pin']) as m: s.talk(m, now, due, retry, nap)
            if r['state'] != 'failed': r['error'] = None
            s.note_change(now, 'problem', None)
        except mdc.PinRefused as e: r.update(pin_refused=True, error=str(e)); s.note_change(now, 'problem', str(e))
        except (mdc.Error, OSError) as e: r['error'] = str(e) or repr(e); s.next_probe = now + 15; s.note_change(now, 'problem', r['error'])
        s.fleet.save()
    def talk(s, m, now, due, retry, nap=False):
        r, c = s.run, s.cfg; st = m.status()
        if c['serial'] and st.get('serial') and st['serial'] != c['serial']: raise mdc.Error(f"a different display ({st['serial'][-4:]}) answers at this address")
        with s.lock:
            c['serial'] = c['serial'] or st.get('serial'); c['mac'] = c['mac'] or st.get('mac'); r['status'] = st; r['status_at'] = now; s.sample(now, st); todo = list(r['apply'])
            if s.settle and now >= s.settle: s.settle = None
        s.note(now, 'reading', mode=c['mode'], **{k: st.get(k) for k in ('battery', 'source', 'auto_sleep', 'standby', 'battery_ok', 'battery_raw', 'clock', 'refreshes', 'gauge', 'watchdog')})
        did = set()
        if 'mode' in todo: m.set_mode(c['mode']); did.add('mode')
        if 'cleaning' in todo: m.set_cleaning(c['cleaning']); did.add('cleaning')
        if 'options' in todo:
            with s.lock: want = dict(r['want'])
            for k, v in want.items():
                try: got = m.option(k, v)
                except mdc.Refused: got = None
                s.note(now, 'option', name=k, value=v) if got == v else s.note(now, 'problem', value=f"the display did not take {mdc.OPTIONS[k]['label']}: {v}")
                with s.lock:
                    if got is not None: r['options'][k] = got
                    if r['want'].get(k) == v: r['want'].pop(k)          # refused or not, once is enough
        if 'clock' in todo: m.set_clock(dt.datetime.now()); s.note(now, 'clock set'); did.add('clock')
        if did: r['status'] = m.status()
        if did & {'mode', 'cleaning'}: s.note(now, 'settings', mode=c['mode'], cleaning=c['cleaning'])
        if 'redraw' in todo: m.redraw(); did.add('redraw')
        if 'inspect' in todo or not r['options']: r['options'] = m.options()
        if 'inspect' in todo:
            rows = m.inspect(); old = {(x[0], x[1]): x[4] or x[3] for x in s.report().get('rows', [])}; s.facts.write_text(json.dumps({'t': now, 'rows': [[*x, old.get((x[0], x[1]))] for x in rows]})); did.add('inspect')
        with s.lock:
            fid = r['pending'] or r['current']; send = fid and (r['pending'] or due or retry or 'push' in todo)
        if send:
            w = wakes(now, c['every'], c['at'], c['cleaning']) if c['mode'] == 'deep' else []; url = s.fleet.publish(fid, now, w)
            with s.lock:         # noted before sending: the panel may fetch at once
                old = {k: r[k] for k in ('current', 'state', 'since', 'push', 'pushed_at', 'next_wake', 'tries', 'missed')}; new = r['pending'] == fid
                if new: r['pending'] = None
                r.update(current=fid, state='waiting' if r['pending'] else 'sent', since=now, push=url[-41:-5], pushed_at=now, next_wake=w[0] if w else None, tries=r['tries'] + 1 if retry else 0, missed=None)
            s.note(now, 'sent', file=fid, wakes=[round(t) for t in w])
            try: m.show(url)
            except BaseException:
                with s.lock:
                    r.update({**old, **({'state': 'waiting'} if new or r['pending'] else {})})
                    if new and not r['pending']: r['pending'] = fid
                raise
        with s.lock: r['apply'] = sorted(set(r['apply']) - did - {'check'} - (set() if r['want'] else {'options'}) - ({'push'} if send or not fid else set()))
        if 'sleep' in todo or nap and not send and st.get('source') == 'battery':
            with s.lock: r['apply'] = [a for a in r['apply'] if a != 'sleep']
            m.sleep(); r['slept'] = now; s.note(now, 'put to sleep')
    def report(s): return json.loads(s.facts.read_text()) if s.facts.exists() else {}
    def story(s): return story(s.events(100000), s.samples)
    def sample(s, now, st):
        if 'battery' not in st: return
        x = [int(now), st['battery'], st.get('source'), s.cfg['mode'] if 'mode' not in s.run['apply'] else 'changing']; l = s.samples
        if l and l[-1][1:] == x[1:] and now - l[-1][0] < 3500: return
        l.append(x)
        with s.log.open('a') as f: f.write(json.dumps(x) + '\n')
    def view(s, now=None):
        now = now or time.time()
        with s.lock:
            c = {k: v for k, v in s.cfg.items() if k != 'pin'}; r = {k: v for k, v in s.run.items() if k not in ('push', 'tries')}
            return {'id': s.id, **c, **r, 'has_picture': bool(r['current'] or r['pending']), 'outlook': drain(s.samples, c['mode'], c['every'], now)}

class Fleet:
    probe = staticmethod(mdc.probe); wol = staticmethod(mdc.wake); connect = staticmethod(mdc.MDC)
    def __init__(s, data, base, seed):
        s.data, s.base, s.file, s.mutex = pathlib.Path(data), base, pathlib.Path(data) / 'panels.json', threading.RLock(); s.panels = {}
        saved = json.loads(s.file.read_text()) if s.file.exists() else {}
        for pid, cfg in {**{k: v if isinstance(v, dict) else {'host': v} for k, v in seed.items()}, **saved}.items(): s.panels[pid] = Panel(pid, cfg, s)
    def save(s):
        with s.mutex: t = s.file.with_suffix('.tmp'); t.touch(0o600); t.write_text(json.dumps({p.id: {**p.cfg, 'run': p.run} for p in s.panels.values()}, indent=1)); t.replace(s.file)
    def publish(s, fid, now, w):
        """Write the manifest the panel will fetch; returns its address."""
        n = (s.data / f'{fid}.png').stat().st_size; mid = str(uuid.uuid4()).upper(); times = [b - a for a, b in zip([now, *w], w)] or [None]
        items = [(f'{s.base}/c/{fid}{f"~{i}" if i else ""}.png', fid if not i else str(uuid.uuid4()).upper(), n, t) for i, t in enumerate(times)]
        (s.data / f'{mid}.json').write_bytes(mdc.manifest(items, mid)); return f'{s.base}/c/{mid}.json'
    def in_use(s): return {f for p in s.panels.values() for f in (p.run['current'], p.run['pending']) if f}
    def adopt(s, host, pin=None):
        """Log in once to a display at `host` and file it under the entry with its serial or MAC, else a new entry."""
        with s.connect(host, pin) as m: st = m.status()
        with s.mutex:
            p = next((p for p in s.panels.values() if st.get('serial') and p.cfg['serial'] == st['serial'] or st.get('mac') and p.cfg['mac'] == st['mac']), None)
            if not p: pid = (st.get('serial') or uuid.uuid4().hex)[-4:]; p = s.panels[pid] = Panel(pid, {'name': f'Display {pid}'}, s); s.start(p)
        p.set(host=host, pin=pin)
        with p.lock: p.run['apply'] = sorted({*p.run['apply'], 'mode', 'cleaning', 'inspect'})          # it may still have other settings
        p.ask('check'); return p.id
    def start(s, p):
        def loop():
            while True:
                try: p.step()
                except Exception as e: p.run['error'] = repr(e); p.next_probe = time.time() + 30
                time.sleep(2)
        threading.Thread(target=loop, daemon=True).start()
