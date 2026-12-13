"""Consistent backup of the SQLite database (safe while the bot is running).

Usage: python scripts/backup_sqlite.py
Keeps the 14 newest backups in ./backups.
For PostgreSQL use pg_dump (see README).
"""

from __future__ import annotations

import sqlite3
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.core.config import get_database_url  # noqa: E402

KEEP = 14


def main() -> None:
    url = get_database_url()
    if not url.startswith("sqlite"):
        sys.exit("DATABASE_URL is not SQLite - use pg_dump for PostgreSQL.")
    source = Path(url.split("///", 1)[-1])
    if not source.is_absolute():
        source = ROOT / source
    if not source.exists():
        sys.exit(f"database not found: {source}")

    backup_dir = ROOT / "backups"
    backup_dir.mkdir(exist_ok=True)
    target = backup_dir / f"kiut_{datetime.now():%Y%m%d_%H%M%S}.db"

    with sqlite3.connect(source) as src, sqlite3.connect(target) as dst:
        src.backup(dst)
    print(f"backup written: {target}")

    backups = sorted(backup_dir.glob("kiut_*.db"))
    for old in backups[:-KEEP]:
        old.unlink()


if __name__ == "__main__":
    main()
