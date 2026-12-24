"""Art worker: POST a 1440x2560 image to /render, get the ink PNG back. One job at a time, each in its own process, so the GPU is empty between jobs."""
import os, pathlib, subprocess, sys, tempfile, threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
busy = threading.Lock(); ARGS = os.environ.get('ART_ARGS', '').split()
class Handler(BaseHTTPRequestHandler):
    def send(self, code, body, ctype='text/plain'):
        self.send_response(code); self.send_header('Content-Type', ctype); self.send_header('Content-Length', str(len(body))); self.end_headers(); self.wfile.write(body)
    def do_GET(self): self.send(200, b'busy\n' if busy.locked() else b'idle\n')
    def do_POST(self):
        n = int(self.headers.get('Content-Length', 0))
        if self.path != '/render' or not 0 < n < 64 << 20: return self.send(400, b'bad request\n')
        data = self.rfile.read(n)
        with busy, tempfile.TemporaryDirectory() as t:
            t = pathlib.Path(t); (t / 'in').write_bytes(data)
            r = subprocess.run([sys.executable, '-m', 'spectra_ink.art', str(t / 'in'), str(t / 'out.png'), '--portrait', *ARGS], stderr=subprocess.PIPE)
            if r.returncode: sys.stderr.buffer.write(r.stderr); return self.send(500, r.stderr[-2000:])
            self.send(200, (t / 'out.png').read_bytes(), 'image/png')
if __name__ == '__main__': ThreadingHTTPServer(('', 80), Handler).serve_forever()
