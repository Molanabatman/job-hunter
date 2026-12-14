"""The run logs are public. These tests fail the build if collector output
could contain an at-sign, or if an exception message could reach the log."""

from __future__ import annotations

import io
import logging
import subprocess
import sys
from pathlib import Path

import pytest

from collector import log as safelog
from collector.log_guard import guard

ROOT = Path(__file__).resolve().parents[2]
FAKE_EMAIL = "jane.doe" + "@" + "example.com"  # made-up address
FAKE_NAME = "Janet Placeholder"


def run_py(*args: str, stdin: bytes | None = None) -> subprocess.CompletedProcess[bytes]:
    return subprocess.run(
        [sys.executable, *args], cwd=ROOT, input=stdin, capture_output=True, timeout=60
    )


@pytest.fixture
def captured():
    """Safe logging into a string buffer."""
    safelog.setup_logging()
    buffer = io.StringIO()
    handler = logging.getLogger().handlers[0]
    handler.setStream(buffer)
    safelog.reset_withheld()
    yield buffer
    safelog.reset_withheld()


def test_collector_output_has_no_at_sign():
    # The fixtures hold made-up names and addresses: the whole pipeline runs on them offline.
    result = run_py("-m", "collector.main", "--fixtures", "--trigger", "manual")
    output = result.stdout + result.stderr
    assert result.returncode == 0, output
    assert b"@" not in output
    assert b"collector done" in output


def test_line_with_email_is_withheld(captured):
    logging.getLogger("collector.test").info("contact %s", FAKE_EMAIL)
    text = captured.getvalue()
    assert "@" not in text
    assert safelog.WITHHELD_NOTICE in text
    assert safelog.withheld_count() == 1


def test_full_width_at_sign_is_withheld(captured):
    logging.getLogger("collector.test").info("contact jane＠example.com")
    assert "＠" not in captured.getvalue()
    assert safelog.withheld_count() == 1


def test_counts_pass_through(captured):
    logging.getLogger("collector.test").info("source=hn fetched=12 new=3")
    assert "source=hn fetched=12 new=3" in captured.getvalue()
    assert safelog.withheld_count() == 0


def test_logged_exception_hides_message(captured):
    try:
        raise ValueError(f"bad post from {FAKE_NAME}")
    except ValueError:
        logging.getLogger("collector.test").exception("source failed")
    text = captured.getvalue()
    assert FAKE_NAME not in text
    assert "ValueError (message hidden" in text


def test_unhandled_exception_hides_message():
    code = (
        "from collector.log import setup_logging; setup_logging(); "
        f"raise RuntimeError('{FAKE_NAME} ' + 'jane' + chr(64) + 'example.com')"
    )
    result = run_py("-c", code)
    output = result.stdout + result.stderr
    assert result.returncode != 0
    assert b"@" not in output
    assert FAKE_NAME.encode() not in output
    assert b"RuntimeError (message hidden" in output


def test_main_fails_when_a_line_was_withheld():
    code = (
        "import logging, sys; from collector import main as m; "
        "m.run_collector = lambda *a, **k: "
        "logging.getLogger('collector.x').info('jane' + chr(64) + 'example.com'); "
        "sys.exit(m.main(['--fixtures']))"
    )
    result = run_py("-c", code)
    assert result.returncode == 1
    assert b"@" not in result.stdout + result.stderr


def test_describe_error_gives_type_and_status_only():
    class Response:
        status_code = 429

    class FakeHTTPError(Exception):
        response = Response()

    text = safelog.describe_error(FakeHTTPError(f"{FAKE_NAME} {FAKE_EMAIL}"))
    assert text == "FakeHTTPError status=429"


def test_guard_passes_clean_lines():
    out = io.StringIO()
    code = guard(io.BytesIO(b"source=hn fetched=3\nsource=remoteok fetched=9\n"), out)
    assert code == 0
    assert out.getvalue() == "source=hn fetched=3\nsource=remoteok fetched=9\n"


def test_guard_withholds_and_fails():
    out = io.StringIO()
    stream = io.BytesIO(f"ok line\nmail {FAKE_EMAIL}\nlast line\n".encode())
    code = guard(stream, out)
    assert code == 1
    assert "@" not in out.getvalue()
    assert "ok line" in out.getvalue() and "last line" in out.getvalue()


def test_guard_as_a_pipe():
    result = run_py("-m", "collector.log_guard", stdin=f"a\n{FAKE_EMAIL}\n".encode())
    assert result.returncode == 1
    assert b"@" not in result.stdout
