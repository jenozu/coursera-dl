"""M2-R1 F05: redaction before any handler sees a record. Synthetic data only."""

import io
import logging

import pytest

from coursera_app import logging_setup

pytestmark = pytest.mark.unit

SECRET = "FAKESECRET123"


# F05


@pytest.fixture
def handlers(tmp_path):
    """A console handler added before setup, the file handler, and one added after."""
    root = logging.getLogger()
    factory, level = logging.getLogRecordFactory(), root.level
    early, late = io.StringIO(), io.StringIO()
    before = logging.StreamHandler(early)
    root.addHandler(before)
    file_handler = logging_setup.setup_logging(str(tmp_path / "logs"))
    after = logging.StreamHandler(late)
    root.addHandler(after)

    def outputs():
        return [early.getvalue(), late.getvalue(), (tmp_path / "logs" / "app.log").read_text()]

    yield outputs
    for h in (before, file_handler, after):
        root.removeHandler(h)
    file_handler.close()
    logging.setLogRecordFactory(factory)
    root.setLevel(level)


LEAKS = [
    f"CAUTH={SECRET}",
    rf'{{\"CAUTH\": \"{SECRET}\"}}',
    rf"CAUTH=ab\x41{SECRET}",
    f"Max retries exceeded with url: /v.mp4?Signature={SECRET}&Key-Pair-Id=K",
    f"https:\\/\\/h.test\\/v?Signature={SECRET}",
    f"next=%3FSignature%3D{SECRET}",
    f"{{'Cookie': 'other={SECRET}'}}",
    f"Cookie(name='x', value='{SECRET}')",
    f"'value': 'ab\\'{SECRET}'",
]


@pytest.mark.parametrize("text", LEAKS)
def test_no_handler_sees_secret(handlers, text):
    log = logging.getLogger("coursera_app.r1")
    log.warning("event: %s", text)
    try:
        raise ValueError(text)
    except ValueError:
        log.exception("failed")
    for output in handlers():
        assert SECRET not in output
        assert "event:" in output and "ValueError" in output


def test_clean_records_keep_their_args(handlers):
    record = logging.getLogger("x").makeRecord(
        "x", logging.WARNING, __file__, 1, "%s items", (3,), None
    )
    assert record.args == (3,)


def test_bad_format_arguments_do_not_raise_or_leak(handlers):
    logging.getLogger("coursera_app.r1").warning("%d", f"CAUTH={SECRET}")
    assert all(SECRET not in output for output in handlers())


def test_install_is_idempotent(handlers):
    factory = logging.getLogRecordFactory()
    logging_setup.install_redaction()
    assert logging.getLogRecordFactory() is factory
