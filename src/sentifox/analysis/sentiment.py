"""Transformer sentiment adapter (optional ``ml`` extra).

Importing this module is always safe in a base installation.  Torch and
Transformers are imported lazily when a prediction is first requested; if the
extra is absent a typed :class:`OptionalDependencyUnavailable` error is raised
instead of silently substituting a different model.
"""
import os

# 中国大陆镜像加速（仅在用户真正请求 Transformer 推理时使用）
if not os.environ.get("HF_ENDPOINT"):
    os.environ["HF_ENDPOINT"] = "https://hf-mirror.com"

from typing import Any, Dict, List, Optional, Union

from sentifox.core.config import SENTIMENT_LABELS, BATCH_SIZE, get_sentiment_model_dir
from sentifox.core.errors import AnalysisError, OptionalDependencyUnavailable


class SentimentAnalyzer:
    """情感分析器（单例懒加载）"""

    _instance = None
    name = "transformer-sentiment"

    def __new__(cls, *args, **kwargs):
        if cls._instance is None:
            cls._instance = super().__new__(cls)
            cls._instance._initialized = False
        return cls._instance

    def __init__(self, model_name: Optional[str] = None, device: Union[int, str, None] = None):
        if self._initialized:
            return

        self.model_name = model_name or get_sentiment_model_dir()
        self.device = device
        self._pipeline = None
        self._tokenizer = None
        self._model = None
        self._torch = None
        self._backend_loaded = False
        self._initialized = True

    def _ensure_backend(self) -> None:
        if self._backend_loaded:
            return
        try:
            import torch  # type: ignore
            from transformers import (  # type: ignore
                BertForSequenceClassification,
                BertTokenizer,
                pipeline,
            )
        except ImportError as exc:
            raise OptionalDependencyUnavailable(
                "Transformer sentiment requires the 'ml' extra "
                "(install sentifox[ml]); the offline demo uses keyword-rule-v1"
            ) from exc

        self._torch = torch
        if self.device is None:
            self.device = 0 if torch.cuda.is_available() else -1
        self._BertTokenizer = BertTokenizer
        self._BertForSequenceClassification = BertForSequenceClassification
        self._pipeline_factory = pipeline
        self._backend_loaded = True

    def _load_pipeline(self):
        """懒加载 pipeline"""
        self._ensure_backend()
        if self._pipeline is None:
            try:
                self._pipeline = self._pipeline_factory(
                    "sentiment-analysis",
                    model=self.model_name,
                    tokenizer=self.model_name,
                    device=self.device,
                    truncation=True,
                    max_length=512,
                )
            except Exception as exc:
                raise AnalysisError(
                    f"failed to load transformer sentiment model {self.model_name!r}: {exc}"
                ) from exc
        return self._pipeline

    def predict(self, text: str) -> Dict[str, Union[str, float]]:
        if not text or not text.strip():
            return {"label": "neutral", "score": 0.0}

        pipe = self._load_pipeline()
        result = pipe(text[:512])[0]
        label = result["label"].lower()
        score = result["score"]
        if "positive" in label or label in ("1", "label_1"):
            label = "positive"
        elif "negative" in label or label in ("0", "label_0"):
            label = "negative"
        else:
            label = "neutral"
        return {"label": label, "score": float(score)}

    def predict_batch(self, texts: List[str]) -> List[Dict[str, Union[str, float]]]:
        if not texts:
            return []
        results: List[Dict[str, Union[str, float]]] = []
        pipe = self._load_pipeline()
        for i in range(0, len(texts), BATCH_SIZE):
            batch = [t[:512] if t else "" for t in texts[i:i + BATCH_SIZE]]
            for res in pipe(batch):
                label = res["label"].lower()
                score = res["score"]
                if "positive" in label or label in ("1", "label_1"):
                    label = "positive"
                elif "negative" in label or label in ("0", "label_0"):
                    label = "negative"
                else:
                    label = "neutral"
                results.append({"label": label, "score": float(score)})
        return results

    def analyze_posts(self, posts: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        texts = [p.get("content", "") for p in posts]
        sentiments = self.predict_batch(texts)
        for post, sentiment in zip(posts, sentiments):
            post["sentiment_label"] = sentiment["label"]
            post["sentiment_score"] = sentiment["score"]
            extra = dict(post.get("extra") or {})
            extra["sentiment_method"] = self.name
            post["extra"] = extra
            post["sentiment_method"] = self.name
        return posts


# 便捷函数
def get_analyzer() -> SentimentAnalyzer:
    """获取 Transformer 情感分析器实例（需要 ``ml`` extra）。"""
    return SentimentAnalyzer()


def quick_sentiment(text: str) -> Dict[str, Union[str, float]]:
    """快速单条分析（需要 ``ml`` extra）。"""
    return get_analyzer().predict(text)


__all__ = ["SentimentAnalyzer", "get_analyzer", "quick_sentiment", "SENTIMENT_LABELS"]
