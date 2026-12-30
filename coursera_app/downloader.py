"""Own fetch loop (roadmap 1.1, 4.1, 4.3).

A file gets its final name only after its length has been checked. Until then it lives in
``<name>.part``, with ``<name>.part.json`` recording which object it belongs to (a hash, never
the URL), its total size and its validator, so a later run can resume it with ``Range``.

Every item ends as done, skipped, failed(code) or cancelled. Disk errors (``OSError``) are not
caught here: the caller maps them and keeps the ``.part`` file.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import os
import random
import re
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from email.utils import parsedate_to_datetime
from urllib.parse import parse_qsl, urlencode, urlsplit

import requests

_CHUNK = 64 * 1024
_RETRY_STATUS = {408, 425, 429}  # plus every 5xx; anything else is permanent
MAX_DELAY = 30.0
MAX_RETRY_AFTER = 300.0  # a longer wait fails the item instead of retrying early
_SIGNING = re.compile(
    r"(?i)^(expires|expiry|signature|key-pair-id|policy|hmac|token|x-amz-.*|x-goog-.*)$"
)
_CONTENT_RANGE = re.compile(r"bytes (\d+)-(\d+)/(\d+)")


@dataclass
class ItemResult:
    path: str
    status: str  # done | skipped | failed | cancelled
    error_code: str | None = None
    bytes_done: int = 0
    attempts: int = 0
    mismatch: bool = False  # an existing file is known to differ from the server's object


ProgressCb = Callable[[str, int, int | None], None]  # path, bytes_done, bytes_total


def url_id(url: str) -> str:
    """A stable identifier for the object behind ``url`` that holds no secret.

    Signing parameters and credentials are removed before hashing, so a re-signed URL for the
    same object keeps its identifier.
    """
    parts = urlsplit(url)
    query = urlencode(
        [(k, v) for k, v in parse_qsl(parts.query, keep_blank_values=True) if not _SIGNING.match(k)]
    )
    host = parts.netloc.rpartition("@")[2]
    return hashlib.sha256(f"{host}{parts.path}?{query}".encode("utf-8", "replace")).hexdigest()


def is_inside(root: str, path: str) -> bool:
    """True if ``path`` resolves to somewhere under ``root``."""
    root, target = os.path.realpath(root), os.path.realpath(path)
    try:
        return os.path.commonpath([root, target]) == root
    except ValueError:  # different drives on Windows
        return False


def _remove(path: str) -> None:
    with contextlib.suppress(FileNotFoundError):
        os.remove(path)


def _size(path: str) -> int:
    try:
        return os.path.getsize(path)
    except FileNotFoundError:
        return 0


def _read_meta(path: str) -> dict:
    try:
        with open(path, encoding="utf-8") as fh:
            data = json.load(fh)
    except (OSError, ValueError, RecursionError):
        return {}
    return data if isinstance(data, dict) else {}


def _write_meta(path: str, meta: dict) -> None:
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(meta, fh)


def _validator(headers) -> str | None:
    """A strong ETag, else Last-Modified: what ``If-Range`` may carry."""
    etag = headers.get("ETag")
    if etag and not etag.startswith("W/"):
        return etag
    return headers.get("Last-Modified")


def _retry_after(value: str | None) -> float | None:
    if not value:
        return None
    try:
        return max(0.0, float(value))
    except ValueError:
        pass
    try:
        return max(0.0, parsedate_to_datetime(value).timestamp() - time.time())
    except (TypeError, ValueError, OverflowError):
        return None


class _Retry(Exception):
    def __init__(self, code: str, delay: float | None = None):
        super().__init__(code)
        self.code, self.delay = code, delay


class _Fetch:
    """One item: the paths it uses and one attempt at a time."""

    def __init__(self, url, path, cancel, on_progress, timeout, verify):
        self.url, self.path, self.cancel = url, path, cancel
        self.on_progress, self.timeout, self.verify = on_progress, timeout, verify
        self.part = path + ".part"
        self.meta = path + ".part.json"
        self.spare = path + ".part.new"  # a full reply while an older partial file is kept
        self.ident = url_id(url)
        self.mismatch = False

    def drop_partial(self) -> None:
        for p in (self.part, self.meta, self.spare):
            _remove(p)

    def promote(self, source: str, size: int) -> ItemResult:
        os.replace(source, self.path)
        self.drop_partial()
        return ItemResult(self.path, "done", bytes_done=size)

    def attempt(self) -> ItemResult:
        meta = _read_meta(self.meta)
        total = meta.get("total")
        offset = _size(self.part)
        resumable = (
            offset > 0
            and meta.get("id") == self.ident
            and isinstance(total, int)
            and offset <= total
        )
        if resumable and offset == total:  # stopped between the last byte and the rename
            return self.promote(self.part, offset)
        # Without a validator the object could change under us and be stitched to old bytes.
        resumable = resumable and bool(meta.get("validator"))
        headers = {"Accept-Encoding": "identity"}
        if resumable:
            headers["Range"] = f"bytes={offset}-"
            headers["If-Range"] = meta["validator"]
        with requests.get(self.url, stream=True, timeout=self.timeout, headers=headers) as r:
            status = r.status_code
            if status == 206 and resumable:
                return self.resume(r, meta, offset)
            if status == 200:
                return self.full(r, meta, offset)
            if status == 416 and resumable:  # our partial file does not fit the object
                self.drop_partial()
                raise _Retry("bad_range", 0)
            if status == 206:
                raise _Retry("bad_range")
            code = f"http_{status}"
            if status in _RETRY_STATUS or status >= 500:
                delay = _retry_after(r.headers.get("Retry-After"))
                if delay is not None and delay > MAX_RETRY_AFTER:
                    return ItemResult(self.path, "failed", "rate_limited")
                raise _Retry(code, delay)
            return ItemResult(self.path, "failed", code)

    def resume(self, r, meta: dict, offset: int) -> ItemResult:
        match = _CONTENT_RANGE.fullmatch((r.headers.get("Content-Range") or "").strip())
        total = meta["total"]
        if (
            not match
            or int(match[1]) != offset
            or int(match[2]) != total - 1
            or int(match[3]) != total
            or r.headers.get("Content-Encoding")
            or _validator(r.headers) not in (None, meta["validator"])
            or r.headers.get("Content-Length") not in (None, str(total - offset))
        ):
            # Nothing was written: the partial file is as it was. Start over next time.
            _remove(self.meta)
            raise _Retry("bad_range", 0)
        done = self.stream(r, self.part, "ab", offset, total)
        if done is None:
            return ItemResult(self.path, "cancelled", bytes_done=_size(self.part))
        if done != total:
            if done > total:
                self.drop_partial()
            raise _Retry("incomplete")
        return self.promote(self.part, done)

    def full(self, r, meta: dict, offset: int) -> ItemResult:
        encoded = bool(r.headers.get("Content-Encoding"))
        length = r.headers.get("Content-Length")
        chunked = "chunked" in (r.headers.get("Transfer-Encoding") or "").lower()
        if length is not None and length.isdigit():
            wire_total: int | None = int(length)
        elif chunked:
            wire_total = None  # the chunk framing detects truncation
        else:
            return ItemResult(self.path, "failed", "unverifiable_length")
        total = None if encoded else wire_total
        existing = _size(self.path)
        if self.verify and total is not None and existing:
            if existing == total:
                self.drop_partial()
                return ItemResult(self.path, "skipped", bytes_done=total)
            self.mismatch = True
        new_meta = {"id": self.ident, "total": total, "validator": _validator(r.headers)}
        # The server ignored our Range for the same object: keep what we have until the new
        # copy is complete or longer.
        keep_old = offset > 0 and total is not None and meta == new_meta
        target = self.spare if keep_old else self.part
        if not keep_old:
            _remove(self.meta)
            open(self.part, "wb").close()
            _write_meta(self.meta, new_meta)
        try:
            done = self.stream(r, target, "wb", 0, total)
        except BaseException:
            if keep_old and _size(self.spare) > _size(self.part):
                os.replace(self.spare, self.part)
            else:
                _remove(self.spare)
            raise
        if done is None or (total is not None and done != total):
            if keep_old and _size(self.spare) > _size(self.part):
                os.replace(self.spare, self.part)
            _remove(self.spare)
            if done is None:
                return ItemResult(self.path, "cancelled", bytes_done=_size(self.part))
            raise _Retry("incomplete")
        return self.promote(target, done)

    def stream(self, r, target: str, mode: str, done: int, total: int | None) -> int | None:
        """Write the body. Returns the size reached, or None if cancelled."""
        with open(target, mode) as f:
            for chunk in r.iter_content(_CHUNK):
                if self.cancel.is_set():
                    return None
                f.write(chunk)
                done += len(chunk)
                if self.on_progress:
                    self.on_progress(self.path, done, total)
        return None if self.cancel.is_set() else done


def download_one(
    url: str,
    path: str,
    *,
    cancel: threading.Event,
    on_progress: ProgressCb | None = None,
    timeout: tuple[float, float] = (10, 30),
    max_attempts: int = 4,
    base_delay: float = 1.0,
    expected_size: int | None = None,
    verify_existing: bool = False,
) -> ItemResult:
    """Fetch one URL to ``path``.

    An existing non-empty file is skipped, except that: with ``expected_size`` it must have that
    size; with ``verify_existing`` it is compared with the server's Content-Length. It is only
    ever replaced by a complete download.
    """
    existing = _size(path) if os.path.isfile(path) else 0
    if existing and (expected_size == existing or (expected_size is None and not verify_existing)):
        return ItemResult(path, "skipped", bytes_done=existing)
    if cancel.is_set():
        return ItemResult(path, "cancelled")
    if not url:  # a cached task whose address was never stored: the caller re-gathers
        return ItemResult(path, "failed", "expired")
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    fetch = _Fetch(url, path, cancel, on_progress, timeout, verify_existing)
    code, attempts = "error", 0
    while attempts < max_attempts:
        if cancel.is_set():
            return ItemResult(path, "cancelled", bytes_done=_size(fetch.part), attempts=attempts)
        attempts += 1
        backoff = min(base_delay * 2 ** (attempts - 1), MAX_DELAY)
        backoff *= 0.5 + random.random() / 2  # noqa: S311 - jitter, not security
        try:
            result = fetch.attempt()
            result.attempts, result.mismatch = attempts, fetch.mismatch
            return result
        except _Retry as exc:
            code = exc.code
            delay = backoff if exc.delay is None else exc.delay
        except requests.Timeout:
            code, delay = "timeout", backoff
        except (requests.ConnectionError, requests.exceptions.ChunkedEncodingError):
            code, delay = "network_error", backoff
        except requests.exceptions.ContentDecodingError:
            code, delay = "bad_response", backoff
        except requests.RequestException:  # malformed URL, redirect loop: retrying cannot help
            return ItemResult(
                path, "failed", "network_error", attempts=attempts, mismatch=fetch.mismatch
            )
        if attempts < max_attempts:
            cancel.wait(delay)
    if cancel.is_set():
        return ItemResult(path, "cancelled", bytes_done=_size(fetch.part), attempts=attempts)
    return ItemResult(
        path, "failed", code, _size(fetch.part), attempts=attempts, mismatch=fetch.mismatch
    )
