"""Explicit, backed-up, verified and idempotent legacy SQLite migration.

The source database is opened read-only and is never modified or deleted.  A
content-addressed backup is created next to the target, the target import runs
in one transaction, and counts/checksums are verified before commit.  Legacy
rows are labelled ``unknown`` provenance rather than being relabelled mock or
live.
"""
from __future__ import annotations

import json
import os
import sqlite3
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

from sentifox.adapters import database
from sentifox.core import config as app_config
from sentifox.core.errors import MigrationError, MigrationVerificationError
from sentifox.core.serialization import jsonable, sha256_file, stable_checksum, utc_now_iso

LEGACY_TABLES = ("posts", "graph_edges", "alerts")
POST_COMPARE_COLUMNS = (
    "post_id",
    "platform",
    "author",
    "author_id",
    "content",
    "url",
    "created_at",
    "publish_time",
    "sentiment_label",
    "sentiment_score",
    "topic_id",
    "keywords",
    "likes",
    "comments",
    "reposts",
)


@dataclass
class MigrationReport:
    status: str
    source_path: str
    target_path: str
    backup_path: str = ""
    source_sha256_before: str = ""
    source_sha256_after: str = ""
    backup_sha256: str = ""
    source_counts: Dict[str, int] = field(default_factory=dict)
    target_counts: Dict[str, int] = field(default_factory=dict)
    inserted: Dict[str, int] = field(default_factory=dict)
    skipped: Dict[str, int] = field(default_factory=dict)
    source_checksums: Dict[str, str] = field(default_factory=dict)
    source_checksums_after: Dict[str, str] = field(default_factory=dict)
    migrated_checksums: Dict[str, str] = field(default_factory=dict)
    warnings: List[str] = field(default_factory=list)
    created_at: str = field(default_factory=utc_now_iso)
    dry_run: bool = False

    @property
    def verified(self) -> bool:
        return self.status in ("verified", "noop", "dry-run")

    def to_dict(self) -> Dict[str, Any]:
        payload = jsonable(self)
        payload["verified"] = self.verified
        return payload


