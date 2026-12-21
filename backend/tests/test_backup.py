from datetime import datetime, timedelta, timezone
import sqlite3

import pytest

from app.backup import create_sqlite_backup, restore_sqlite_backup


def test_sqlite_backup_preserves_data_and_checks_integrity(tmp_path) -> None:
    database = tmp_path / "live.sqlite3"
    connection = sqlite3.connect(database)
    connection.execute("CREATE TABLE sample (value TEXT NOT NULL)")
    connection.execute("INSERT INTO sample(value) VALUES('preserved')")
    connection.commit()
    connection.close()

    backup = create_sqlite_backup(database, tmp_path / "backups")
    copied = sqlite3.connect(backup)
    assert copied.execute("SELECT value FROM sample").fetchone()[0] == "preserved"
    assert copied.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
    copied.close()
    assert backup.stat().st_mode & 0o777 == 0o600


def test_sqlite_backup_rejects_missing_database_and_invalid_retention(tmp_path) -> None:
    with pytest.raises(FileNotFoundError):
        create_sqlite_backup(tmp_path / "missing.sqlite3", tmp_path / "backups")
    database = tmp_path / "live.sqlite3"
    sqlite3.connect(database).close()
    with pytest.raises(ValueError):
        create_sqlite_backup(database, tmp_path / "backups", retention_days=0)


def test_sqlite_backup_removes_expired_backups_only_after_success(tmp_path) -> None:
    database = tmp_path / "live.sqlite3"
    sqlite3.connect(database).close()
    backup_dir = tmp_path / "backups"
    backup_dir.mkdir()
    expired = backup_dir / "ai-agent-world-expired.sqlite3"
    expired.write_bytes(b"old")
    old_time = (datetime.now(timezone.utc) - timedelta(days=30)).timestamp()
    import os
    os.utime(expired, (old_time, old_time))

    current = create_sqlite_backup(database, backup_dir, retention_days=14)
    assert current.exists()
    assert not expired.exists()


def test_sqlite_restore_verifies_backup_and_requires_overwrite_confirmation(tmp_path) -> None:
    database = tmp_path / "live.sqlite3"
    connection = sqlite3.connect(database)
    connection.execute("CREATE TABLE sample (value TEXT NOT NULL)")
    connection.execute("INSERT INTO sample(value) VALUES('restored')")
    connection.commit()
    connection.close()

    backup = create_sqlite_backup(database, tmp_path / "backups")
    restored_path = tmp_path / "recovered" / "restored.sqlite3"
    restored = restore_sqlite_backup(backup, restored_path)
    copied = sqlite3.connect(restored)
    assert copied.execute("SELECT value FROM sample").fetchone()[0] == "restored"
    assert copied.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
    copied.close()

    with pytest.raises(FileExistsError):
        restore_sqlite_backup(backup, restored_path)
    replace = restore_sqlite_backup(backup, restored_path, overwrite=True)
    assert replace == restored_path


def test_sqlite_restore_rejects_corrupt_backup(tmp_path) -> None:
    corrupt = tmp_path / "corrupt.sqlite3"
    corrupt.write_bytes(b"not a sqlite database")
    with pytest.raises(sqlite3.DatabaseError):
        restore_sqlite_backup(corrupt, tmp_path / "restored.sqlite3")
