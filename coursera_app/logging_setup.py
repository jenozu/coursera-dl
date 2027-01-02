"""Rotating file log with secret redaction (roadmap 2.3)."""

from __future__ import annotations

import logging
import os
import re
from logging.handlers import RotatingFileHandler

MASK = "***"

_QUOTE = r"""(?:\\*['"])"""  # a quote, possibly backslash-escaped

_PATTERNS: list[tuple[re.Pattern[str], str]] = [
    # Signed URLs: drop the whole query string (CloudFront Signature/Key-Pair-Id/Policy, X-Amz-*).
    # The second slash form covers JSON-escaped "https:\/\/".
    (re.compile(r"(https?:(?:\\?/){2}[^\s?#'\"<>]+)\?[^\s#'\"<>]*", re.I), r"\1?" + MASK),
    # Relative URLs, as in urllib3's "url: /path?query" messages.
    (re.compile(r"(/[^\s?#'\"<>]*)\?[^\s#'\"<>]+"), r"\1?" + MASK),
    # Signing parameters wherever they appear, including percent-encoded "=".
    (
        re.compile(
            r"((?:Signature|Key-Pair-Id|Policy|hmac|X-Amz-[\w-]+|X-Goog-[\w-]+)(?:=|%3D))"
            r"[^&\s'\"\\]+",
            re.I,
        ),
        r"\1" + MASK,
    ),
    # Cookie / Set-Cookie headers (also as a dict key): everything after up to the line end.
    (re.compile(rf"((?:set-)?cookie{_QUOTE}?\s*[:=]\s*)[^\r\n]+", re.I), r"\1" + MASK),
    # CAUTH in any common shape: CAUTH=x, CAUTH: x, 'CAUTH': 'x', \"CAUTH\": \"x\".
    (
        re.compile(
            rf"""(CAUTH{_QUOTE}?\s*[:=]\s*{_QUOTE}?)(?:[^\s'";,&}}\\]|\\(?!['"]))+""", re.I
        ),
        r"\1" + MASK,
    ),
    # Cookie dicts and Cookie reprs: 'value': 'x', value='x'. Escaped quotes stay inside.
    (
        re.compile(
            rf"""((?:{_QUOTE}value{_QUOTE}\s*:|\bvalue\s*=)\s*{_QUOTE})(?:\\.|[^'"\\])*""", re.I
        ),
        r"\1" + MASK,
    ),
]


def redact(text: str) -> str:
    for pattern, repl in _PATTERNS:
        text = pattern.sub(repl, text)
    return text


def _redact_record(record: logging.LogRecord) -> None:
    """Redact in place. Clean records are left untouched so formatters can still use args."""
    try:
        message = record.getMessage()
        broken = False
    except Exception:  # noqa: BLE001 - bad format arguments must not raise into the caller
        message = f"{record.msg} {record.args}"
        broken = True
    cleaned = redact(message)
    if broken or cleaned != message:
        record.msg = cleaned
        record.args = None
    if record.exc_info:
        text = record.exc_text or logging.Formatter().formatException(record.exc_info)
        record.exc_text = redact(text)
        if record.exc_text != text:
            record.exc_info = None  # no handler may re-format the raw exception
    elif record.exc_text:
        record.exc_text = redact(record.exc_text)
    if record.stack_info:
        record.stack_info = redact(record.stack_info)


class RedactingFilter(logging.Filter):
    """Mask CAUTH/cookie values and signed-URL query strings in every record."""

    def filter(self, record: logging.LogRecord) -> bool:
        _redact_record(record)
        return True


class RedactingFormatter(logging.Formatter):
    """Redacts the finished line: the safe-logging contract for every handler this app adds.

    It catches what the record filter cannot, such as ``extra=`` fields named in a format
    string and records built without the record factory.
    """

    def format(self, record: logging.LogRecord) -> str:
        return redact(super().format(record))


_FORMAT = "%(asctime)s %(levelname)s %(name)s: %(message)s"


def install_redaction() -> None:
    """Redact every record when it is created, before any handler sees it. Idempotent.

    Covers handlers added before or after this call. It does not cover ``extra=`` fields,
    which logging attaches after the record is created.
    """
    previous = logging.getLogRecordFactory()
    if getattr(previous, "_coursera_redacting", False):
        return

    def factory(*args, **kwargs):
        record = previous(*args, **kwargs)
        _redact_record(record)
        return record

    factory._coursera_redacting = True
    logging.setLogRecordFactory(factory)


_HANDLER_NAME = "coursera_app_file"


def setup_logging(log_dir: str = "data/logs", level: int = logging.INFO) -> logging.Handler:
    """Attach one rotating file handler (1 MB x 3) with the redacting filter to the root logger.

    Idempotent: calling it again returns the existing handler.
    """
    install_redaction()
    root = logging.getLogger()
    for handler in root.handlers:
        if handler.get_name() == _HANDLER_NAME:
            return handler
    os.makedirs(log_dir, exist_ok=True)
    handler = RotatingFileHandler(
        os.path.join(log_dir, "app.log"), maxBytes=1_000_000, backupCount=3, encoding="utf-8"
    )
    handler.set_name(_HANDLER_NAME)
    handler.setFormatter(RedactingFormatter(_FORMAT))
    handler.addFilter(RedactingFilter())
    root.addHandler(handler)
    if root.level > level or root.level == logging.NOTSET:
        root.setLevel(level)
    return handler


def add_console_logging(level: int = logging.WARNING) -> logging.Handler:
    """Warnings, errors and sign-in steps on the launcher's window, redacted like the file."""
    install_redaction()
    handler = logging.StreamHandler()
    handler.setLevel(min(level, logging.INFO))
    handler.addFilter(
        lambda record: record.levelno >= level or record.name == "coursera_app.signin"
    )
    handler.setFormatter(RedactingFormatter(_FORMAT))
    handler.addFilter(RedactingFilter())
    logging.getLogger().addHandler(handler)
    return handler
