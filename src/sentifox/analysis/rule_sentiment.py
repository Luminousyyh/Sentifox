"""Explicitly labelled keyword-rule sentiment used by the offline demo.

This is *not* a trained model and the label says so (``keyword-rule-v1``).  It
exists so a base installation can complete an honest offline pipeline without
importing Torch, Transformers or downloading weights.  The legacy
``sentifox.analysis.sentiment`` transformer adapter remains available for the
``ml`` extra and raises a typed error when it is not installed.
"""
from __future__ import annotations

from typing import Any, Dict, List

from sentifox.core.contracts import SENTIMENT_RULE_VERSION

POSITIVE_TERMS = (
    "太棒",
    "很棒",
    "非常棒",
    "顺手",
    "推荐",
    "越来越好",
    "点赞",
    "态度很好",
    "满意",
    "不错",
    "性价比很高",
    "性价比高",
    "期待",
    "喜欢",
    "支持",
    "靠谱",
    "惊喜",
    "值得",
    "优秀",
    "好评",
    "解决了",
    "有诚意",
)

NEGATIVE_TERMS = (
    "太差",
    "很差",
    "非常差",
    "失望",
    "不满",
    "投诉",
    "没有回应",
    "无人回应",
    "谨慎",
    "寒心",
    "极差",
    "退款",
    "麻烦",
    "完全不符",
    "欺骗",
    "不会再买",
    "不会再买",
    "坏了",
    "质量问题",
    "糟糕",
    "坑",
    "翻车",
    "避雷",
    "虚假",
    "敷衍",
)

# Longer phrases first so "非常不满" cannot be counted as merely "不满" twice.
_POSITIVE_ORDERED = tuple(sorted(set(POSITIVE_TERMS), key=len, reverse=True))
_NEGATIVE_ORDERED = tuple(sorted(set(NEGATIVE_TERMS), key=len, reverse=True))


class RuleSentimentAnalyzer:
    """Deterministic, dependency-free sentiment rule engine."""

    name = SENTIMENT_RULE_VERSION
    method = SENTIMENT_RULE_VERSION

    def score_text(self, text: str) -> Dict[str, Any]:
        content = str(text or "")
        positive = sum(1 for term in _POSITIVE_ORDERED if term in content)
        negative = sum(1 for term in _NEGATIVE_ORDERED if term in content)
        total = positive + negative
        if total == 0:
            return {
                "label": "neutral",
                "score": 0.0,
                "positive_hits": 0,
                "negative_hits": 0,
                "method": self.method,
            }
        score = (positive - negative) / total
        if positive > negative:
            label = "positive"
        elif negative > positive:
            label = "negative"
        else:
            label = "neutral"
        return {
            "label": label,
            "score": round(score, 4),
            "positive_hits": positive,
            "negative_hits": negative,
            "method": self.method,
        }

    def predict(self, text: str) -> Dict[str, Any]:
        result = self.score_text(text)
        return {"label": result["label"], "score": result["score"], "method": self.method}

    def predict_batch(self, texts: List[str]) -> List[Dict[str, Any]]:
        return [self.predict(text) for text in texts]

    def analyze_posts(self, posts: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        for post in posts:
            result = self.score_text(post.get("content", ""))
            extra = dict(post.get("extra") or {})
            extra["sentiment_method"] = self.method
            post["extra"] = extra
            post["sentiment_label"] = result["label"]
            post["sentiment_score"] = result["score"]
            post["sentiment_method"] = self.method
        return posts


_DEFAULT_ANALYZER = RuleSentimentAnalyzer()


def get_rule_analyzer() -> RuleSentimentAnalyzer:
    return _DEFAULT_ANALYZER


def analyze_text(text: str) -> Dict[str, Any]:
    return _DEFAULT_ANALYZER.predict(text)


def analyze_posts(posts: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    return _DEFAULT_ANALYZER.analyze_posts(posts)


__all__ = [
    "POSITIVE_TERMS",
    "NEGATIVE_TERMS",
    "RuleSentimentAnalyzer",
    "get_rule_analyzer",
    "analyze_text",
    "analyze_posts",
]
