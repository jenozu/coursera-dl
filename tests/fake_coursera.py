"""Local fake Coursera server for tests (roadmap 7.1).

Serves, on 127.0.0.1 and a random port:
  GET /memberships        -> fixtures/sample_course/memberships.json (401 if no CAUTH cookie)
  GET /files/<name>       -> ``files[name]`` if set, else fixtures/sample_course/files/<name>.
                             Supports Range and If-Range.
  GET /status/<code>      -> that status
  GET /api/...            -> the few course endpoints dl_coursera 1.0.1 calls, for one synthetic
                             course (``lectures``, plus one reading)

``faults[path]`` is a list of one-shot misbehaviours, one consumed per request to that path:
``{"status": 429, "headers": {...}}``, ``{"drop": n}`` (close after n body bytes),
``{"delay": s}``, ``{"ignore_range": True}``, ``{"content_range": "..."}``,
``{"no_length": True}``, ``{"trickle": s}`` (pause between 64 KiB pieces).
``signature``: if set, /files requests must carry ``Signature=<it>`` or get 403.
All content is hand-made sample data, never real course material.
"""

from __future__ import annotations

import hashlib
import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

FIXTURES = Path(__file__).parent / "fixtures" / "sample_course"
SLUG = "sample-course-one"
_PIECE = 64 * 1024


class _Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):  # silence test output
        pass

    @property
    def fake(self) -> FakeCoursera:
        return self.server.fake

    def _send(self, status: int, body: bytes, ctype: str = "application/json", headers=None):
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        for name, value in (headers or {}).items():
            self.send_header(name, value)
        self.end_headers()
        self.wfile.write(body)

    def _json(self, data) -> None:
        self._send(200, json.dumps(data).encode())

    def do_GET(self):  # noqa: N802
        url = urlsplit(self.path)
        self.fake.requests.append((self.path, dict(self.headers)))
        queue = self.fake.faults.get(url.path)
        fault = queue.pop(0) if queue else {}
        try:
            self._route(url, fault)
        except (BrokenPipeError, ConnectionResetError):
            pass  # the client cancelled or timed out

    def _route(self, url, fault):
        time.sleep(fault.get("delay", 0))
        if "status" in fault:
            self._send(fault["status"], b"{}", headers=fault.get("headers"))
        elif url.path.startswith("/memberships"):
            if "CAUTH=" not in (self.headers.get("Cookie") or ""):
                self._send(401, b'{"errorCode": "Not Authorized"}')
                return
            self._send(200, (FIXTURES / "memberships.json").read_bytes())
        elif url.path.startswith("/status/"):
            self._send(int(url.path.rsplit("/", 1)[1]), b"{}")
        elif url.path.startswith("/files/"):
            self._file(url, fault)
        elif url.path.startswith("/api/"):
            self._api(url)
        else:
            self._send(404, b"{}")

    def _file(self, url, fault):
        signature = self.fake.signature
        if signature and parse_qs(url.query).get("Signature") != [signature]:
            self._send(403, b"{}")
            return
        name = Path(url.path).name
        body = self.fake.files.get(name)
        if body is None:
            fixture = FIXTURES / "files" / name
            if not fixture.is_file():
                self._send(404, b"{}")
                return
            body = fixture.read_bytes()
        etag = f'"{hashlib.sha256(body).hexdigest()[:16]}"'
        headers = {"ETag": etag, "Content-Type": "application/octet-stream"}
        status, start = 200, 0
        wanted = self.headers.get("Range")
        if (
            wanted
            and not fault.get("ignore_range")
            and self.headers.get("If-Range") in (None, etag)
        ):
            start = int(wanted.removeprefix("bytes=").rstrip("-"))
            if start >= len(body):
                self._send(416, b"", headers={"Content-Range": f"bytes */{len(body)}"})
                return
            status = 206
            headers["Content-Range"] = fault.get(
                "content_range", f"bytes {start}-{len(body) - 1}/{len(body)}"
            )
        payload = body[start:]
        self.send_response(status)
        for key, value in headers.items():
            self.send_header(key, value)
        if not fault.get("no_length"):
            self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        if "drop" in fault:
            self.wfile.write(payload[: fault["drop"]])
            self.close_connection = True
        elif "trickle" in fault:
            for i in range(0, len(payload), _PIECE):
                self.wfile.write(payload[i : i + _PIECE])
                self.wfile.flush()
                time.sleep(fault["trickle"])
        else:
            self.wfile.write(payload)

    def _api(self, url):
        fake, path = self.fake, url.path
        query = parse_qs(url.query)
        slug = query.get("slug", [""])[0]
        if path.startswith("/api/onDemandSpecializations"):
            courses = fake.specializations.get(slug)
            if not courses:
                self._json({})
                return
            ids = {c: "C1" if c == SLUG else f"X{n}" for n, c in enumerate(courses)}
            self._json({
                "elements": [{"id": "SP1", "slug": slug, "name": "Sample specialization",
                              "courseIds": list(ids.values())}],
                "linked": {"courses.v1": [{"id": i, "slug": c} for c, i in ids.items()]},
            })
        elif path.startswith("/api/onDemandCourses.v1"):
            if slug not in (SLUG, "learning-how-to-learn"):
                self._json({})
                return
            course_id = "C1" if slug == SLUG else "C0"
            self._json({"elements": [{"id": course_id, "slug": slug, "name": "Sample course"}]})
        elif path.startswith("/api/onDemandReferences"):
            if query.get("courseId", [""])[0] in fake.refused:
                self._json({"errorCode": "Not Authorized"})
                return
            self._json({"elements": [], "linked": {"openCourseAssets.v1": []}})
        elif path.startswith("/api/onDemandCourseMaterials"):
            items = [
                {"id": i, "name": i, "slug": i.lower(), "contentSummary": {"typeName": "lecture"}}
                for i in fake.lectures
            ]
            items.append(
                {"id": "S1", "name": "Notes", "slug": "notes",
                 "contentSummary": {"typeName": "supplement"}}
            )
            self._json({"linked": {
                "onDemandCourseMaterialItems.v2": items,
                "onDemandCourseMaterialLessons.v1": [
                    {"id": "L1", "name": "Lesson", "slug": "lesson",
                     "itemIds": [*fake.lectures, "S1"]}
                ],
                "onDemandCourseMaterialModules.v1": [
                    {"id": "M1", "name": "Week", "slug": "week", "lessonIds": ["L1"]}
                ],
            }})
        elif path.startswith("/api/onDemandLectureVideos"):
            name = path.rsplit("~", 1)[1].lower()
            query_string = f"?Signature={fake.signature}" if fake.signature else ""
            self._json({"linked": {"onDemandVideos.v1": [{
                # dl_coursera prefixes the subtitle path with its site root
                "subtitles": {"en": f"/files/{name}.srt{query_string}"},
                "sources": {"byResolution": {
                    "720p": {"mp4VideoUrl": f"{fake.base_url}/files/{name}.mp4{query_string}"}
                }},
            }]}})
        elif path.startswith("/api/onDemandLectureAssets"):
            name = path.rstrip("/").rsplit("~", 1)[1]
            self._json({"linked": {"openCourseAssets.v1": [
                {"typeName": "asset", "definition": {"assetId": f"A{name}"}}
            ]}})
        elif path.startswith("/api/assets.v1"):
            query_string = f"?Signature={fake.signature}" if fake.signature else ""
            self._json({"elements": [
                {"id": i, "name": f"{i[1:].lower()}-slides", "fileExtension": "pdf",
                 "url": {"url": f"{fake.base_url}/files/{i[1:].lower()}.pdf{query_string}"}}
                for i in query["ids"][0].split(",")
            ]})
        elif path.startswith("/api/onDemandSupplements"):
            cml = "<co-content><heading level='1'>Notes</heading><text>Sample</text></co-content>"
            self._json({"linked": {"openCourseAssets.v1": [
                {"typeName": "cml", "definition": {"value": cml}}
            ]}})
        else:
            self._send(404, b"{}")


