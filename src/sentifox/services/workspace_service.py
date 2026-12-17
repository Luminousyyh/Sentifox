"""Scoped storage and report access shared by the console and Web.

Reads use an explicit SQLite path and never create a workspace. Optional
online integrations are imported only after checking the requested mode.
"""
from __future__ import annotations

import json
import sqlite3
from collections import Counter
from contextlib import contextmanager
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from sentifox.core.contracts import RunConfig
from sentifox.core.errors import OfflineUnavailableError


class WorkspaceService:
    def __init__(self, config: RunConfig):
        self.config = config
        self.data_dir = Path(config.data_dir).expanduser().resolve()
        self.db_path = self.data_dir / "sentiment.db"

    @contextmanager
    def _connection(self, *, write=False):
        if not self.db_path.is_file():
            yield None
            return
        uri = self.db_path.as_uri() + ("?mode=rw" if write else "?mode=ro")
        conn = sqlite3.connect(uri, uri=True)
        conn.row_factory = sqlite3.Row
        try:
            yield conn
        finally:
            conn.close()

    def _tables(self, conn):
        return {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}

    def _time_bounds(self):
        meta = self.config.metadata
        start, end = meta.get("start_time"), meta.get("end_time")
        period = meta.get("time_range", "all")
        if not start and period != "all":
            hours = {"24h": 24, "3d": 72, "7d": 168, "30d": 720}
            if period not in hours:
                raise ValueError(f"unknown time range: {period}")
            now = datetime.fromisoformat(str(self.config.clock)) if self.config.clock else datetime.now()
            start, end = now - timedelta(hours=hours[period]), end or now
        return start, end

    @staticmethod
    def _validate_limit(limit):
        if not isinstance(limit, int) or isinstance(limit, bool) or limit < 0:
            raise ValueError("limit must be a non-negative integer")

    def _where(self):
        conditions, parameters = [], []
        meta = self.config.metadata
        if self.config.platforms:
            conditions.append("p.platform IN (" + ",".join("?" for _ in self.config.platforms) + ")")
            parameters.extend(self.config.platforms)
        start, end = self._time_bounds()
        for field, operator, value in (("publish_time", ">=", start), ("publish_time", "<=", end), ("sentiment_label", "=", meta.get("sentiment"))):
            if value:
                conditions.append(f"datetime(p.{field}) {operator} datetime(?)" if field == "publish_time" else f"p.{field} {operator} ?")
                parameters.append(str(value))
        # source='legacy' means all existing records. A caller may narrow it
        # using source_kind independently of a future pipeline's source.
        source = meta.get("source_kind")
        if source:
            conditions.append("COALESCE(pv.source_kind, 'unknown') = ?")
            parameters.append(source)
        if meta.get("run_id"):
            conditions.append("pv.run_id = ?")
            parameters.append(meta["run_id"])
        return (" WHERE " + " AND ".join(conditions) if conditions else ""), parameters

    def _selected_posts(self, conn, limit=None):
        tables = self._tables(conn)
        if "posts" not in tables:
            return []
        provenance = "data_provenance" in tables
        join = " LEFT JOIN data_provenance pv ON pv.kind='post' AND pv.key=p.post_id" if provenance else " LEFT JOIN (SELECT NULL AS source_kind, NULL AS run_id, NULL AS adapter, NULL AS extra) pv ON 1=1"
        where, parameters = self._where()
        sql = "SELECT p.*, pv.source_kind, pv.run_id AS provenance_run_id, pv.adapter AS provenance_adapter, pv.extra AS provenance_extra FROM posts p" + join + where + " ORDER BY p.publish_time DESC, p.post_id"
        if limit is not None:
            if not isinstance(limit, int) or limit < 0:
                raise ValueError("limit must be a non-negative integer")
            sql += " LIMIT ?"
            parameters.append(limit)
        records = [dict(row) for row in conn.execute(sql, parameters)]
        for item in records:
            item["source_kind"] = item.get("source_kind") or "unknown"
            extra = item.get("provenance_extra")
            if isinstance(extra, str):
                try:
                    item["provenance_extra"] = json.loads(extra)
                except ValueError:
                    item["provenance_extra"] = {}
        return records

    def posts(self, limit=1000) -> list[dict]:
        self._validate_limit(limit)
        with self._connection() as conn:
            return self._selected_posts(conn, limit) if conn else []

    def edges(self) -> list[dict]:
        with self._connection() as conn:
            if not conn or "graph_edges" not in self._tables(conn):
                return []
            ids = {str(item.get("author_id") or item.get("author") or "") for item in self._selected_posts(conn)}
            if not ids:
                return []
            has_provenance = "data_provenance" in self._tables(conn)
            join = (" LEFT JOIN data_provenance pv ON pv.kind='edge' AND pv.key="
                    "COALESCE(e.source_id,'') || '|' || COALESCE(e.target_id,'') || '|' || COALESCE(e.relation_type,'')") if has_provenance else (
                        " LEFT JOIN (SELECT NULL AS source_kind, NULL AS run_id, NULL AS adapter) pv ON 1=1")
            conditions, params = [], []
            if self.config.platforms:
                conditions.append("e.platform IN (" + ",".join("?" for _ in self.config.platforms) + ")")
                params.extend(self.config.platforms)
            start, end = self._time_bounds()
            for operator, value in ((">=", start), ("<=", end)):
                if value:
                    conditions.append(f"datetime(e.timestamp) {operator} datetime(?)")
                    params.append(str(value))
            meta = self.config.metadata
            if meta.get("source_kind"):
                conditions.append("COALESCE(pv.source_kind,'unknown') = ?")
                params.append(meta["source_kind"])
            if meta.get("run_id"):
                conditions.append("pv.run_id = ?")
                params.append(meta["run_id"])
            where = " WHERE " + " AND ".join(conditions) if conditions else ""
            sql = "SELECT e.*, COALESCE(pv.source_kind,'unknown') AS source_kind,pv.run_id,pv.adapter FROM graph_edges e" + join + where + " ORDER BY e.source_id,e.target_id,e.relation_type"
            return [dict(row) for row in conn.execute(sql, params)
                    if str(row["source_id"]) in ids and str(row["target_id"]) in ids]

    def overview(self) -> dict:
        with self._connection() as conn:
            posts = self._selected_posts(conn) if conn else []
            alerts = []
            scoped = bool(self.config.platforms or any(self.config.metadata.get(k) for k in ("time_range", "start_time", "end_time", "sentiment", "source_kind", "run_id")))
            if self.config.metadata.get("time_range") == "all" and not any(self.config.metadata.get(k) for k in ("start_time", "end_time", "sentiment", "source_kind", "run_id")) and not self.config.platforms:
                scoped = False
            if conn and "alerts" in self._tables(conn) and not scoped:
                alerts = [dict(row) for row in conn.execute("SELECT * FROM alerts ORDER BY triggered_at DESC,id DESC LIMIT 100")]
        sentiment = Counter(str(item.get("sentiment_label") or "neutral") for item in posts)
        platform = Counter(str(item.get("platform") or "unknown") for item in posts)
        source = Counter(item["source_kind"] for item in posts)
        trend = Counter(str(item.get("publish_time") or "unknown")[:10] for item in posts)
        return {
            "total_posts": len(posts),
            "sentiment_distribution": {key: sentiment.get(key, 0) for key in ("positive", "negative", "neutral")},
            "platform_distribution": dict(sorted(platform.items())),
            "trend": [{"time": key, "count": value} for key, value in sorted(trend.items())],
            "alerts": alerts,
            "provenance": {"source_distribution": dict(sorted(source.items())), "data_dir": str(self.data_dir), "scope": {"platforms": list(self.config.platforms), **self.config.metadata}, "alerts_scope": "global" if not scoped else "global alerts omitted for filtered view"},
            "empty": not posts,
        }

    def recent_runs(self, limit=20) -> list[dict]:
        self._validate_limit(limit)
        with self._connection() as conn:
            if not conn or "runs" not in self._tables(conn):
                return []
            rows = [dict(row) for row in conn.execute("SELECT * FROM runs ORDER BY created_at DESC,run_id DESC")]
        selected = []
        for item in rows:
            item["config"] = json.loads(item.pop("config_json") or "{}")
            item["manifest"] = json.loads(item.pop("manifest_json") or "{}")
            platforms = set(item["config"].get("platforms") or [])
            if self.config.platforms and not platforms.intersection(self.config.platforms):
                continue
            source = self.config.metadata.get("source_kind")
            if source and item.get("source_kind") != source:
                continue
            selected.append(item)
        return selected[:limit]

    def _run_record(self, run_id):
        if not run_id or Path(run_id).name != run_id or any(char in run_id for char in ("/", "\\", ":")) or run_id in (".", ".."):
            raise ValueError("invalid run id")
        with self._connection() as conn:
            if not conn or "runs" not in self._tables(conn):
                raise FileNotFoundError(f"unknown run: {run_id}")
            row = conn.execute("SELECT * FROM runs WHERE run_id=?", (run_id,)).fetchone()
        if not row:
            raise FileNotFoundError(f"unknown run: {run_id}")
        return dict(row)

    def _run_directory(self, record):
        manifest = json.loads(record.get("manifest_json") or "{}")
        if manifest.get("run_id") != record["run_id"]:
            raise ValueError("manifest has a different run id")
        root = Path(self.config.output_dir).expanduser().resolve() if self.config.output_dir else self.data_dir / "runs"
        folder = Path(manifest.get("run_dir") or root / record["run_id"]).expanduser().resolve()
        if folder.parent != root or not (folder.name == record["run_id"] or folder.name.startswith(record["run_id"] + "-")):
            raise ValueError("run directory is outside the configured run root")
        return folder, manifest

    def load_run(self, run_id: str) -> dict:
        record = self._run_record(run_id)
        folder, manifest = self._run_directory(record)
        path = folder / "run.json"
        if path.resolve().parent != folder:
            raise ValueError("run JSON escapes run directory")
        if path.is_file():
            payload = json.loads(path.read_text(encoding="utf-8"))
            if payload.get("run_id") != run_id or payload.get("manifest", {}).get("run_id", run_id) != run_id:
                raise ValueError("run JSON has a different run id")
        else:
            payload = {"run_id": run_id, "config": json.loads(record.get("config_json") or "{}"), "artifacts": []}
        payload["status"] = record["status"]
        payload["manifest"] = manifest
        return payload

    def report_artifact(self, run_id: str, name: str) -> Path:
        if not name or Path(name).name != name or any(char in name for char in ("/", "\\", ":")) or name in (".", ".."):
            raise ValueError("invalid artifact name")
        record = self._run_record(run_id)
        folder, manifest = self._run_directory(record)
        if record["status"] != "completed" or manifest.get("status") != "completed":
            raise ValueError("only completed runs expose artifacts")
        payload = self.load_run(run_id)
        artifacts = {item.get("name"): item for item in payload.get("artifacts", []) if isinstance(item, dict)}
        if name not in artifacts or name not in manifest.get("artifacts", []):
            raise FileNotFoundError(f"unknown artifact: {name}")
        path = Path(artifacts[name].get("path") or folder / name)
        if not path.is_absolute():
            path = folder / path
        path = path.resolve()
        if path.parent != folder or path.name != name:
            raise ValueError("artifact escapes run directory")
        if not path.is_file():
            raise FileNotFoundError(path)
        return path

    def clear_data(self) -> None:
        with self._connection(write=True) as conn:
            if not conn:
                return
            tables = self._tables(conn)
            with conn:
                for table in ("data_provenance", "graph_edges", "alerts", "posts", "runs"):
                    if table in tables:
                        conn.execute(f"DELETE FROM {table}")

    def _require_online(self, feature):
        if self.config.mode != "online":
            raise OfflineUnavailableError(f"{feature} is unavailable offline; use --mode online with configured credentials")

    def ask(self, query: str) -> dict:
        self._require_online("RAG")
        if not query.strip():
            raise ValueError("query must not be empty")
        # Generate only from this selected data scope. A global vector lookup
        # could leak posts excluded by platform, time, or source filters.
        from sentifox.adapters.rag.rag_engine import generate_answer
        overview = self.overview()
        docs = [{"document": item.get("content", ""), "metadata": item} for item in self.posts(limit=self.config.report_limit)]
        from sentifox.core.config import data_dir_scope
        with data_dir_scope(str(self.data_dir)):
            result = generate_answer(query, docs)
        result["scope"] = overview["provenance"]
        return result

    def insight(self) -> dict:
        self._require_online("AI insight")
        from sentifox.services.insight_service import generate_insight
        from sentifox.core.config import data_dir_scope
        overview = self.overview()
        with data_dir_scope(str(self.data_dir)):
            text = generate_insight(self.posts(limit=self.config.report_limit), overview["sentiment_distribution"], overview["platform_distribution"])
        return {"insight": text, "provenance": overview["provenance"]}

    def sync_vectors(self) -> dict:
        self._require_online("vector synchronization")
        from sentifox.adapters.rag.document_processor import sync_posts_to_vector_store
        from sentifox.core.config import data_dir_scope
        posts = self.posts(limit=self.config.max_posts)
        with data_dir_scope(str(self.data_dir)):
            count = sync_posts_to_vector_store(posts)
        return {"written": count, "selected": len(posts), "provenance": self.overview()["provenance"]}
