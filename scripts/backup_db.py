#!/usr/bin/env python
"""Take a consistent backup of the SQLite database.

`cp erp.db backup.db` is NOT safe here. The database runs in WAL mode, so
recently committed transactions can live in `erp.db-wal` and have not yet been
written back into `erp.db`. Copying the main file alone silently produces a
backup that is missing those commits — which is exactly how a "verified" backup
can turn out to predate the change you were protecting against.

`VACUUM INTO` takes a consistent snapshot of the live database, including
everything in the WAL, in a single atomic statement.

    python -m scripts.backup_db                  # timestamped file in data/backups
    python -m scripts.backup_db --label pre-fix  # adds a label to the filename
"""

from __future__ import annotations

import argparse
import sqlite3
import sys
from datetime import UTC, datetime
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_DB = BACKEND_ROOT / "data" / "erp.db"
BACKUP_DIR = BACKEND_ROOT / "data" / "backups"

TABLES = ("projects", "floors", "flats", "doors", "frames", "users", "products")


def counts(path: Path) -> dict[str, int]:
    conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    try:
        result = {}
        for table in TABLES:
            try:
                result[table] = conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
            except sqlite3.OperationalError:
                pass  # table not present in older snapshots
        return result
    finally:
        conn.close()


def backup(db_path: Path, label: str | None) -> Path:
    if not db_path.exists():
        raise SystemExit(f"No database at {db_path}")

    BACKUP_DIR.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(UTC).strftime("%Y%m%d-%H%M%S")
    name = f"erp-{stamp}{'-' + label if label else ''}.db"
    target = BACKUP_DIR / name
    if target.exists():
        raise SystemExit(f"Refusing to overwrite {target}")

    conn = sqlite3.connect(db_path)
    try:
        # Single atomic snapshot, WAL contents included.
        conn.execute("VACUUM INTO ?", (str(target),))
    finally:
        conn.close()

    before, after = counts(db_path), counts(target)
    if before != after:
        target.unlink(missing_ok=True)
        raise SystemExit(f"Backup verification failed: {before} != {after}")

    integrity = sqlite3.connect(f"file:{target}?mode=ro", uri=True)
    try:
        status = integrity.execute("PRAGMA integrity_check").fetchone()[0]
    finally:
        integrity.close()
    if status != "ok":
        target.unlink(missing_ok=True)
        raise SystemExit(f"Backup failed integrity_check: {status}")

    return target


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", type=Path, default=DEFAULT_DB)
    parser.add_argument("--label", default=None, help="suffix for the filename")
    args = parser.parse_args()

    target = backup(args.db, args.label)
    rows = counts(target)
    print(f"Wrote {target}")
    print(f"  {target.stat().st_size:,} bytes | integrity ok")
    print("  " + "  ".join(f"{t}={n}" for t, n in rows.items()))
    return 0


if __name__ == "__main__":
    sys.exit(main())
