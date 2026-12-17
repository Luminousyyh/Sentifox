from pathlib import Path
import sqlite3

import pytest

from sentifox.adapters import database
from sentifox.services.migration_service import LegacyMigrationService
from sentifox.core.errors import MigrationVerificationError


def source_db(path):
    database.init_db(str(path))
    conn = sqlite3.connect(path)
    conn.execute("INSERT INTO posts(post_id,platform,content,url) VALUES ('p','test','legacy','https://example.test')")
    conn.execute("INSERT INTO graph_edges(source_id,target_id,relation_type,weight) VALUES ('a','b','reply',2)")
    conn.execute("INSERT INTO alerts(alert_type,severity,message,details) VALUES ('test','high','alert','details')")
    conn.commit()
    return conn


def test_backed_up_verified_idempotent_and_original_retained(tmp_path):
    source = tmp_path / "legacy.db"
    conn = source_db(source)
    conn.close()
    original = source.read_bytes()
    service = LegacyMigrationService()
    first = service.migrate(str(source), data_dir=str(tmp_path / "target"))
    assert first.verified
    assert source.read_bytes() == original
    assert Path(first.backup_path).exists()
    with sqlite3.connect(first.target_path) as target:
        assert target.execute("SELECT url FROM posts").fetchone()[0] == "https://example.test"
        assert target.execute("SELECT source_kind FROM data_provenance WHERE kind='post'").fetchone()[0] == 'unknown'
    again = service.migrate(str(source), data_dir=str(tmp_path / "target"))
    assert again.status == 'noop'
    assert all(value == 0 for value in again.inserted.values())


def test_wal_backup_contains_committed_rows(tmp_path):
    source = tmp_path / "legacy.db"
    conn = source_db(source)
    try:
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA wal_autocheckpoint=0")
        conn.execute("INSERT INTO posts(post_id,platform,content) VALUES ('wal','test','wal row')")
        conn.commit()
        report = LegacyMigrationService().migrate(str(source), data_dir=str(tmp_path / 'target'))
        with sqlite3.connect(report.backup_path) as backup:
            assert backup.execute("SELECT COUNT(*) FROM posts").fetchone()[0] == 2
    finally:
        conn.close()


def test_conflicting_edges_roll_back_migration(tmp_path):
    source = tmp_path / 'legacy.db'
    source_db(source).close()
    target = tmp_path / 'target' / 'sentiment.db'
    database.init_db(str(target))
    with sqlite3.connect(target) as conn:
        conn.execute("INSERT INTO graph_edges(source_id,target_id,relation_type,weight) VALUES ('a','b','reply',99)")
    with pytest.raises(MigrationVerificationError):
        LegacyMigrationService().migrate(str(source), data_dir=str(target.parent))
    with sqlite3.connect(target) as conn:
        assert conn.execute("SELECT COUNT(*) FROM posts").fetchone()[0] == 0


def test_dry_run_does_not_write_target(tmp_path):
    source = tmp_path / 'legacy.db'
    source_db(source).close()
    target = tmp_path / 'target'
    report = LegacyMigrationService().migrate(str(source), data_dir=str(target), dry_run=True)
    assert report.status == 'dry-run'
    assert not target.exists()