class FakeCoursera:
    def __init__(self, port: int = 0) -> None:
        self.files: dict[str, bytes] = {}
        self.faults: dict[str, list[dict]] = {}
        self.requests: list[tuple[str, dict]] = []
        self.lectures: list[str] = []
        self.signature = ""
        self.specializations: dict[str, list[str]] = {}  # slug -> course slugs
        self.refused: set[str] = set()  # course ids: C1 is SLUG, C0 the engine's probe course
        self._httpd = ThreadingHTTPServer(("127.0.0.1", port), _Handler)
        self._httpd.daemon_threads = True
        self._httpd.fake = self
        self._thread = threading.Thread(
            target=self._httpd.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True
        )

    def add_lecture(self, lecture_id: str, video_size: int = 200_000) -> None:
        """Add a synthetic lecture: a video, a subtitle and a PDF."""
        name = lecture_id.lower()
        self.lectures.append(lecture_id)
        seed = hashlib.sha256(name.encode()).digest()
        self.files[f"{name}.mp4"] = (seed * (video_size // len(seed) + 1))[:video_size]
        self.files[f"{name}.srt"] = f"1\n00:00:00,000 --> 00:00:01,000\n{name}\n".encode()
        self.files[f"{name}.pdf"] = b"%PDF-1.4 sample " + seed

    def paths(self, prefix: str = "/files/") -> list[str]:
        return [p for p, _ in self.requests if p.startswith(prefix)]

    @property
    def base_url(self) -> str:
        host, port = self._httpd.server_address[:2]
        return f"http://{host}:{port}"

    def start(self) -> None:
        self._thread.start()

    def stop(self) -> None:
        self._httpd.shutdown()
        self._httpd.server_close()
        self._thread.join(timeout=5)
