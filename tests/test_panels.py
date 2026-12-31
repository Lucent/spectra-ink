import datetime as dt, json, pathlib, tempfile, unittest
from spectra_ink import mdc
from spectra_ink.panels import Fleet, drain, story, wakes
T = dt.datetime(2026, 12, 24, 18, 30).timestamp(); H = 3600; hm = lambda t: dt.datetime.fromtimestamp(t).strftime('%d %H:%M')
class Fake:
    """Stands in for a panel; remembers what it was told."""
    link = 'online'; refuse = False
    def __init__(s): s.st = dict(serial='S1', mac='aa:bb:cc:dd:ee:ff', battery=80, source='battery', standby=True, auto_sleep=0, sleep_after_update=False); s.log = []; s.logins = 0; s.wols = 0
    def connect(s, host, pin):
        s.logins += 1
        if s.refuse: raise mdc.PinRefused('PIN refused')
        return s
    def __enter__(s): return s
    def __exit__(s, *a): pass
    def status(s): return dict(s.st)
    def set_mode(s, m): s.log.append(('mode', m)); s.st['standby'] = m != 'deep'
    def set_cleaning(s, t): s.log.append(('cleaning', t))
    def sleep(s): s.log.append(('sleep',)); s.link = 'off'
    def redraw(s): s.log.append(('redraw',))
    def options(s): return {'button_lock': False, 'contrast': 50}
    def option(s, k, v):
        if k == 'gamma': raise mdc.Refused('refused 01')
        s.log.append(('option', k, v)); return v
    def set_clock(s, t): s.log.append(('clock',))
    def inspect(s): s.log.append(('inspect',)); return [['Status', 'battery', '1b 73', '73', str(s.st['battery'])]]
    def show(s, url): s.log.append(('show', url))
