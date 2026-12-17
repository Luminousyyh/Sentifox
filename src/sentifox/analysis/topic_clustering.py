"""
热点话题聚类模块
使用 jieba 分词 + TF-IDF + KMeans 聚类。

Stage 2 hardens the empty / single-document / empty-vocabulary / duplicate
cases: the public return shape is unchanged, but these inputs now produce an
honest fallback topic instead of raising from scikit-learn.
"""
import os
import re
from collections import Counter
from typing import Dict, List, Optional, Tuple

import jieba
import numpy as np
from sklearn.cluster import KMeans
from sklearn.feature_extraction.text import TfidfVectorizer

from sentifox.core.config import TOPIC_CLUSTER_NUM, TOPIC_MIN_DF, TOPIC_MAX_DF, STOPWORDS_PATH


# 默认停用词（内置 fallback）
DEFAULT_STOPWORDS = set([
    "的", "了", "在", "是", "我", "有", "和", "就", "不", "人", "都", "一", "一个", "上", "也",
    "很", "到", "说", "要", "去", "你", "会", "着", "没有", "看", "好", "自己", "这", "那",
    "吗", "吧", "啊", "呢", "哦", "嗯", "还", "让", "但", "与", "而", "为", "被", "把", "给",
    "之", "将", "并", "从", "以", "及", "或", "等", "可以", "这个", "那个", "什么", "怎么",
    "今天", "现在", "已经", "觉得", "感觉", "时候", "因为", "所以", "如果", "但是", "然后",
    "虽然", "而且", "或者", "并且", "不过", "只是", "可能", "应该", "需要", "想要",
    "http", "https", "www", "com", "cn", "html", "php", "jpg", "png", "gif",
])


def load_stopwords() -> set:
    """加载停用词"""
    stopwords = DEFAULT_STOPWORDS.copy()
    try:
        if STOPWORDS_PATH and os.path.exists(STOPWORDS_PATH):
            with open(STOPWORDS_PATH, "r", encoding="utf-8") as f:
                for line in f:
                    word = line.strip()
                    if word:
                        stopwords.add(word)
    except Exception:
        pass
    return stopwords


def tokenize(text: str, stopwords: Optional[set] = None) -> List[str]:
    """中文分词并过滤停用词/单字/数字/英文（保留中文词汇）"""
    if stopwords is None:
        stopwords = load_stopwords()

    text = re.sub(r"[^\u4e00-\u9fa5a-zA-Z0-9]", " ", str(text or ""))
    words = jieba.lcut(text)

    filtered = []
    for w in words:
        w = w.strip().lower()
        if not w or w in stopwords:
            continue
        if len(w) == 1 and not re.match(r"[\u4e00-\u9fa5]", w):
            continue
        if re.match(r"^\d+$", w):
            continue
        if re.match(r"^[a-zA-Z]+$", w) and len(w) < 3:
            continue
        filtered.append(w)

    return filtered


def _vectorizer_for(n_docs: int, max_features: int) -> TfidfVectorizer:
    """Choose min_df/max_df that work for tiny corpora."""
    min_df = 1 if n_docs < 3 else TOPIC_MIN_DF
    max_df = 1.0 if n_docs < 5 else TOPIC_MAX_DF
    return TfidfVectorizer(
        max_features=max_features,
        min_df=min_df,
        max_df=max_df,
        lowercase=False,
    )


def extract_keywords(texts: List[str], top_n: int = 20) -> List[Tuple[str, float]]:
    """从文本中提取关键词（基于 TF-IDF）；空语料返回空列表。"""
    stopwords = load_stopwords()
    tokenized = [" ".join(tokenize(t, stopwords)) for t in texts]
    tokenized = [text for text in tokenized if text.strip()]
    if not tokenized:
        return []

    try:
        vectorizer = _vectorizer_for(len(tokenized), 1000)
        tfidf_matrix = vectorizer.fit_transform(tokenized)
        feature_names = vectorizer.get_feature_names_out()
    except ValueError:
        return []

    scores = np.asarray(tfidf_matrix.mean(axis=0)).ravel()
    word_scores = list(zip(feature_names, scores))
    word_scores.sort(key=lambda x: (-float(x[1]), str(x[0])))
    return word_scores[:top_n]


