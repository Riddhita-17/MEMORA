"""SQLite online hot backup and verification utility for MEMORA Unified.

Uses SQLite's online backup API (sqlite3.Connection.backup) to create
consistent point-in-time snapshots of live databases without blocking readers
or writers. Supports integrity verification and sidecar SHA-256 checksums.
"""

from __future__ import annotations

import argparse
import hashlib
import sqlite3
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

_DEFAULT_DB_PATH = Path(__file__).resolve().parent.parent / "instance" / "memora_accounts.db"


def compute_sha256(file_path: Path) -> str:
    """Compute the SHA-256 hex digest of a file in chunks."""
    hasher = hashlib.sha256()
    with file_path.open("rb") as f:
        while chunk := f.read(65536):
            hasher.update(chunk)
    return hasher.hexdigest()


def backup_database(
    source_path: Path | None = None,
    backup_dir: Path | None = None,
    pages_per_step: int = 100,
) -> tuple[Path, str]:
    """Create a consistent online hot backup using SQLite's backup API.

    Returns (backup_file_path, sha256_checksum).
    """
    src = (source_path or _DEFAULT_DB_PATH).resolve()
    if not src.is_file():
        raise FileNotFoundError(f"Source database file not found: {src}")

    target_dir = (backup_dir or (src.parent / "backups")).resolve()
    target_dir.mkdir(parents=True, exist_ok=True)

    timestamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    backup_name = f"{src.stem}_{timestamp}.db"
    dest = target_dir / backup_name

    # Open source in read-only URI mode to avoid taking write locks
    src_uri = f"file:{src.as_posix()}?mode=ro"
    con_src = sqlite3.connect(src_uri, uri=True)
    con_dest = sqlite3.connect(dest.as_posix())

    try:
        con_src.backup(con_dest, pages=pages_per_step)
    finally:
        con_dest.close()
        con_src.close()

    checksum = compute_sha256(dest)
    sidecar_path = dest.with_name(f"{backup_name}.sha256")
    sidecar_path.write_text(f"{checksum}  {backup_name}\n", encoding="utf-8")

    return dest, checksum


def _table_counts(conn: sqlite3.Connection) -> dict[str, int]:
    """Query row counts for all user tables in a SQLite database connection."""
    cur = conn.cursor()
    cur.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")
    tables = [row[0] for row in cur.fetchall()]
    counts: dict[str, int] = {}
    for table in sorted(tables):
        cur.execute(f'SELECT COUNT(*) FROM "{table}"')
        counts[table] = int(cur.fetchone()[0])
    cur.close()
    return counts


def verify_backup(
    backup_path: Path,
    reference_path: Path | None = None,
) -> dict[str, Any]:
    """Verify integrity and row consistency of a SQLite database backup.

    Performs:
    1. Checksum verification if .sha256 sidecar is present.
    2. PRAGMA integrity_check on the backup database.
    3. Row count comparison against the live reference database (if provided).
    """
    bk = backup_path.resolve()
    if not bk.is_file():
        raise FileNotFoundError(f"Backup file not found: {bk}")

    current_checksum = compute_sha256(bk)
    sidecar = bk.with_name(f"{bk.name}.sha256")
    checksum_valid: bool | None = None
    if sidecar.is_file():
        expected = sidecar.read_text(encoding="utf-8").strip().split()[0]
        checksum_valid = (current_checksum.lower() == expected.lower())
        if not checksum_valid:
            raise ValueError(f"Backup checksum mismatch: expected {expected}, got {current_checksum}")

    # Inspect backup integrity
    con_bk = sqlite3.connect(f"file:{bk.as_posix()}?mode=ro", uri=True)
    try:
        cur = con_bk.cursor()
        cur.execute("PRAGMA integrity_check")
        integrity_rows = cur.fetchall()
        cur.close()

        integrity_ok = len(integrity_rows) == 1 and integrity_rows[0][0].lower() == "ok"
        if not integrity_ok:
            messages = [r[0] for r in integrity_rows]
            raise ValueError(f"Integrity check failed: {messages}")

        backup_counts = _table_counts(con_bk)
    finally:
        con_bk.close()

    reference_counts: dict[str, int] | None = None
    counts_matched: bool | None = None
    if reference_path is not None and reference_path.is_file():
        con_ref = sqlite3.connect(f"file:{reference_path.resolve().as_posix()}?mode=ro", uri=True)
        try:
            reference_counts = _table_counts(con_ref)
        finally:
            con_ref.close()
        counts_matched = (backup_counts == reference_counts)
        if not counts_matched:
            raise ValueError(
                f"Row count mismatch between reference and backup: "
                f"ref={reference_counts}, backup={backup_counts}"
            )

    return {
        "status": "verified",
        "backup_path": str(bk),
        "checksum": current_checksum,
        "checksum_sidecar_verified": checksum_valid,
        "integrity_check": "ok",
        "table_counts": backup_counts,
        "reference_matched": counts_matched,
    }


def restore_to_verification_target(
    backup_path: Path,
    target_path: Path,
    overwrite: bool = False,
) -> dict[str, Any]:
    """Safely restore a verified backup to a designated separate verification target.

    SAFETY RULE: Refuses to overwrite any existing file unless overwrite=True,
    and should NEVER be targeted at the live production database automatically.
    """
    if target_path.exists() and not overwrite:
        raise FileExistsError(
            f"Target path already exists: {target_path}. "
            "Automated restoration over existing files is blocked for safety."
        )

    # First verify the backup itself
    verify_result = verify_backup(backup_path)

    target_path.parent.mkdir(parents=True, exist_ok=True)
    con_src = sqlite3.connect(f"file:{backup_path.resolve().as_posix()}?mode=ro", uri=True)
    con_dest = sqlite3.connect(target_path.resolve().as_posix())
    try:
        con_src.backup(con_dest)
    finally:
        con_dest.close()
        con_src.close()

    # Verify the restored copy
    restored_verification = verify_backup(target_path)
    return {
        "status": "restored_and_verified",
        "source_backup": str(backup_path),
        "restored_target": str(target_path),
        "table_counts": restored_verification["table_counts"],
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="MEMORA SQLite Online Backup & Verification Tool")
    subparsers = parser.add_subparsers(dest="command", required=True)

    backup_parser = subparsers.add_parser("backup", help="Create a live online backup of the database")
    backup_parser.add_argument("--source", type=Path, default=_DEFAULT_DB_PATH, help="Source database path")
    backup_parser.add_argument("--backup-dir", type=Path, default=None, help="Directory to store backups")

    verify_parser = subparsers.add_parser("verify", help="Verify integrity of an existing backup file")
    verify_parser.add_argument("backup_path", type=Path, help="Path to backup .db file")
    verify_parser.add_argument("--reference", type=Path, default=_DEFAULT_DB_PATH, help="Live database for comparison")

    args = parser.parse_args()

    if args.command == "backup":
        dest, checksum = backup_database(args.source, args.backup_dir)
        print(f"Backup created successfully: {dest}")
        print(f"SHA-256 Checksum: {checksum}")
        verification = verify_backup(dest, reference_path=args.source)
        print(f"Verification: {verification['integrity_check']} (tables: {verification['table_counts']})")
        return 0

    if args.command == "verify":
        ref = args.reference if args.reference.is_file() else None
        res = verify_backup(args.backup_path, reference_path=ref)
        print(f"Backup verified: {res['backup_path']}")
        print(f"Integrity check: {res['integrity_check']}")
        print(f"Tables: {res['table_counts']}")
        return 0

    return 1


if __name__ == "__main__":
    sys.exit(main())