class Panels(unittest.TestCase):
    def setUp(s):
        s.d = tempfile.TemporaryDirectory(); s.fake = Fake(); (pathlib.Path(s.d.name) / 'panels.json').write_text('{"A": {"host": "192.0.2.1"}, "B": {"mac": "11:22:33:44:55:66"}}'); s.f = Fleet(s.d.name, 'http://h'); s.wire(s.f); s.p = s.f.panels['A']
        for n in 'XY': (s.f.data / f'{n}.png').write_bytes(b'12345')
    def wire(s, f): f.probe = lambda h: s.fake.link; f.connect = s.fake.connect; f.wol = lambda h, m: setattr(s.fake, 'wols', s.fake.wols + 1)
    def tearDown(s): s.d.cleanup()
    def step(s, t): s.p.next_probe = 0; s.p.step(t)
    def sent(s): u = [a[1] for a in s.fake.log if a[0] == 'show'][-1]; return json.loads((s.f.data / u.rsplit('/', 1)[1]).read_text())
    def shows(s): return sum(a[0] == 'show' for a in s.fake.log)
    def test_awake_push(s):
        s.p.show('X'); s.step(T); s.assertEqual((s.p.run['state'], s.p.run['pending']), ('sent', None)); c = s.sent()['schedule'][0]['contents']; s.assertEqual((len(c), c[0]['duration']), (1, 91326))
        s.p.fetched('192.0.2.9', 'X'); s.assertEqual(s.p.run['state'], 'sent'); s.p.fetched('192.0.2.1', 'X'); s.assertEqual(s.p.run['state'], 'shown'); s.step(T + 400); s.assertEqual(s.shows(), 1)
    def test_resend_of_a_cached_picture(s):
        s.p.show('X'); s.step(T); s.p.fetched('192.0.2.1', s.p.run['push']); s.assertEqual(s.p.run['state'], 'sent'); s.p.fetched('192.0.2.1', 'X')
        s.p.set(mode='deep'); s.step(T + 9); s.assertEqual(s.p.run['state'], 'sent'); s.p.fetched('192.0.2.1', s.p.run['push']); s.assertEqual(s.p.run['state'], 'shown')
    def test_fetch_during_send(s): s.fake.show = lambda u: s.p.fetched('192.0.2.1', 'X'); s.p.show('X'); s.step(T); s.assertEqual(s.p.run['state'], 'shown')
    def test_failed_send_is_kept(s):
        def drop(u): raise OSError('gone')
        s.p.show('X'); good, s.fake.show = s.fake.show, drop; s.step(T); s.assertEqual((s.p.run['pending'], s.p.run['current'], s.p.run['state'], s.p.run['error']), ('X', None, 'waiting', 'gone')); s.fake.show = good; s.step(T + 20); s.assertEqual((s.p.run['current'], s.p.run['error']), ('X', None))
    def test_retries_then_stops(s):
        s.p.show('X')
        for i in range(12): s.step(T + 200 * i)
        s.assertEqual(s.shows(), 4)
    def test_deep_wakes_and_resends(s):
        s.p.show('X'); s.step(T); s.p.fetched('192.0.2.1', 'X'); s.p.set(mode='deep', every=6, at='06:00'); s.step(T + 10)
        s.assertIn(('mode', 'deep'), s.fake.log); m = s.sent(); d = [c['duration'] / 1000 for c in m['schedule'][0]['contents']]; s.assertEqual(m['content_type'], 'PlaylistContent')
        s.assertEqual(hm(T + 10 + d[0]), '25 00:00'); s.assertEqual(d[1:], [6 * H] * 3); s.assertEqual(len({c['file_id'] for c in m['schedule'][0]['contents']}), 4)
        s.fake.link = 'off'; s.p.show('Y'); s.step(T + 3 * H); s.assertEqual((s.shows(), s.p.run['state']), (2, 'waiting'))
        s.fake.link = 'online'; w = s.p.run['next_wake']; s.step(w + 15); s.assertEqual((s.p.run['current'], hm(s.p.run['next_wake'])), ('Y', '25 06:00'))
        s.step(w + 60); s.assertEqual(s.shows(), 3); w = s.p.run['next_wake']; s.p.fetched('192.0.2.1', 'Y'); s.step(w + 15); s.assertEqual(s.shows(), 4)       # nothing new, still resent
    def test_missed_wake_is_flagged_and_cleared(s):
        s.p.show('X'); s.step(T); s.p.set(mode='deep'); s.step(T + 5); w = s.p.run['next_wake']; s.fake.link = 'off'; s.step(w + 1300); s.assertEqual(s.p.run['missed'], w); s.fake.link = 'online'; s.step(w + 5000); s.assertIsNone(s.p.run['missed'])
    def test_settings_wait_for_a_sleeping_panel(s):
        s.step(T); s.fake.link = 'asleep'; s.p.set(mode='light'); s.step(T + 9); s.assertEqual(s.p.run['apply'], ['mode']); s.assertEqual(s.fake.wols, 1); s.step(T + 12); s.assertEqual(s.fake.wols, 1)
        s.fake.link = 'online'; s.step(T + 40); s.assertEqual(s.p.run['apply'], [])
    def test_pin_refused_once(s):
        s.fake.refuse = True; s.p.show('X')
        for i in range(5): s.step(T + 60 * i)
        s.assertEqual(s.fake.logins, 1); s.fake.refuse = False; s.p.set(pin='123456'); s.step(T + 999); s.assertEqual(s.p.run['state'], 'sent')
    def test_wrong_display(s): s.step(T); s.fake.st['serial'] = 'S2'; s.p.show('X'); s.step(T + 9); s.assertEqual(s.shows(), 0); s.assertIn('different display', s.p.run['error'])
    def test_restart_keeps_everything_and_hides_pin(s):
        s.p.set(pin='123456', mode='deep', every=8); s.p.show('X'); f = Fleet(s.d.name, 'http://h'); p = f.panels['A']; s.assertEqual((p.cfg['every'], p.run['pending'], p.cfg['host'], p.cfg['pin']), (8, 'X', '192.0.2.1', '123456')); s.assertNotIn('123456', json.dumps(p.view()))
    def test_adopt_matches_known_mac(s): s.fake.st.update(mac='11:22:33:44:55:66', serial='S9'); s.assertEqual(s.f.adopt('192.0.2.5'), 'B'); s.assertEqual(s.f.panels['B'].cfg['host'], '192.0.2.5'); s.assertLessEqual({'mode', 'cleaning'}, set(s.f.panels['B'].run['apply']))
    def said(s, w): return [e for e in s.p.events() if e['what'] == w]
    def test_log_explains_a_gap(s):
        s.step(T); s.fake.link = 'asleep'; s.step(T + 60); s.step(T + 90); s.fake.link = 'off'; s.step(T + 120); s.fake.link = 'online'; s.step(T + 900)
        s.assertEqual([(e['t'] - T, e['value']) for e in s.said('link')], [(0, 'online'), (60, 'asleep'), (120, 'off'), (900, 'online')]); s.assertEqual(len(s.said('reading')), 2)
        s.step(T + 960); s.assertEqual(len(s.said('reading')), 2); s.step(T + 1025); s.assertEqual(len(s.said('reading')), 3); s.step(T + 1040); s.assertEqual(len(s.said('reading')), 3)
    def test_silent_always_on_display_is_nudged(s):
        s.step(T); s.fake.link = 'asleep'
        for t in range(60, 4000, 60): s.step(T + t)
        s.assertEqual((s.fake.wols, len(s.said('wake signal'))), (2, 2)); s.p.cfg['mode'] = 'light'; s.step(T + 9000); s.assertEqual(s.fake.wols, 2)
    def test_a_problem_is_logged_once(s):
        def drop(h, p): raise OSError('gone')
        good, s.f.connect = s.f.connect, drop
        for i in range(4): s.step(T + 20 * i)
        s.f.connect = good; s.step(T + 100); s.f.connect = drop; s.step(T + 900); s.assertEqual(len(s.said('problem')), 2)
    def test_options_wait_then_apply_once(s):
        s.fake.link = 'off'; s.p.choose({'contrast': 20, 'gamma': 1}); s.step(T); s.assertEqual(s.p.run['want'], {'contrast': 20, 'gamma': 1}); s.fake.link = 'online'
        s.step(T + 20); s.step(T + 40); s.assertEqual([a for a in s.fake.log if a[0] == 'option'], [('option', 'contrast', 20)]); s.assertEqual((s.p.run['want'], s.p.run['apply'], s.p.run['options']['contrast']), ({}, [], 20)); s.assertIn('Gamma', s.said('problem')[0]['value'])
    def test_options_are_checked(s):
        for k in ({'contrast': 51}, {'contrast': True}, {'usb_lock': 1}, {'player': 'x'}, {'nope': 1}, {'device_name': ''}, {'device_name': 'x' * 65}):
            with s.assertRaises(ValueError): s.p.choose(k)
        s.assertEqual(s.p.run['want'], {})
    def test_buttons_never_locked_in_deep_sleep(s):
        s.p.choose({'button_lock': True})
        with s.assertRaises(ValueError): s.p.set(mode='deep')
        s.step(T); 
        with s.assertRaises(ValueError): s.p.set(mode='deep')
        s.p.choose({'button_lock': False}); s.p.set(mode='deep')
        with s.assertRaises(ValueError): s.p.choose({'button_lock': True})
    def test_inspect_keeps_the_last_answer(s): s.p.ask('inspect'); s.step(T); s.fake.st['battery'] = 70; s.p.ask('inspect'); s.step(T + 9); s.assertEqual(s.p.report()['rows'][0][4:], ['70', '80']); s.assertEqual(s.p.run['apply'], [])
    def test_sleep_and_clock(s): s.p.ask('sleep'); s.p.ask('clock'); s.step(T); s.assertEqual([a[0] for a in s.fake.log], ['clock', 'sleep']); s.assertEqual(s.p.run['apply'], [])
    def test_bad_settings(s):
        for k in ({'mode': 'x'}, {'every': 5}, {'at': '25:00'}, {'mode': 'deep', 'at': '06:00', 'cleaning': '05:55'}, {'mode': 'deep', 'at': '06:00', 'cleaning': '06:10'}):
            with s.assertRaises(ValueError): s.p.set(**k)
        s.assertEqual(s.p.cfg['mode'], 'awake')
    def test_cleaning_just_before_wake(s): s.p.set(mode='deep', at='06:00', cleaning='05:50'); s.assertEqual(s.p.cfg['cleaning'], '05:50')
    def deep(s): s.p.show('X'); s.step(T); s.p.fetched('192.0.2.1', 'X'); s.p.set(mode='deep'); s.step(T + 10); s.p.fetched('192.0.2.1', s.p.run['push']); return s.p.run['next_wake']
    def naps(s): return s.fake.log.count(('sleep',))
    def test_left_alone_before_a_wake(s): w = s.deep(); s.fake.link = 'off'; s.step(T + 600); n = s.fake.logins; s.fake.link = 'online'; s.p.show('Y'); s.step(w - 600); s.assertEqual(s.fake.logins, n); s.step(w + 15); s.assertEqual(s.p.run['current'], 'Y')
    def test_stuck_on_wifi_is_put_to_sleep(s):
        w = s.deep(); s.step(T + 1200); s.assertEqual(s.naps(), 0); s.step(T + 1600); s.assertEqual(s.naps(), 1); s.assertTrue(s.p.run['stuck']); s.step(T + 1620); s.assertIsNone(s.p.run['stuck']); s.assertEqual(s.shows(), 2)
    def test_stuck_and_silent_is_woken_first(s):
        s.deep(); s.fake.link = 'asleep'; s.step(T + 1600); s.assertEqual((s.fake.wols, s.naps()), (1, 0)); s.fake.link = 'online'; s.step(T + 1630); s.assertEqual(s.naps(), 1)
    def test_no_nagging(s):
        s.deep(); s.fake.sleep = lambda: s.fake.log.append(('sleep',))
        for t in range(1600, 5200, 60): s.step(T + t)
        s.assertEqual(s.naps(), 2)
    def test_on_usb_is_not_stuck(s): s.fake.st['source'] = 'usb'; s.deep(); s.step(T + 9000); s.assertEqual((s.naps(), s.p.run['stuck']), (0, None))
    def test_wakes_skip_cleaning(s): w = [hm(t) for t in wakes(dt.datetime(2026, 12, 24, 23, 57).timestamp(), 1, '06:00', '01:00')]; s.assertEqual(w, ['25 02:00', '25 03:00', '25 04:00', '25 05:00'])
    def test_wakes_daily(s): s.assertEqual([hm(t) for t in wakes(T, 24, '06:00', '01:00', 2)], ['25 06:00', '26 06:00'])
