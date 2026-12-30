"""Loopback download speed. Usage: PYTHONPATH=<checkout> python bench.py <scratch dir>."""
import http.server
import os
import sys
import tempfile
import threading
import time

from coursera_app.downloader import download_one

BLOCK = os.urandom(1 << 20)
N = 400


class H(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_GET(self):
        self.send_response(200)
        self.send_header("Content-Length", str(N << 20))
        self.end_headers()
        for _ in range(N):
            self.wfile.write(BLOCK)


s = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
threading.Thread(target=s.serve_forever, daemon=True).start()
url = f"http://127.0.0.1:{s.server_address[1]}/f"
times = []
for _ in range(5):
    d = tempfile.mkdtemp(dir=sys.argv[1])
    t = time.perf_counter()
    r = download_one(url, os.path.join(d, "f"), cancel=threading.Event())
    times.append(time.perf_counter() - t)
    assert r.status == "done"
    os.remove(os.path.join(d, "f"))
print(f"{N} MiB: median {sorted(times)[2]:.2f}s")
