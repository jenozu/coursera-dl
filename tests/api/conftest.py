"""A real server on a loopback port over the fake Coursera: what the browser would talk to."""

from __future__ import annotations

import json
import threading
import time

import pytest
import requests

import run
from coursera_app.services import auth_service


class App:
    def __init__(self, base: str, token: str, core) -> None:
        self.base, self.token, self.core = base, token, core
        self.http = requests.Session()
        self.http.headers["Authorization"] = f"Bearer {token}"

    def get(self, path: str, **kw):
        return self.http.get(self.base + path, timeout=15, **kw)

    def post(self, path: str, body: dict | None = None, **kw):
        return self.http.post(self.base + path, json=body or {}, timeout=15, **kw)

    def put(self, path: str, body: dict):
        return self.http.put(self.base + path, json=body, timeout=15)

    def delete(self, path: str):
        return self.http.delete(
            self.base + path, headers={"Content-Type": "application/json"}, timeout=15
        )

    def connect(self):
        reply = self.post("/api/auth/connect", {"cauth": "fake-token"})
        assert reply.json()["result"] == "valid", reply.text

    def wait(self, job_id: int, *states: str, timeout: float = 20) -> dict:
        states = states or ("done", "done_with_errors", "failed", "cancelled")
        end = time.monotonic() + timeout
        while True:
            job = self.get(f"/api/downloads/{job_id}").json()["job"]
            if job["paused"] in states or job["status"] in states:
                return job
            assert time.monotonic() < end, job
            time.sleep(0.05)

    def stream(self):
        """Yield (event, data) from the live stream."""
        with self.http.get(self.base + "/api/events", stream=True, timeout=15) as r:
            assert r.status_code == 200
            name = None
            for line in r.iter_lines(chunk_size=1, decode_unicode=True):
                if line.startswith("event: "):
                    name = line[7:]
                elif line.startswith("data: "):
                    yield name, json.loads(line[6:])


@pytest.fixture
def app(tmp_path, course_server, loopback_cookies, monkeypatch):
    """The whole app, started the way run.py starts it."""
    from coursera_app.main import create_app
    from coursera_app.settings import ENV_DOWNLOAD_DIR

    monkeypatch.delenv(ENV_DOWNLOAD_DIR, raising=False)
    monkeypatch.setattr(auth_service, "_MANUAL_DOMAIN", "127.0.0.1")
    monkeypatch.chdir(tmp_path)  # the default download folder is relative
    import uvicorn

    sock = run.bind(0)
    port = sock.getsockname()[1]
    web = create_app(token="test-token", port=port, data_dir=str(tmp_path / "data"))  # noqa: S106
    server = uvicorn.Server(
        uvicorn.Config(web, log_config=None, access_log=False, timeout_graceful_shutdown=2)
    )
    thread = threading.Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
    thread.start()
    end = time.monotonic() + 10
    while not server.started:
        assert time.monotonic() < end and thread.is_alive()
        time.sleep(0.02)
    client = App(f"http://127.0.0.1:{port}", "test-token", web.state.core)
    client.course_server = course_server
    try:
        yield client
    finally:
        web.state.core.stopping.set()
        server.should_exit = True
        thread.join(15)
        assert not thread.is_alive()
