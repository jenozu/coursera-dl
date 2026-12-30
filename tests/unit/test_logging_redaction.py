import logging

import pytest

from coursera_app.logging_setup import RedactingFilter, redact, setup_logging

pytestmark = pytest.mark.unit

SECRET = "SuperSecretCauthValue123"
SIG = "Signature=AbCdEf0123&Key-Pair-Id=K2ABC&Expires=1767225600"


@pytest.fixture
def log_file(tmp_path):
    handler = setup_logging(str(tmp_path / "logs"))
    yield tmp_path / "logs" / "app.log", handler
    logging.getLogger().removeHandler(handler)
    handler.close()


def test_cauth_and_signed_urls_never_reach_log_file(log_file):
    """Log a fake CAUTH and a URL with ?Signature=...; neither appears in the log output."""
    path, handler = log_file
    log = logging.getLogger("coursera_app.test")
    log.warning("cookie header Cookie: CAUTH=%s; other=1", SECRET)
    log.warning("cookies %s", [{"name": "CAUTH", "value": SECRET}])
    log.warning("fetch https://d3c33hcgiwev3.cloudfront.net/x/video.mp4?%s failed", SIG)
    try:
        raise ValueError(f"bad url https://example.test/f.pdf?{SIG} with CAUTH={SECRET}")
    except ValueError:
        log.exception("download error")
    handler.flush()
    text = path.read_text(encoding="utf-8")
    assert SECRET not in text
    assert "Signature" not in text and "Key-Pair-Id" not in text
    assert "video.mp4?***" in text  # the path stays useful for debugging


@pytest.mark.parametrize(
    "line",
    [
        f"CAUTH={SECRET}",
        f"CAUTH: {SECRET}",
        f"'CAUTH': '{SECRET}'",
        f'{{"CAUTH": "{SECRET}"}}',
        f"Set-Cookie: CAUTH={SECRET}; Path=/",
        f"{{'value': '{SECRET}'}}",
    ],
)
def test_redact_shapes(line):
    assert SECRET not in redact(line)


def test_plain_messages_unchanged():
    assert redact("Downloaded 3, skipped 1, failed 0") == "Downloaded 3, skipped 1, failed 0"


def test_setup_is_idempotent(log_file):
    _, handler = log_file
    assert setup_logging("ignored") is handler


def test_filter_handles_args():
    rec = logging.LogRecord("x", logging.INFO, __file__, 1, "token CAUTH=%s", (SECRET,), None)
    RedactingFilter().filter(rec)
    assert SECRET not in rec.getMessage()
