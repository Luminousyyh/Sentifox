"""
SQLite 数据库操作封装。

Path resolution is dynamic (``sentifox.core.config.get_db_path``), so a CLI
``--data-dir`` or a service scope is honoured even if ``sentifox.adapters`` was
imported earlier.  Directories are created on first storage access, never on
configuration import.
"""
import json
import os
import sqlite3
from contextlib import contextmanager, nullcontext
from datetime import datetime
from typing import Any, Dict, List, Optional

from sentifox.core import config as app_config
from sentifox.core.serialization import dumps as json_dumps


def __getattr__(name: str):
    """Keep ``from sentifox.adapters.database import DB_PATH`` dynamic-ish."""
    if name == "DB_PATH":
        return app_config.get_db_path()
    if name == "REPORTS_DIR":
        return app_config.get_reports_dir()
    raise AttributeError(name)


def _db_path(db_path: Optional[str] = None) -> str:
    return db_path or app_config.get_db_path()


def _connect(db_path: Optional[str] = None) -> sqlite3.Connection:
    path = _db_path(db_path)
    data_dir = os.path.dirname(os.path.abspath(path))
    if data_dir:
        os.makedirs(data_dir, exist_ok=True)
    conn = sqlite3.connect(path, detect_types=sqlite3.PARSE_DECLTYPES)
    conn.row_factory = sqlite3.Row
    return conn


@contextmanager
def get_connection(db_path: Optional[str] = None):
    """获取数据库连接上下文管理器（首次使用时显式创建数据目录）"""
    conn = _connect(db_path)
    try:
        yield conn
    finally:
        conn.close()


