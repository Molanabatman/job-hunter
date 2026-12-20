"""Send one test alert to the owner's phone through ntfy.

    .venv/Scripts/python scripts/ntfy_test.py

The first time, it makes a long random topic name and adds it to .env as NTFY_TOPIC.
Open .env, copy that value and subscribe to it in the ntfy app (server: ntfy.sh).
The topic name is a secret: this script never prints it.
"""

from __future__ import annotations

import secrets
import string
import sys
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from collector.alerts import AlertError, Ntfy  # noqa: E402
from collector.config import load_dotenv  # noqa: E402

ENV = ROOT / ".env"
TOPIC_LENGTH = 24  # lowercase letters and digits: about 124 bits, easy to type on a phone


def ensure_topic() -> bool:
    """Add NTFY_TOPIC to .env when it is missing. True when a new one was made."""
    text = ENV.read_text(encoding="utf-8") if ENV.exists() else ""
    if any(line.strip().startswith("NTFY_TOPIC=") for line in text.splitlines()):
        return False
    alphabet = string.ascii_lowercase + string.digits
    topic = "".join(secrets.choice(alphabet) for _ in range(TOPIC_LENGTH))
    with ENV.open("a", encoding="utf-8") as f:
        if text and not text.endswith("\n"):
            f.write("\n")
        f.write(f"NTFY_TOPIC={topic}\n")
    return True


def main() -> int:
    if ensure_topic():
        print("A new NTFY_TOPIC was added to .env. Subscribe to it in the ntfy app, then run this again.")
        return 0
    load_dotenv()
    ntfy = Ntfy.from_env()
    if ntfy is None:
        print("NTFY_TOPIC is empty in .env.")
        return 2
    with httpx.Client() as client:
        try:
            ntfy.publish(client, "Job Hunter test", "If you can read this, phone alerts work.",
                         tags=["white_check_mark"], priority=4)
        except AlertError as exc:
            print(f"Not sent: {exc}")
            return 1
    print("Test alert sent. It should be on your phone within a minute.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