class Battery(unittest.TestCase):
    def test_story(s):
        rd = lambda t, b, src, n=None: {'t': t, 'what': 'reading', 'battery': b, 'source': src, 'gauge': b, 'refreshes': n}
        o = story([{'t': 9, 'what': 'link', 'value': 'online'}, rd(10 * H, 100, 'battery', 5), rd(20 * H, 90, 'battery', 7), rd(22 * H, 88, 'usb', 8), rd(23 * H, 100, 'usb', 8), rd(24 * H, 100, 'usb', 8)], [[H, 60, 'usb', 'awake'], [2 * H, 100, 'usb', 'awake'], [11 * H, 1, 'usb', 'awake']])
        a, b, c = o['spells']; s.assertEqual((a['power'], a['frm'], a['to'], a['full'], a['per_hour']), (True, 60, 100, 2 * H, 40))
        s.assertEqual((b['power'], b['frm'], b['to'], b['end'], b['per_hour'], b['refreshes']), (False, 100, 88, 22 * H, -1, 3)); s.assertEqual((c['now'], c['full'], c['per_hour'], c['refreshes']), (True, 23 * H, 12, 0)); s.assertEqual(len(o['points']), 7)
    def test_options_round_trip(s):
        for k, v, sent in (('gamma', -2, (0x96, 18)), ('brightness', -5, (0x21, 0x4F, 251)), ('background', 'blue', (0x21, 0x90, 0, 4)), ('picture_mode', 'text', (0x71, 0x25))): s.assertEqual(tuple(mdc.OPTIONS[k]['set'](v)), sent)
        s.assertEqual((mdc.OPTIONS['gamma']['get'](b'\x12'), mdc.OPTIONS['brightness']['get'](b'\x4f\xfb')), (-2, -5))
    def test_mac_reply(s): f = mdc.STATUS['mac'][2]; s.assertEqual(f(b'\x81\x0c021122334455'), '02:11:22:33:44:55'); s.assertEqual(f(b'\x8102:11:22:AA:BB:CC'), '02:11:22:aa:bb:cc')
    def test_clock(s): s.assertEqual([mdc.clock(bytes.fromhex(x)) for x in ('1c011b0c07ea00', '1c0c050c07ea01', '1c0c050c07ea00')], ['2026-12-28 13:27', '2026-12-28 00:05', '2026-12-28 12:05'])
    def test_factory_only_reads(s):
        out = []; r = b'\xaa\xff\0\0\x0c\x41\xd2\x1021:1:1:34'; r = r + bytes([sum(r[1:]) & 255]); buf = bytearray(r)
        class S:
            def sendall(x, b): out.append(b)
            def recv(x, n): d = bytes(buf[:n]); del buf[:n]; return d
        m = mdc.MDC.__new__(mdc.MDC); m.s = S(); s.assertEqual(m.factory(21), '34'); s.assertEqual(out[0][:-1], b'\xaa\xd2\0\0\x09\x1021:1:1:0')
    def test_measured(s): o = drain([[T + i * H, 90 - i, 'battery', 'light'] for i in range(11)], 'light', 24); s.assertEqual(o['kind'], 'measured'); s.assertAlmostEqual(o['per_day'], 24, places=3); s.assertAlmostEqual((o['empty'] - T) / H, 90, places=2); s.assertLess(o['soonest'], o['empty']); s.assertGreater(o['latest'], o['empty'])
    def test_starts_over_after_charging_or_mode(s):
        s.assertEqual(drain([[T, 50, 'usb', 'light'], [T + H, 90, 'battery', 'light']], 'light', 24)['kind'], 'typical'); s.assertEqual(drain([[T + i * H, 90 - i, 'battery', 'light'] for i in range(9)] + [[T + 9 * H, 80, 'battery', 'deep']], 'deep', 6)['kind'], 'typical')
        s.assertEqual(drain([[T, 81, 'usb', 'awake']], 'awake', 24)['kind'], 'power'); s.assertEqual(drain([], 'awake', 24)['kind'], 'unknown')
if __name__ == '__main__': unittest.main()