def init_db(db_path: Optional[str] = None):
    """初始化数据库表结构（旧表 SQL 保持 Stage 1 契约不变）"""
    with get_connection(db_path) as conn:
        cursor = conn.cursor()

        cursor.execute("""
            CREATE TABLE IF NOT EXISTS posts (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                post_id TEXT UNIQUE NOT NULL,
                platform TEXT NOT NULL,
                author TEXT,
                author_id TEXT,
                content TEXT NOT NULL,
                publish_time TIMESTAMP,
                url TEXT,
                sentiment_label TEXT,
                sentiment_score REAL,
                topic_id INTEGER,
                keywords TEXT,
                likes INTEGER DEFAULT 0,
                comments INTEGER DEFAULT 0,
                reposts INTEGER DEFAULT 0,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)

        cursor.execute("""
            CREATE TABLE IF NOT EXISTS graph_edges (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                source_id TEXT NOT NULL,
                target_id TEXT NOT NULL,
                relation_type TEXT NOT NULL,
                timestamp TIMESTAMP,
                weight REAL DEFAULT 1.0,
                platform TEXT,
                UNIQUE(source_id, target_id, relation_type)
            )
        """)

        cursor.execute("""
            CREATE TABLE IF NOT EXISTS alerts (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                alert_type TEXT NOT NULL,
                severity TEXT NOT NULL,
                message TEXT NOT NULL,
                details TEXT,
                triggered_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                resolved_at TIMESTAMP,
                is_resolved INTEGER DEFAULT 0
            )
        """)

        # Stage 2 additive tables: source/run provenance and run manifests.
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS data_provenance (
                kind TEXT NOT NULL,
                key TEXT NOT NULL,
                source_kind TEXT NOT NULL,
                run_id TEXT,
                adapter TEXT,
                extra TEXT,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                PRIMARY KEY (kind, key)
            )
        """)

        cursor.execute("""
            CREATE TABLE IF NOT EXISTS runs (
                run_id TEXT PRIMARY KEY,
                mode TEXT NOT NULL,
                source_kind TEXT NOT NULL,
                status TEXT NOT NULL,
                config_json TEXT,
                manifest_json TEXT,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)

        # 索引优化
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_posts_platform ON posts(platform)")
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_posts_time ON posts(publish_time)")
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_posts_sentiment ON posts(sentiment_label)")
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_edges_source ON graph_edges(source_id)")
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_edges_target ON graph_edges(target_id)")
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_provenance_run ON data_provenance(run_id)")

        conn.commit()


def _edge_key(source_id: Any, target_id: Any, relation_type: Any) -> str:
    return f"{source_id or ''}|{target_id or ''}|{relation_type or ''}"


def _extra_json(raw: Any) -> str:
    if isinstance(raw, dict):
        return json_dumps(raw, indent=None)
    if isinstance(raw, str) and raw.strip():
        try:
            return json_dumps(json.loads(raw), indent=None)
        except ValueError:
            return json_dumps({"raw": raw}, indent=None)
    return "{}"


def _store_provenance(
    cursor: sqlite3.Cursor,
    *,
    kind: str,
    key: str,
    source_kind: str,
    run_id: Optional[str],
    adapter: Optional[str],
    extra: Any,
) -> None:
    cursor.execute(
        """
        INSERT OR IGNORE INTO data_provenance
            (kind, key, source_kind, run_id, adapter, extra)
        VALUES (?, ?, ?, ?, ?, ?)
        """,
        (kind, key, source_kind, run_id, adapter, _extra_json(extra)),
    )


def insert_posts(
    posts: List[Dict[str, Any]],
    source_kind: Optional[str] = None,
    run_id: Optional[str] = None,
    adapter: Optional[str] = None,
    *,
    connection: Optional[sqlite3.Connection] = None,
) -> int:
    """批量插入帖子数据，自动去重，并持久化来源/运行来源。"""
    if not posts:
        return 0

    with (get_connection() if connection is None else nullcontext(connection)) as conn:
        cursor = conn.cursor()
        inserted = 0
        for post in posts:
            extra = post.get("extra") if isinstance(post.get("extra"), dict) else {}
            effective_source = source_kind or post.get("source_kind") or extra.get("source_kind") or "unknown"
            cursor.execute("""
                INSERT INTO posts 
                (post_id, platform, author, author_id, content, publish_time, url,
                 sentiment_label, sentiment_score, topic_id, keywords, likes, comments, reposts)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(post_id) DO NOTHING
            """, (
                post.get("post_id"),
                post.get("platform"),
                post.get("author"),
                post.get("author_id"),
                post.get("content"),
                post.get("publish_time"),
                post.get("url"),
                post.get("sentiment_label"),
                post.get("sentiment_score"),
                post.get("topic_id"),
                json.dumps(post.get("keywords", []), ensure_ascii=False) if isinstance(post.get("keywords"), list) else post.get("keywords"),
                post.get("likes", 0),
                post.get("comments", 0),
                post.get("reposts", 0),
            ))
            if cursor.rowcount > 0:
                inserted += 1
            if cursor.rowcount > 0 and post.get("post_id"):
                _store_provenance(
                    cursor,
                    kind="post",
                    key=str(post["post_id"]),
                    source_kind=str(effective_source),
                    run_id=run_id,
                    adapter=adapter or extra.get("generator"),
                    extra=extra or {"source_kind": str(effective_source)},
                )
        if connection is None:
            conn.commit()
        return inserted


def update_post_sentiment(post_id: str, label: str, score: float):
    """更新帖子情感分析结果"""
    with get_connection() as conn:
        cursor = conn.cursor()
        cursor.execute("""
            UPDATE posts SET sentiment_label = ?, sentiment_score = ? WHERE post_id = ?
        """, (label, score, post_id))
        conn.commit()


def update_post_topic(post_id: str, topic_id: int):
    """更新帖子话题归属"""
    with get_connection() as conn:
        cursor = conn.cursor()
        cursor.execute("UPDATE posts SET topic_id = ? WHERE post_id = ?", (topic_id, post_id))
        conn.commit()


def get_posts(
    platforms: Optional[List[str]] = None,
    start_time: Optional[datetime] = None,
    end_time: Optional[datetime] = None,
    sentiment: Optional[str] = None,
    limit: int = 1000,
    offset: int = 0,
    source_kind: Optional[str] = None,
) -> List[Dict[str, Any]]:
    """多条件查询帖子（附带来源/运行 provenance）。"""
    with get_connection() as conn:
        query = (
            "SELECT p.*, pv.source_kind AS source_kind, "
            "pv.run_id AS provenance_run_id, pv.adapter AS provenance_adapter, "
            "pv.extra AS provenance_extra "
            "FROM posts p LEFT JOIN data_provenance pv "
            "ON pv.kind = 'post' AND pv.key = p.post_id WHERE 1=1"
        )
        params: List[Any] = []

        if platforms:
            placeholders = ",".join(["?"] * len(platforms))
            query += f" AND p.platform IN ({placeholders})"
            params.extend(platforms)
        if start_time:
            query += " AND p.publish_time >= ?"
            params.append(start_time)
        if end_time:
            query += " AND p.publish_time <= ?"
            params.append(end_time)
        if sentiment:
            query += " AND p.sentiment_label = ?"
            params.append(sentiment)
        if source_kind:
            query += " AND pv.source_kind = ?"
            params.append(source_kind)

        query += " ORDER BY p.publish_time DESC, p.id DESC LIMIT ? OFFSET ?"
        params.extend([limit, offset])

        cursor = conn.execute(query, params)
        rows = []
        for row in cursor.fetchall():
            item = dict(row)
            raw_extra = item.pop("provenance_extra", None)
            try:
                extra = json.loads(raw_extra) if raw_extra else {}
            except (TypeError, ValueError):
                extra = {"raw": raw_extra} if raw_extra else {}
            item["extra"] = extra
            item["run_id"] = item.pop("provenance_run_id", None) or extra.get("run_id")
            if not item.get("source_kind"):
                item["source_kind"] = extra.get("source_kind", "unknown")
            rows.append(item)
        return rows


def get_post_count(
    platforms: Optional[List[str]] = None,
    start_time: Optional[datetime] = None,
    end_time: Optional[datetime] = None,
    sentiment: Optional[str] = None
) -> int:
    """统计帖子数量"""
    with get_connection() as conn:
        query = "SELECT COUNT(*) as cnt FROM posts WHERE 1=1"
        params = []

        if platforms:
            placeholders = ",".join(["?"] * len(platforms))
            query += f" AND platform IN ({placeholders})"
            params.extend(platforms)
        if start_time:
            query += " AND publish_time >= ?"
            params.append(start_time)
        if end_time:
            query += " AND publish_time <= ?"
            params.append(end_time)
        if sentiment:
            query += " AND sentiment_label = ?"
            params.append(sentiment)

        cursor = conn.execute(query, params)
        return cursor.fetchone()["cnt"]


def get_sentiment_distribution(
    platforms: Optional[List[str]] = None,
    start_time: Optional[datetime] = None,
    end_time: Optional[datetime] = None
) -> Dict[str, int]:
    """获取情感分布统计"""
    with get_connection() as conn:
        query = """
            SELECT sentiment_label, COUNT(*) as cnt 
            FROM posts 
            WHERE sentiment_label IS NOT NULL
        """
        params = []

        if platforms:
            placeholders = ",".join(["?"] * len(platforms))
            query += f" AND platform IN ({placeholders})"
            params.extend(platforms)
        if start_time:
            query += " AND publish_time >= ?"
            params.append(start_time)
        if end_time:
            query += " AND publish_time <= ?"
            params.append(end_time)

        query += " GROUP BY sentiment_label"
        cursor = conn.execute(query, params)
        return {row["sentiment_label"]: row["cnt"] for row in cursor.fetchall()}


def get_platform_distribution(
    start_time: Optional[datetime] = None,
    end_time: Optional[datetime] = None
) -> Dict[str, int]:
    """获取平台分布统计"""
    with get_connection() as conn:
        query = "SELECT platform, COUNT(*) as cnt FROM posts WHERE 1=1"
        params = []

        if start_time:
            query += " AND publish_time >= ?"
            params.append(start_time)
        if end_time:
            query += " AND publish_time <= ?"
            params.append(end_time)

        query += " GROUP BY platform"
        cursor = conn.execute(query, params)
        return {row["platform"]: row["cnt"] for row in cursor.fetchall()}


def get_trend_by_time(
    interval: str = "hour",
    platforms: Optional[List[str]] = None,
    start_time: Optional[datetime] = None,
    end_time: Optional[datetime] = None
) -> List[Dict[str, Any]]:
    """按时间窗口统计趋势"""
    with get_connection() as conn:
        if interval == "hour":
            time_fmt = "%Y-%m-%d %H:00:00"
        elif interval == "day":
            time_fmt = "%Y-%m-%d"
        else:
            time_fmt = "%Y-%m-%d %H:00:00"

        query = f"""
            SELECT 
                strftime('{time_fmt}', publish_time) as time_bucket,
                sentiment_label,
                COUNT(*) as cnt
            FROM posts
            WHERE sentiment_label IS NOT NULL
        """
        params = []

        if platforms:
            placeholders = ",".join(["?"] * len(platforms))
            query += f" AND platform IN ({placeholders})"
            params.extend(platforms)
        if start_time:
            query += " AND publish_time >= ?"
            params.append(start_time)
        if end_time:
            query += " AND publish_time <= ?"
            params.append(end_time)

        query += " GROUP BY time_bucket, sentiment_label ORDER BY time_bucket"
        cursor = conn.execute(query, params)
        return [dict(row) for row in cursor.fetchall()]


def insert_edges(
    edges: List[Dict[str, Any]],
    source_kind: Optional[str] = None,
    run_id: Optional[str] = None,
    adapter: Optional[str] = None,
    *,
    connection: Optional[sqlite3.Connection] = None,
) -> int:
    """批量插入图边数据，并持久化边来源。"""
    if not edges:
        return 0

    with (get_connection() if connection is None else nullcontext(connection)) as conn:
        cursor = conn.cursor()
        inserted = 0
        for edge in edges:
            cursor.execute("""
                INSERT INTO graph_edges 
                (source_id, target_id, relation_type, timestamp, weight, platform)
                VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(source_id, target_id, relation_type) DO NOTHING
            """, (
                edge.get("source_id"),
                edge.get("target_id"),
                edge.get("relation_type"),
                edge.get("timestamp"),
                edge.get("weight", 1.0),
                edge.get("platform"),
            ))
            if cursor.rowcount > 0:
                inserted += 1
            if cursor.rowcount > 0:
                _store_provenance(
                    cursor,
                    kind="edge",
                    key=_edge_key(edge.get("source_id"), edge.get("target_id"), edge.get("relation_type")),
                    source_kind=str(source_kind or edge.get("source_kind") or "unknown"),
                    run_id=run_id,
                    adapter=adapter,
                    extra={"source_kind": str(source_kind or edge.get("source_kind") or "unknown")},
                )
        if connection is None:
            conn.commit()
        return inserted


def get_edges(
    relation_type: Optional[str] = None,
    start_time: Optional[datetime] = None,
    end_time: Optional[datetime] = None,
    source_kind: Optional[str] = None,
) -> List[Dict[str, Any]]:
    """查询图边（附带来源 provenance）。"""
    with get_connection() as conn:
        query = (
            "SELECT e.*, pv.source_kind AS source_kind, pv.run_id AS provenance_run_id "
            "FROM graph_edges e LEFT JOIN data_provenance pv "
            "ON pv.kind = 'edge' AND pv.key = e.source_id || '|' || e.target_id || '|' || e.relation_type "
            "WHERE 1=1"
        )
        params: List[Any] = []

        if relation_type:
            query += " AND e.relation_type = ?"
            params.append(relation_type)
        if start_time:
            query += " AND e.timestamp >= ?"
            params.append(start_time)
        if end_time:
            query += " AND e.timestamp <= ?"
            params.append(end_time)
        if source_kind:
            query += " AND pv.source_kind = ?"
            params.append(source_kind)

        cursor = conn.execute(query, params)
        rows = []
        for row in cursor.fetchall():
            item = dict(row)
            item["run_id"] = item.pop("provenance_run_id", None)
            if not item.get("source_kind"):
                item["source_kind"] = "unknown"
            rows.append(item)
        return rows


def insert_alert(alert_type: str, severity: str, message: str, details: Optional[str] = None):
    """插入告警记录"""
    with get_connection() as conn:
        cursor = conn.cursor()
        cursor.execute("""
            INSERT INTO alerts (alert_type, severity, message, details)
            VALUES (?, ?, ?, ?)
        """, (alert_type, severity, message, details))
        conn.commit()
        return cursor.lastrowid


def get_alerts(limit: int = 100, unresolved_only: bool = False) -> List[Dict[str, Any]]:
    """获取告警记录"""
    with get_connection() as conn:
        query = "SELECT * FROM alerts WHERE 1=1"
        params = []
        if unresolved_only:
            query += " AND is_resolved = 0"
        query += " ORDER BY triggered_at DESC LIMIT ?"
        params.append(limit)
        cursor = conn.execute(query, params)
        return [dict(row) for row in cursor.fetchall()]


def get_recent_posts_count(minutes: int = 30) -> int:
    """获取最近 N 分钟的帖子数"""
    with get_connection() as conn:
        cursor = conn.execute("""
            SELECT COUNT(*) as cnt FROM posts 
            WHERE publish_time >= datetime('now', '-{} minutes')
        """.format(int(minutes)))
        return cursor.fetchone()["cnt"]


def get_provenance_summary() -> Dict[str, int]:
    """Count persisted rows per honest source kind."""
    with get_connection() as conn:
        cursor = conn.execute(
            "SELECT source_kind, COUNT(*) AS cnt FROM data_provenance GROUP BY source_kind"
        )
        return {row["source_kind"]: row["cnt"] for row in cursor.fetchall()}


def insert_or_update_run(
    run_id: str,
    *,
    mode: str,
    source_kind: str,
    status: str,
    config: Any,
    manifest: Any,
) -> None:
    """Persist a run manifest snapshot (idempotent by run_id)."""
    with get_connection() as conn:
        cursor = conn.cursor()
        cursor.execute(
            """
            INSERT INTO runs (run_id, mode, source_kind, status, config_json, manifest_json)
            VALUES (?, ?, ?, ?, ?, ?)
            ON CONFLICT(run_id) DO UPDATE SET
                status = excluded.status,
                config_json = excluded.config_json,
                manifest_json = excluded.manifest_json,
                updated_at = CURRENT_TIMESTAMP
            """,
            (
                run_id,
                mode,
                source_kind,
                status,
                json_dumps(config, indent=None),
                json_dumps(manifest, indent=None),
            ),
        )
        conn.commit()


def get_run(run_id: str) -> Optional[Dict[str, Any]]:
    with get_connection() as conn:
        cursor = conn.execute("SELECT * FROM runs WHERE run_id = ?", (run_id,))
        row = cursor.fetchone()
        return dict(row) if row else None


def table_counts() -> Dict[str, int]:
    with get_connection() as conn:
        result = {}
        for table in ("posts", "graph_edges", "alerts", "data_provenance", "runs"):
            try:
                result[table] = int(conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0])
            except sqlite3.Error:
                result[table] = 0
        return result


__all__ = [
    "DB_PATH",  # noqa: F822 - resolved dynamically by module __getattr__
    "init_db",
    "get_connection",
    "insert_posts",
    "update_post_sentiment",
    "update_post_topic",
    "get_posts",
    "get_post_count",
    "get_sentiment_distribution",
    "get_platform_distribution",
    "get_trend_by_time",
    "insert_edges",
    "get_edges",
    "insert_alert",
    "get_alerts",
    "get_recent_posts_count",
    "get_provenance_summary",
    "insert_or_update_run",
    "get_run",
    "table_counts",
]
