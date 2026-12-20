"""Check the owner's projects file and load it into the database (owner_projects).

    .venv/Scripts/python scripts/load_projects.py            # check, then load if approved
    .venv/Scripts/python scripts/load_projects.py --check    # check only, nothing written

Reads the git-ignored private/projects.yaml (format: config/projects.example.yaml). The file
is loaded only when it says `approved: true`: the owner confirms every line is true first.
The database then holds exactly the file's projects (removed ones are deleted).
Prints counts and ids only, never the private text.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from collector.config import load_dotenv  # noqa: E402
from collector.pipeline.leads import LeadConfig  # noqa: E402
from collector.projects import ProjectsFileError, load_file  # noqa: E402

DEFAULT = ROOT / "private" / "projects.yaml"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="load_projects")
    parser.add_argument("--check", action="store_true", help="check the file only")
    parser.add_argument("--file", type=Path, default=DEFAULT)
    args = parser.parse_args(argv)

    kinds = set(LeadConfig.load().work_kinds)
    try:
        approved, projects = load_file(args.file, kinds)
    except ProjectsFileError as exc:
        print(f"projects file: {exc}")
        return 1
    print(f"projects file ok: {len(projects)} projects ({', '.join(p.id for p in projects)})")
    if args.check:
        return 0
    if not approved:
        print("not loaded: the file does not say 'approved: true' yet")
        return 1

    load_dotenv()
    from collector.db import Supabase

    db = Supabase.from_env()
    try:
        stored = db.rpc("replace_owner_projects", {"p_rows": [p.row() for p in projects]})
    finally:
        db.close()
    print(f"loaded: the database now holds {stored} projects")
    return 0


if __name__ == "__main__":
    sys.exit(main())
