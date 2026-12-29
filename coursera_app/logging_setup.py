"""Rotating file log with secret redaction (roadmap 2.3)."""

from __future__ import annotations

import logging
import os
import re
from logging.handlers import RotatingFileHandler

MASK = "***"

_PATTERNS: list[tuple[re.Pattern[str], str]] = [
    # Signed URLs: drop the whole query string (CloudFront Signature/Key-Pair-Id/Policy, X-Amz-*).
    (re.compile(r"(https?://[^\s?#'\"<>]+)\?[^\s#'\"<>]*", re.I), r"\1?" + MASK),
    # Cookie / Set-Cookie headers: everything after the colon up to the line end.
    (re.compile(r"((?:set-)?cookie\s*[:=]\s*)[^\r\n]+", re.I), r"\1" + MASK),
    # CAUTH in any common shape: CAUTH=x, CAUTH: x, 'CAUTH': 'x', "CAUTH" = "x".
    (re.compile(r"(CAUTH['\"]?\s*[:=]\s*['\"]?)[^\s'\";,&}]+", re.I), r"\1" + MASK),
    # Cookie dicts / jars: 'value': 'x'
    (re.compile(r"(['\"]value['\"]\s*:\s*['\"])[^'\"]*", re.I), r"\1" + MASK),
]


def redact(text: str) -> str:
    for pattern, repl in _PATTERNS:
        text = pattern.sub(repl, text)
    return text


class RedactingFilter(logging.Filter):
    """Mask CAUTH/cookie values and signed-URL query strings in every record."""

    def filter(self, record: logging.LogRecord) -> bool:
        record.msg = redact(record.getMessage())
        record.args = None
        if record.exc_info:
            text = record.exc_text or logging.Formatter().formatException(record.exc_info)
            record.exc_text = redact(text)
        if record.stack_info:
            record.stack_info = redact(record.stack_info)
        return True


_HANDLER_NAME = "coursera_app_file"


def setup_logging(log_dir: str = "data/logs", level: int = logging.INFO) -> logging.Handler:
    """Attach one rotating file handler (1 MB x 3) with the redacting filter to the root logger.

    Idempotent: calling it again returns the existing handler.
    """
    root = logging.getLogger()
    for handler in root.handlers:
        if handler.get_name() == _HANDLER_NAME:
            return handler
    os.makedirs(log_dir, exist_ok=True)
    handler = RotatingFileHandler(
        os.path.join(log_dir, "app.log"), maxBytes=1_000_000, backupCount=3, encoding="utf-8"
    )
    handler.set_name(_HANDLER_NAME)
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
    handler.addFilter(RedactingFilter())
    root.addHandler(handler)
    if root.level > level or root.level == logging.NOTSET:
        root.setLevel(level)
    return handler
