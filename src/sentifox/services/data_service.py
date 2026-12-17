"""Data acquisition and persistence helpers used by the pipeline.

Offline mock data is deterministic (local seed, fixed clock, stable ids).
Live collection requires credentials and never falls back to mock data.
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

from sentifox.adapters.crawlers.manager import CrawlerManager
from sentifox.adapters.crawlers.mock_generator import (
    GENERATOR_NAME,
    MockCrawler,
    generate_mock_edges,
)
from sentifox.adapters import database
from sentifox.core import config as app_config
from sentifox.core.contracts import RunConfig, SourceKind
from sentifox.core.errors import CredentialsMissingError, LiveSourceError
from sentifox.core.protocols import CancellationSignal


@dataclass
class IngestBundle:
    posts: List[Dict[str, Any]] = field(default_factory=list)
    edges: List[Dict[str, Any]] = field(default_factory=list)
    source_kind: str = SourceKind.UNKNOWN.value
    adapter: str = ""
    requested_count: int = 0
    truncated: bool = False
    missing: List[str] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)
    notes: List[str] = field(default_factory=list)


SOCIAL_CREDENTIALS = {
    "微博": "WEIBO_COOKIE",
    "知乎": "ZHIHU_COOKIE",
    "小红书": "XIAOHONGSHU_COOKIE",
}


class DataService:
    """Acquire and persist posts/edges for one run."""

    def __init__(self) -> None:
        self.adapter_name = ""

    # ── public API ────────────────────────────────────────
    def acquire(
        self,
        config: RunConfig,
        cancel: Optional[CancellationSignal] = None,
    ) -> IngestBundle:
        if cancel:
            cancel.raise_if_cancelled()
        if config.source == SourceKind.MOCK.value:
            return self._acquire_mock(config)
        if config.source == SourceKind.LIVE.value:
            return self._acquire_live(config)
        return self._acquire_legacy(config)

    def persist(
        self,
        bundle: IngestBundle,
        *,
        run_id: str,
        adapter: Optional[str] = None,
    ) -> Dict[str, int]:
        database.init_db()
        with database.get_connection() as conn, conn:
            inserted_posts = database.insert_posts(
                bundle.posts,
                source_kind=bundle.source_kind,
                run_id=run_id,
                adapter=adapter or bundle.adapter or None,
                connection=conn,
            )
            inserted_edges = database.insert_edges(
                bundle.edges,
                source_kind=bundle.source_kind,
                run_id=run_id,
                adapter=adapter or bundle.adapter or None,
                connection=conn,
            )
        return {"posts": inserted_posts, "edges": inserted_edges}

    # ── sources ───────────────────────────────────────────
    def _acquire_mock(self, config: RunConfig) -> IngestBundle:
        self.adapter_name = GENERATOR_NAME
        crawler = MockCrawler(
            keywords=config.keywords,
            seed=config.seed,
            clock=config.clock,
            platforms=config.platforms,
        )
        posts = crawler.crawl(max_posts=config.count)
        edges = generate_mock_edges(posts, seed=config.seed)
        post_dicts = [post.to_dict() for post in posts]
        edge_dicts = [edge.to_dict() for edge in edges]
        post_dicts.sort(key=lambda item: str(item.get("post_id", "")))
        edge_dicts.sort(
            key=lambda item: (
                str(item.get("source_id", "")),
                str(item.get("target_id", "")),
                str(item.get("relation_type", "")),
            )
        )
        warnings = []
        if len(post_dicts) < config.count:
            warnings.append(
                f"mock generator returned {len(post_dicts)} of {config.count} requested posts"
            )
        return IngestBundle(
            posts=post_dicts,
            edges=edge_dicts,
            source_kind=SourceKind.MOCK.value,
            adapter=GENERATOR_NAME,
            requested_count=config.count,
            truncated=False,
            warnings=warnings,
            notes=["keyword-rule sentiment is assigned by the analysis stage"],
        )

    def _require_credentials(self, platforms: List[str]) -> None:
        missing = []
        for platform in platforms:
            env_name = SOCIAL_CREDENTIALS.get(platform)
            if not env_name:
                continue
            value = os.environ.get(env_name) or app_config.COOKIES.get(
                "xiaohongshu" if platform == "小红书" else platform.lower(), ""
            )
            if not value:
                missing.append(f"{platform} ({env_name})")
        if missing:
            raise CredentialsMissingError(
                "live collection requires credentials; missing: " + ", ".join(missing)
                + ". Explicit online requests never fall back to mock data."
            )

    def _acquire_live(self, config: RunConfig) -> IngestBundle:
        platforms = config.platforms or list(app_config.PLATFORMS)
        self._require_credentials(platforms)
        manager = CrawlerManager(keywords=config.keywords, seed=config.seed, clock=config.clock)
        try:
            results = manager.crawl_all(
                platforms=platforms,
                max_posts_per_platform=max(1, config.count // max(1, len(platforms))),
                use_mock_fallback=False,
            )
        except Exception as exc:
            raise LiveSourceError(f"live collection failed: {exc}") from exc

        posts: List[Dict[str, Any]] = []
        for platform in sorted(results):
            for post in results[platform]:
                item = post.to_dict()
                item["platform"] = post.platform or platform
                extra = dict(item.get("extra") or {})
                extra.setdefault("source_kind", SourceKind.LIVE.value)
                extra.setdefault("adapter", platform)
                item["extra"] = extra
                posts.append(item)
        if not posts:
            raise LiveSourceError(
                "live collection returned no posts; mock data is not substituted in online mode"
            )
        posts.sort(key=lambda item: str(item.get("post_id", "")))
        warnings = ["live adapters did not expose propagation edges; graph is node-only"]
        return IngestBundle(
            posts=posts,
            edges=[],
            source_kind=SourceKind.LIVE.value,
            adapter="crawler-manager",
            requested_count=config.count,
            truncated=len(posts) >= config.count,
            warnings=warnings,
            notes=["live provenance is recorded per post"],
        )

    def _acquire_legacy(self, config: RunConfig) -> IngestBundle:
        self.adapter_name = "legacy-sqlite"
        from sentifox.services.workspace_service import WorkspaceService
        workspace = WorkspaceService(config)
        available = workspace.overview()["total_posts"]
        posts = workspace.posts(limit=config.max_posts)
        edges = workspace.edges()
        post_kinds = {str(post.get("source_kind") or "unknown") for post in posts}
        edge_kinds = {str(edge.get("source_kind") or "unknown") for edge in edges}
        kinds = post_kinds | edge_kinds
        if not kinds:
            kinds = {"unknown"}
        source_kind = kinds.pop() if len(kinds) == 1 else SourceKind.UNKNOWN.value
        if source_kind not in {item.value for item in SourceKind}:
            source_kind = SourceKind.UNKNOWN.value
        missing = []
        warnings = []
        if not posts:
            missing.append("database contains no posts")
        if posts and not edges:
            warnings.append("database contains posts but no propagation edges")
        return IngestBundle(
            posts=posts,
            edges=edges,
            source_kind=source_kind,
            adapter="legacy-sqlite",
            requested_count=available,
            truncated=available > len(posts),
            missing=missing,
            warnings=warnings,
            notes=["legacy rows without recorded provenance are labelled unknown"],
        )


__all__ = ["IngestBundle", "DataService", "SOCIAL_CREDENTIALS"]
