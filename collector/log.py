"""Logging that is safe for public run logs.

The collector runs on GitHub Actions in a public repo, so its logs are public.

Rules for every module:
- Log counts and source names only. Never an email address, a person's name,
  a post, a draft or a secret.
- Never log str(exc) or an exception's args: messages can carry post data.
  Use describe_error(exc), which gives the type and an HTTP status only.
- Get loggers with logging.getLogger("collector.<module>").

Safety nets, in case a rule is broken anyway:
- Any formatted log line that contains an at-sign is withheld and counted.
  main() fails the run when anything was withheld, so a leak is noticed.
- Tracebacks are printed without the exception message.
- In CI, all output also passes through collector.log_guard.
"""

from __future__ import annotations

import logging
import os
import sys
import threading
import traceback
from types import TracebackType

AT_SIGNS = ("@", "＠")  # ASCII and full-width
WITHHELD_NOTICE = "[log-safety] line withheld: it contained an at-sign"

# Libraries that log request URLs, headers or bodies at INFO/DEBUG.
NOISY_LOGGERS = (
    "httpx",
    "httpcore",
    "hpack",
    "urllib3",
    "requests",
    "postgrest",
    "supabase",
    "storage3",
    "gotrue",
    "supabase_auth",
    "realtime",
    "jobspy",   # JobSpy (Indeed) logs failed requests' text and job data
)

_withheld = 0
_lock = threading.Lock()


def contains_at_sign(text: str) -> bool:
    return any(sign in text for sign in AT_SIGNS)


def _note_withheld() -> None:
    global _withheld
    with _lock:
        _withheld += 1


def withheld_count() -> int:
    return _withheld


def reset_withheld() -> None:
    """For tests."""
    global _withheld
    with _lock:
        _withheld = 0


def _short_path(filename: str) -> str:
    norm = filename.replace("\\", "/")
    for marker in ("/site-packages/", "/collector/"):
        if marker in norm:
            return marker.strip("/") + "/" + norm.split(marker, 1)[1]
    return os.path.basename(norm)


def safe_traceback(
    exc_type: type[BaseException] | None,
    tb: TracebackType | None,
) -> str:
    """A traceback with file, line and function only. No exception message."""
    name = exc_type.__name__ if exc_type else "Exception"
    lines = [f"{name} (message hidden for log safety)"]
    for frame in traceback.extract_tb(tb)[-10:]:
        lines.append(f"  at {_short_path(frame.filename)}:{frame.lineno} in {frame.name}")
    return "\n".join(lines)


def describe_error(exc: BaseException) -> str:
    """A log-safe description of an error: its type, plus an HTTP status if it has one."""
    parts = [type(exc).__name__]
    response = getattr(exc, "response", None)
    status = getattr(response, "status_code", None) or getattr(exc, "status_code", None)
    if isinstance(status, int):
        parts.append(f"status={status}")
    return " ".join(parts)


class SafeFormatter(logging.Formatter):
    def formatException(self, ei) -> str:  # noqa: N802 (logging's name)
        exc_type, _exc, tb = ei
        return safe_traceback(exc_type, tb)

    def formatStack(self, stack_info: str) -> str:  # noqa: N802
        return "(stack hidden for log safety)"

    def format(self, record: logging.LogRecord) -> str:
        try:
            text = super().format(record)
        except Exception:  # a bad format string must not leak or crash
            text = f"{record.levelname} {record.name}: (unformattable log record)"
        if contains_at_sign(text):
            _note_withheld()
            return WITHHELD_NOTICE
        return text


def _safe_excepthook(
    exc_type: type[BaseException],
    exc: BaseException,
    tb: TracebackType | None,
) -> None:
    sys.stderr.write("Unhandled error. " + safe_traceback(exc_type, tb) + "\n")


def _safe_thread_excepthook(args: threading.ExceptHookArgs) -> None:
    thread = args.thread.name if args.thread else "?"
    sys.stderr.write(
        f"Unhandled error in thread {thread}. "
        + safe_traceback(args.exc_type, args.exc_traceback)
        + "\n"
    )


def setup_logging(level: int = logging.INFO) -> None:
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(SafeFormatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
    root = logging.getLogger()
    root.handlers[:] = [handler]
    root.setLevel(level)
    for name in NOISY_LOGGERS:
        logging.getLogger(name).setLevel(logging.WARNING)
    logging.captureWarnings(True)  # warnings go through the safe formatter too
    sys.excepthook = _safe_excepthook
    threading.excepthook = _safe_thread_excepthook