class LegacyMigrationService:
    """Migrate a legacy Sentifox SQLite file into the current data directory."""

    def migrate(
        self,
        source: Optional[str] = None,
        *,
        data_dir: Optional[str] = None,
        backup_dir: Optional[str] = None,
        dry_run: bool = False,
    ) -> MigrationReport:
        source_path = Path(source or Path.cwd() / "data" / "sentiment.db").expanduser().resolve()
        target_dir = Path(data_dir or app_config.get_data_dir()).expanduser().resolve()
        target_path = target_dir / "sentiment.db"
        if not source_path.is_file():
            raise MigrationError(f"legacy SQLite source not found: {source_path}")
        if source_path == target_path or (
            target_path.exists() and os.path.samefile(source_path, target_path)
        ):
            raise MigrationError("source and target are the same SQLite file; refusing to migrate")

        source_sha_before = sha256_file(source_path)
        source_conn = self._open_readonly(source_path)
        try:
            source_conn.execute("BEGIN")
            if source_conn.execute("PRAGMA quick_check").fetchone()[0] != "ok":
                raise MigrationVerificationError("source SQLite integrity check failed")
            tables = self._tables(source_conn)
            missing_tables = [name for name in LEGACY_TABLES if name not in tables]
            if len(missing_tables) == len(LEGACY_TABLES):
                raise MigrationError(
                    f"source is not a Sentifox legacy database (missing {', '.join(missing_tables)})"
                )
            source_rows = {
                table: self._read_table(source_conn, table) for table in LEGACY_TABLES if table in tables
            }
            source_checksums = {
                table: stable_checksum(rows) for table, rows in source_rows.items()
            }
            source_counts = {table: len(rows) for table, rows in source_rows.items()}
        finally:
            source_conn.close()

        report = MigrationReport(
            status="dry-run" if dry_run else "pending",
            source_path=str(source_path),
            target_path=str(target_path),
            source_sha256_before=source_sha_before,
            source_sha256_after=source_sha_before,
            source_counts=source_counts,
            source_checksums=source_checksums,
            dry_run=dry_run,
        )
        if dry_run:
            report.target_counts = {}
            report.warnings.append("dry run: no backup, no target writes")
            return report

        backup_path = self._backup(source_path, target_dir, backup_dir, stable_checksum(source_checksums))
        report.backup_path = str(backup_path)
        report.backup_sha256 = sha256_file(backup_path)
        backup_conn = self._open_readonly(backup_path)
        try:
            backed_up = {
                table: stable_checksum(self._read_table(backup_conn, table))
                for table in source_rows
            }
            if backed_up != source_checksums:
                raise MigrationVerificationError("backup snapshot differs from source rows")
        finally:
            backup_conn.close()

        target_dir.mkdir(parents=True, exist_ok=True)
        database.init_db(str(target_path))

        target_conn = sqlite3.connect(str(target_path))
        target_conn.row_factory = sqlite3.Row
        inserted = {"posts": 0, "graph_edges": 0, "alerts": 0}
        skipped = {"posts": 0, "graph_edges": 0, "alerts": 0}
        try:
            target_conn.execute("BEGIN IMMEDIATE")
            self._check_post_conflicts(target_conn, source_rows.get("posts", []))
            inserted["posts"], skipped["posts"] = self._insert_posts(
                target_conn, source_rows.get("posts", []), source_sha_before
            )
            inserted["graph_edges"], skipped["graph_edges"] = self._insert_edges(
                target_conn, source_rows.get("graph_edges", []), source_sha_before
            )
            inserted["alerts"], skipped["alerts"] = self._insert_alerts(
                target_conn, source_rows.get("alerts", [])
            )
            self._verify(
                source_conn_path=source_path,
                source_sha_before=source_sha_before,
                target_conn=target_conn,
                source_rows=source_rows,
            )
            source_sha_after = sha256_file(source_path)
            if source_sha_after != source_sha_before:
                raise MigrationVerificationError(
                    "source SQLite checksum changed during migration; target transaction rolled back"
                )
            target_conn.commit()
        except Exception:
            target_conn.rollback()
            raise
        finally:
            target_conn.close()

        source_sha_after = sha256_file(source_path)
        if source_sha_after != source_sha_before:
            raise MigrationVerificationError("source SQLite checksum changed after migration")

        # Re-open the source and prove its table checksums are unchanged.
        source_conn = self._open_readonly(source_path)
        try:
            source_checksums_after = {
                table: stable_checksum(self._read_table(source_conn, table))
                for table in LEGACY_TABLES
                if table in source_rows
            }
        finally:
            source_conn.close()
        report.source_checksums_after = source_checksums_after
        report.source_sha256_after = source_sha_after
        if source_checksums_after != source_checksums:
            raise MigrationVerificationError("source table checksums changed during migration")

        target_conn = sqlite3.connect(str(target_path))
        target_conn.row_factory = sqlite3.Row
        try:
            report.target_counts = {
                table: int(target_conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0])
                for table in LEGACY_TABLES
            }
            report.migrated_checksums = self._migrated_checksums(target_conn, source_rows)
        finally:
            target_conn.close()

        report.inserted = inserted
        report.skipped = skipped
        total_inserted = sum(inserted.values())
        report.status = "noop" if total_inserted == 0 else "verified"
        if total_inserted == 0:
            report.warnings.append("all legacy rows were already present; migration is idempotent")
        return report

    # ── source helpers ────────────────────────────────────
    @staticmethod
    def _open_readonly(path: Path) -> sqlite3.Connection:
        uri = path.as_uri() + "?mode=ro"
        conn = sqlite3.connect(uri, uri=True)
        conn.row_factory = sqlite3.Row
        return conn

    @staticmethod
    def _tables(conn: sqlite3.Connection) -> set:
        return {
            row[0]
            for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            ).fetchall()
        }

    @staticmethod
    def _columns(conn: sqlite3.Connection, table: str) -> List[str]:
        return [row[1] for row in conn.execute(f"PRAGMA table_info({table})").fetchall()]

    def _read_table(self, conn: sqlite3.Connection, table: str) -> List[Dict[str, Any]]:
        try:
            cursor = conn.execute(f"SELECT * FROM {table} ORDER BY rowid")
        except sqlite3.Error:
            cursor = conn.execute(f"SELECT * FROM {table}")
        return [dict(row) for row in cursor.fetchall()]

    @staticmethod
    def _backup(source: Path, target_dir: Path, backup_dir: Optional[str], digest: str) -> Path:
        directory = Path(backup_dir).expanduser().resolve() if backup_dir else target_dir / "migration-backups"
        directory.mkdir(parents=True, exist_ok=True)
        backup = directory / f"{source.stem}.backup-{digest[:16]}.db"
        if backup.exists():
            return backup  # Caller verifies every table against the snapshot.
        temporary = backup.with_suffix(".tmp")
        original = LegacyMigrationService._open_readonly(source)
        destination = sqlite3.connect(str(temporary))
        try:
            # SQLite's backup API includes committed WAL content. Copying only
            # the main file can silently omit the newest committed rows.
            original.backup(destination)
        finally:
            destination.close()
            original.close()
        temporary.replace(backup)
        return backup

    # ── target writes ─────────────────────────────────────
    def _check_post_conflicts(
        self, conn: sqlite3.Connection, source_posts: Sequence[Dict[str, Any]]
    ) -> None:
        if not source_posts:
            return
        ids = [str(row.get("post_id")) for row in source_posts]
        existing: Dict[str, Dict[str, Any]] = {}
        for start in range(0, len(ids), 500):
            chunk = ids[start:start + 500]
            placeholders = ",".join("?" * len(chunk))
            for row in conn.execute(
                f"SELECT * FROM posts WHERE post_id IN ({placeholders})", chunk
            ).fetchall():
                existing[str(row["post_id"])] = dict(row)
        for row in source_posts:
            post_id = str(row.get("post_id"))
            if post_id not in existing:
                continue
            target = existing[post_id]
            if str(target.get("content")) != str(row.get("content")) or str(target.get("platform")) != str(row.get("platform")):
                raise MigrationVerificationError(
                    f"target already contains a different post for id {post_id}; refusing to overwrite"
                )

    def _insert_posts(
        self,
        conn: sqlite3.Connection,
        rows: Sequence[Dict[str, Any]],
        source_sha: str,
    ) -> Tuple[int, int]:
        columns = [column for column in self._columns(conn, "posts") if column != "id"]
        insert_columns = [column for column in columns if column in POST_COMPARE_COLUMNS]
        inserted = 0
        skipped = 0
        for row in rows:
            values = [row.get(column) for column in insert_columns]
            placeholders = ",".join("?" * len(insert_columns))
            cursor = conn.execute(
                f"INSERT OR IGNORE INTO posts ({','.join(insert_columns)}) VALUES ({placeholders})",
                values,
            )
            if cursor.rowcount > 0:
                inserted += 1
            else:
                skipped += 1
            conn.execute(
                """
                INSERT OR IGNORE INTO data_provenance
                    (kind, key, source_kind, run_id, adapter, extra)
                VALUES ('post', ?, 'unknown', ?, 'legacy-sqlite', ?)
                """,
                (
                    str(row.get("post_id")),
                    f"legacy-{source_sha[:12]}",
                    json.dumps(
                        {"legacy_import": True, "source_sha256": source_sha},
                        ensure_ascii=False,
                        sort_keys=True,
                    ),
                ),
            )
        return inserted, skipped

    def _insert_edges(
        self,
        conn: sqlite3.Connection,
        rows: Sequence[Dict[str, Any]],
        source_sha: str,
    ) -> Tuple[int, int]:
        columns = [column for column in self._columns(conn, "graph_edges") if column != "id"]
        inserted = 0
        skipped = 0
        for row in rows:
            values = [row.get(column) for column in columns]
            placeholders = ",".join("?" * len(columns))
            cursor = conn.execute(
                f"INSERT OR IGNORE INTO graph_edges ({','.join(columns)}) VALUES ({placeholders})",
                values,
            )
            if cursor.rowcount > 0:
                inserted += 1
            else:
                skipped += 1
            key = f"{row.get('source_id') or ''}|{row.get('target_id') or ''}|{row.get('relation_type') or ''}"
            conn.execute(
                """
                INSERT OR IGNORE INTO data_provenance
                    (kind, key, source_kind, run_id, adapter, extra)
                VALUES ('edge', ?, 'unknown', ?, 'legacy-sqlite', ?)
                """,
                (
                    key,
                    f"legacy-{source_sha[:12]}",
                    json.dumps(
                        {"legacy_import": True, "source_sha256": source_sha},
                        ensure_ascii=False,
                        sort_keys=True,
                    ),
                ),
            )
        return inserted, skipped

    def _insert_alerts(
        self, conn: sqlite3.Connection, rows: Sequence[Dict[str, Any]]
    ) -> Tuple[int, int]:
        columns = [column for column in self._columns(conn, "alerts") if column != "id"]
        # Match occurrences of the complete payload, not merely alert labels.
        # Existing occurrences satisfy a rerun; repeated source rows still each
        # require their own target row.
        existing = Counter(
            tuple(row[column] for column in columns)
            for row in conn.execute("SELECT * FROM alerts").fetchall()
        )
        seen = Counter()
        inserted = 0
        skipped = 0
        for row in rows:
            key = tuple(row.get(column) for column in columns)
            seen[key] += 1
            if seen[key] <= existing[key]:
                skipped += 1
                continue
            values = list(key)
            placeholders = ",".join("?" * len(columns))
            conn.execute(
                f"INSERT INTO alerts ({','.join(columns)}) VALUES ({placeholders})", values
            )
            inserted += 1
        return inserted, skipped

    # ── verification ──────────────────────────────────────
    def _verify(
        self,
        *,
        source_conn_path: Path,
        source_sha_before: str,
        target_conn: sqlite3.Connection,
        source_rows: Dict[str, List[Dict[str, Any]]],
    ) -> None:
        if sha256_file(source_conn_path) != source_sha_before:
            raise MigrationVerificationError("source changed while the target transaction was open")
        target_posts = {
            str(row["post_id"]): dict(row)
            for row in target_conn.execute("SELECT * FROM posts").fetchall()
        }
        for row in source_rows.get("posts", []):
            post_id = str(row.get("post_id"))
            if post_id not in target_posts:
                raise MigrationVerificationError(f"post {post_id} missing from target")
            target = target_posts[post_id]
            for column in POST_COMPARE_COLUMNS:
                if column in row and str(target.get(column)) != str(row.get(column)):
                    raise MigrationVerificationError(
                        f"post {post_id} column {column} differs after migration"
                    )
        target_edges = {
            (str(row["source_id"]), str(row["target_id"]), str(row["relation_type"])): dict(row)
            for row in target_conn.execute("SELECT * FROM graph_edges").fetchall()
        }
        for row in source_rows.get("graph_edges", []):
            key = (str(row.get("source_id")), str(row.get("target_id")), str(row.get("relation_type")))
            if key not in target_edges:
                raise MigrationVerificationError(f"edge {key} missing from target")
            for column, value in row.items():
                if column != "id" and str(target_edges[key].get(column)) != str(value):
                    raise MigrationVerificationError(f"edge {key} column {column} differs after migration")
        source_alerts = source_rows.get("alerts", [])
        alert_columns = sorted({key for row in source_alerts for key in row if key != "id"})
        target_alerts = [dict(row) for row in target_conn.execute("SELECT * FROM alerts")]
        required_alerts = Counter(
            tuple(row.get(column) for column in alert_columns) for row in source_alerts
        )
        actual_alerts = Counter(
            tuple(row.get(column) for column in alert_columns) for row in target_alerts
        )
        if required_alerts - actual_alerts:
            raise MigrationVerificationError("alert payload or multiplicity differs after migration")
        # Check logical contents before commit, including WAL-only changes.
        original = self._open_readonly(source_conn_path)
        try:
            original.execute("BEGIN")
            for table, rows in source_rows.items():
                if stable_checksum(self._read_table(original, table)) != stable_checksum(rows):
                    raise MigrationVerificationError("source rows changed during migration")
        finally:
            original.close()

    def _migrated_checksums(
        self, conn: sqlite3.Connection, source_rows: Dict[str, List[Dict[str, Any]]]
    ) -> Dict[str, str]:
        post_ids = {str(row.get("post_id")) for row in source_rows.get("posts", [])}
        edge_keys = {
            (str(row.get("source_id")), str(row.get("target_id")), str(row.get("relation_type")))
            for row in source_rows.get("graph_edges", [])
        }
        posts = []
        for row in conn.execute("SELECT * FROM posts").fetchall():
            item = dict(row)
            if str(item.get("post_id")) in post_ids:
                posts.append({column: item.get(column) for column in POST_COMPARE_COLUMNS})
        edges = [
            {
                "source_id": row["source_id"],
                "target_id": row["target_id"],
                "relation_type": row["relation_type"],
                "timestamp": row["timestamp"],
                "weight": row["weight"],
                "platform": row["platform"],
            }
            for row in conn.execute("SELECT * FROM graph_edges").fetchall()
            if (str(row["source_id"]), str(row["target_id"]), str(row["relation_type"])) in edge_keys
        ]
        posts.sort(key=lambda item: str(item.get("post_id")))
        edges.sort(
            key=lambda item: (
                str(item["source_id"]),
                str(item["target_id"]),
                str(item["relation_type"]),
            )
        )
        return {"posts": stable_checksum(posts), "graph_edges": stable_checksum(edges)}


__all__ = ["MigrationReport", "LegacyMigrationService"]
