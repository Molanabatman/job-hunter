"""Output guard for public run logs.

The workflows run:  python -m collector.main 2>&1 | python -m collector.log_guard

Every line is echoed unless it contains an at-sign. Such a line is replaced by a
notice, and the guard exits with status 1 at the end, so the run fails and the
leak gets fixed. This catches what the in-process logger cannot, such as a
library that prints straight to stdout.
"""

from __future__ import annotations

import sys
from typing import BinaryIO, TextIO

from collector.log import WITHHELD_NOTICE

AT_SIGNS_UTF8 = (b"@", "＠".encode("utf-8"))


def guard(source: BinaryIO, sink: TextIO) -> int:
    withheld = 0
    for raw in source:
        if any(sign in raw for sign in AT_SIGNS_UTF8):
            withheld += 1
            sink.write(WITHHELD_NOTICE + "\n")
        else:
            sink.write(raw.decode("utf-8", errors="replace").rstrip("\r\n") + "\n")
        sink.flush()
    if withheld:
        sink.write(f"[log-safety] {withheld} line(s) withheld. Failing the run.\n")
        sink.flush()
        return 1
    return 0


def main() -> int:
    return guard(sys.stdin.buffer, sys.stdout)


if __name__ == "__main__":
    sys.exit(main())
