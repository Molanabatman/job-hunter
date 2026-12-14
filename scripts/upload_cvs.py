"""Upload every PDF in cvs/ to the private Supabase bucket "cvs" (overwrites).

    python scripts/upload_cvs.py

Prints counts only.
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from collector.config import load_dotenv  # noqa: E402
from collector.db import Supabase  # noqa: E402


def main() -> int:
    load_dotenv()
    pdfs = sorted(p for p in (ROOT / "cvs").glob("*.pdf") if p.is_file())
    if not pdfs:
        print("no PDFs found in cvs/")
        return 1
    db = Supabase.from_env()
    try:
        for pdf in pdfs:
            db.upload("cvs", pdf.name, pdf.read_bytes(), "application/pdf")
    finally:
        db.close()
    print(f"uploaded {len(pdfs)} CVs to the private bucket")
    return 0


if __name__ == "__main__":
    sys.exit(main())
