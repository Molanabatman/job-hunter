"""Load the company board list (config/ats_seed.yaml) into the ats_boards table.

    python scripts/seed_boards.py

Boards already in the table are left as they are (their poll times, failure
counts and on/off switch are kept). Prints counts only.
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from collector.config import load_dotenv  # noqa: E402
from collector.db import Supabase  # noqa: E402
from collector.main import seed_boards  # noqa: E402
from collector.pipeline.store import SupabaseStore  # noqa: E402


def main() -> int:
    load_dotenv()
    rows = seed_boards()
    if not rows:
        print("no boards in config/ats_seed.yaml")
        return 1
    db = Supabase.from_env()
    try:
        store = SupabaseStore(db)
        before = len(store.board_slugs())
        store.add_boards(rows)
        after = len(store.board_slugs())
    finally:
        db.close()
    print(f"boards in the seed list: {len(rows)}; in the table before: {before}, after: {after}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
