"""Deterministic offline analysis orchestration.

Sentiment is the explicitly labelled ``keyword-rule-v1`` demo engine.  Topic
clustering is hardened for empty/single/empty-vocabulary inputs.  Graph
statistics reuse the existing simulation graph builder (no SIR replacement).
"""
from __future__ import annotations

from collections import Counter
from typing import Any, Dict, List, Optional

from sentifox.analysis.rule_sentiment import RuleSentimentAnalyzer
from sentifox.analysis.topic_clustering import cluster_posts, extract_keywords
from sentifox.core.contracts import RunConfig, SENTIMENT_RULE_VERSION
from sentifox.core.errors import AnalysisError
from sentifox.core.protocols import CancellationSignal
from sentifox.simulation.graph_builder import build_graph_from_posts, get_graph_stats
from sentifox.simulation.influencer_detection import detect_influencers


class AnalysisService:
    """Run sentiment, topics, graph and KOL analysis for one bundle."""

    def __init__(self) -> None:
        self.analyzer = RuleSentimentAnalyzer()

    def analyze(
        self,
        posts: List[Dict[str, Any]],
        edges: List[Dict[str, Any]],
        config: RunConfig,
        cancel: Optional[CancellationSignal] = None,
    ) -> Dict[str, Any]:
        if cancel:
            cancel.raise_if_cancelled()

        records = posts  # Enrich the acquired bundle before its transactional persist.
        if not records:
            return {
                "empty": True,
                "sentiment": {
                    "method": SENTIMENT_RULE_VERSION,
                    "counts": {"positive": 0, "negative": 0, "neutral": 0},
                    "negative_ratio": 0.0,
                },
                "topics": [],
                "keywords": [],
                "platforms": {},
                "graph": {"nodes": 0, "edges": 0, "density": 0.0, "components": 0},
                "influencers": [],
                "posts_preview": [],
                "post_count": 0,
                "preview_truncated": False,
                "conclusions": [],
                "warnings": ["no data available; no conclusions are drawn"],
            }

        try:
            self.analyzer.analyze_posts(records)
        except Exception as exc:
            raise AnalysisError(f"keyword-rule sentiment failed: {exc}") from exc
        if cancel:
            cancel.raise_if_cancelled()

        warnings: List[str] = []
        n_clusters = max(1, min(int(config.metadata.get("clusters", 5)), len(records)))
        try:
            clustered, topics = cluster_posts(records, n_clusters=n_clusters)
        except Exception as exc:
            warnings.append(f"topic clustering fell back to one topic: {exc}")
            clustered = records
            for post in clustered:
                post["topic_id"] = 0
            topics = {0: {"keywords": [], "top_words": [], "size": len(clustered)}}
        if cancel:
            cancel.raise_if_cancelled()

        counts = Counter(str(post.get("sentiment_label") or "neutral") for post in clustered)
        sentiment_counts = {
            "positive": counts.get("positive", 0),
            "negative": counts.get("negative", 0),
            "neutral": counts.get("neutral", 0),
        }
        total = len(clustered)
        negative_ratio = round(sentiment_counts["negative"] / total, 4) if total else 0.0

        platform_counts = Counter(str(post.get("platform") or "unknown") for post in clustered)
        keywords = extract_keywords([str(post.get("content", "")) for post in clustered], top_n=20)
        keyword_payload = [{"word": word, "score": float(score)} for word, score in keywords[:20]]

        topic_payload = []
        for topic_id in sorted(topics):
            info = topics[topic_id]
            topic_payload.append(
                {
                    "topic_id": int(topic_id),
                    "size": int(info.get("size", 0)),
                    "keywords": list(info.get("keywords", [])),
                }
            )

        graph = build_graph_from_posts(clustered, edges, directed=True)
        graph_stats = get_graph_stats(graph)
        influencers = detect_influencers(graph, metric="pagerank", top_n=10)
        influencer_payload = []
        for item in influencers:
            influencer_payload.append(
                {
                    "node_id": item.get("node_id"),
                    "author": item.get("author"),
                    "platform": item.get("platform"),
                    "post_count": item.get("post_count"),
                    "engagement": item.get("engagement"),
                    "sentiment": item.get("sentiment"),
                    "pagerank": float(item.get("pagerank", 0.0)),
                    "betweenness": float(item.get("betweenness", 0.0)),
                }
            )

        preview_limit = max(0, int(config.report_limit))
        preview = []
        for post in clustered[:preview_limit]:
            content = str(post.get("content", ""))
            preview.append(
                {
                    "post_id": post.get("post_id"),
                    "platform": post.get("platform"),
                    "author": post.get("author"),
                    "publish_time": post.get("publish_time"),
                    "content": content[:500],
                    "content_truncated": len(content) > 500,
                    "sentiment_label": post.get("sentiment_label"),
                    "sentiment_score": post.get("sentiment_score"),
                    "sentiment_method": post.get("sentiment_method", SENTIMENT_RULE_VERSION),
                    "topic_id": post.get("topic_id"),
                    "source_kind": post.get("source_kind") or (post.get("extra") or {}).get("source_kind", "unknown"),
                }
            )

        conclusions = [
            f"{total} posts were analyzed across {len(platform_counts)} platforms.",
            f"Negative share is {negative_ratio * 100:.1f}% "
            f"({sentiment_counts['negative']} of {total}); this is a descriptive statistic, not a prediction.",
        ]
        if topic_payload:
            largest = max(topic_payload, key=lambda item: (item["size"], -item["topic_id"]))
            if largest["keywords"]:
                conclusions.append(
                    f"Largest topic contains {largest['size']} posts with keywords: "
                    + ", ".join(largest["keywords"][:3])
                    + "."
                )

        return {
            "empty": False,
            "sentiment": {
                "method": SENTIMENT_RULE_VERSION,
                "counts": sentiment_counts,
                "negative_ratio": negative_ratio,
            },
            "topics": topic_payload,
            "keywords": keyword_payload,
            "platforms": dict(sorted(platform_counts.items())),
            "graph": graph_stats,
            "influencers": influencer_payload,
            "posts_preview": preview,
            "post_count": total,
            "preview_truncated": total > len(preview),
            "conclusions": conclusions,
            "warnings": warnings,
        }


__all__ = ["AnalysisService"]