class TopicClusterer:
    """话题聚类器"""

    def __init__(self, n_clusters: int = TOPIC_CLUSTER_NUM):
        self.n_clusters = max(1, int(n_clusters or 1))
        self.vectorizer = None
        self.kmeans = None
        self.feature_names = None
        self.stopwords = load_stopwords()
        self.labels_: Optional[np.ndarray] = None
        self.empty_fallback = False

    def _fallback_result(self, texts: List[str], tokenized: List[str]) -> Dict[int, Dict]:
        counter = Counter()
        for text in tokenized:
            counter.update(text.split())
        top_words = [word for word, _ in counter.most_common(10)]
        return {
            0: {
                "keywords": top_words[:5],
                "top_words": top_words,
                "size": len(texts),
                "indices": list(range(len(texts))),
            }
        }

    def fit(self, texts: List[str]) -> Dict[int, Dict]:
        """对文本进行话题聚类，空/单文档/空词表时返回诚实降级结果。"""
        texts = list(texts or [])
        if not texts:
            return {}

        tokenized = [" ".join(tokenize(t, self.stopwords)) for t in texts]
        valid_indices = [i for i, text in enumerate(tokenized) if text.strip()]
        if not valid_indices:
            self.labels_ = np.zeros(len(texts), dtype=int)
            self.empty_fallback = True
            return self._fallback_result(texts, tokenized)

        filtered_texts = [tokenized[i] for i in valid_indices]

        try:
            self.vectorizer = _vectorizer_for(len(filtered_texts), 2000)
            tfidf_matrix = self.vectorizer.fit_transform(filtered_texts)
            self.feature_names = self.vectorizer.get_feature_names_out()
        except ValueError:
            # Empty vocabulary after stopword removal, or all documents
            # duplicate a single token: report one fallback topic.
            self.vectorizer = None
            self.feature_names = None
            self.labels_ = np.zeros(len(texts), dtype=int)
            self.empty_fallback = True
            return self._fallback_result(texts, tokenized)

        actual_clusters = max(
            1,
            min(self.n_clusters, len(filtered_texts), len(set(filtered_texts))),
        )
        if actual_clusters == 1:
            labels = np.zeros(len(filtered_texts), dtype=int)
            centers = np.asarray(tfidf_matrix.mean(axis=0))
            self.kmeans = None
            self.empty_fallback = len(texts) != len(filtered_texts)
        else:
            self.kmeans = KMeans(n_clusters=actual_clusters, random_state=42, n_init=10)
            labels = self.kmeans.fit_predict(tfidf_matrix)
            centers = self.kmeans.cluster_centers_
            self.empty_fallback = len(texts) != len(filtered_texts)

        # Keep labels aligned with original texts (empty docs join topic 0).
        full_labels = np.zeros(len(texts), dtype=int)
        for position, original_index in enumerate(valid_indices):
            full_labels[original_index] = int(labels[position])
        self.labels_ = full_labels

        clusters: Dict[int, List[int]] = {}
        for original_index, label in enumerate(full_labels.tolist()):
            clusters.setdefault(int(label), []).append(original_index)

        result: Dict[int, Dict] = {}
        for label, indices in clusters.items():
            if actual_clusters == 1:
                center = np.asarray(centers).ravel()
            else:
                center = np.asarray(centers[label]).ravel()
            top_indices = center.argsort()[-10:][::-1]
            top_words = [str(self.feature_names[i]) for i in top_indices if i < len(self.feature_names)]
            # De-duplicate while preserving rank order.
            top_words = list(dict.fromkeys(top_words))
            result[int(label)] = {
                "keywords": top_words[:5],
                "top_words": top_words,
                "size": len(indices),
                "indices": indices,
            }

        return result

    def predict(self, texts: List[str]) -> List[int]:
        """对新文本预测话题；无模型时返回全 0 而不是抛错。"""
        texts = list(texts or [])
        if not texts:
            return []
        if self.vectorizer is None or self.kmeans is None:
            if self.labels_ is not None and len(self.labels_) == len(texts):
                return [int(label) for label in self.labels_]
            return [0] * len(texts)
        tokenized = [" ".join(tokenize(t, self.stopwords)) for t in texts]
        try:
            tfidf_matrix = self.vectorizer.transform(tokenized)
            return [int(label) for label in self.kmeans.predict(tfidf_matrix).tolist()]
        except Exception:
            return [0] * len(texts)


def cluster_posts(posts: List[Dict], n_clusters: int = TOPIC_CLUSTER_NUM) -> Tuple[List[Dict], Dict[int, Dict]]:
    """对帖子进行话题聚类，并将 topic_id 写回帖子。"""
    if not posts:
        return posts, {}

    texts = [str(p.get("content", "") or "") for p in posts]
    clusterer = TopicClusterer(n_clusters=n_clusters)
    topics = clusterer.fit(texts)
    labels = [int(label) for label in clusterer.labels_] if clusterer.labels_ is not None else [0] * len(posts)

    for post, label in zip(posts, labels):
        post["topic_id"] = int(label)

    # Recompute sizes from the final assignments so empty documents are
    # counted honestly in the fallback topic.
    for topic_id, info in topics.items():
        info["size"] = sum(1 for label in labels if label == topic_id)

    return posts, topics


__all__ = [
    "DEFAULT_STOPWORDS",
    "load_stopwords",
    "tokenize",
    "extract_keywords",
    "TopicClusterer",
    "cluster_posts",
]
