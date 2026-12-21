from __future__ import annotations

import os
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path
from uuid import uuid4


def create_sqlite_backup(
    database_path: str | Path,
    backup_directory: str | Path,
    retention_days: int = 14,
    now: datetime | None = None,
) -> Path:
    source_path = Path(database_path).expanduser().resolve()
    target_dir = Path(backup_directory).expanduser().resolve()
    if retention_days < 1:
        raise ValueError("retention_days must be at least one")
    if not source_path.is_file():
        raise FileNotFoundError("The configured SQLite database does not exist")
    target_dir.mkdir(parents=True, exist_ok=True)
    timestamp = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    name = "ai-agent-world-" + timestamp.strftime("%Y%m%dT%H%M%S%fZ") + ".sqlite3"
    destination = target_dir / name
    temporary = target_dir / (name + ".tmp")
    if destination == source_path or temporary == source_path:
        raise ValueError("Backup destination must differ from the live database")

    source = sqlite3.connect(f"file:{source_path}?mode=ro", uri=True, timeout=30)
    target = sqlite3.connect(temporary, timeout=30)
    try:
        source.backup(target)
        check = target.execute("PRAGMA integrity_check").fetchone()
        if not check or check[0] != "ok":
            raise RuntimeError("SQLite backup integrity check failed")
        target.commit()
    except Exception:
        target.close()
        source.close()
        temporary.unlink(missing_ok=True)
        raise
    else:
        target.close()
        source.close()

    os.chmod(temporary, 0o600)
    os.replace(temporary, destination)

    cutoff = timestamp - timedelta(days=retention_days)
    for old_backup in target_dir.glob("ai-agent-world-*.sqlite3"):
        if old_backup == destination:
            continue
        try:
            modified = datetime.fromtimestamp(old_backup.stat().st_mtime, timezone.utc)
            if modified < cutoff:
                old_backup.unlink()
        except FileNotFoundError:
            continue
    return destination


def restore_sqlite_backup(
    backup_path: str | Path,
    destination_path: str | Path,
    overwrite: bool = False,
) -> Path:
    source_path = Path(backup_path).expanduser().resolve()
    destination = Path(destination_path).expanduser().resolve()
    if not source_path.is_file():
        raise FileNotFoundError("The selected SQLite backup does not exist")
    if source_path == destination:
        raise ValueError("Restore source and destination must differ")
    if destination.exists() and not overwrite:
        raise FileExistsError("Destination exists; pass explicit overwrite confirmation to replace it")

    source = sqlite3.connect(f"file:{source_path}?mode=ro", uri=True, timeout=30)
    try:
        integrity = source.execute("PRAGMA integrity_check").fetchone()
        if not integrity or integrity[0] != "ok":
            raise RuntimeError("The selected backup failed its integrity check")
        destination.parent.mkdir(parents=True, exist_ok=True)
        temporary = destination.parent / (destination.name + "." + uuid4().hex + ".restore.tmp")
        target = sqlite3.connect(temporary, timeout=30)
        try:
            source.backup(target)
            copied_integrity = target.execute("PRAGMA integrity_check").fetchone()
            if not copied_integrity or copied_integrity[0] != "ok":
                raise RuntimeError("The restored database failed its integrity check")
            target.commit()
        except Exception:
            target.close()
            temporary.unlink(missing_ok=True)
            raise
        else:
            target.close()
    finally:
        source.close()

    os.chmod(temporary, 0o600)
    os.replace(temporary, destination)
    return destination
