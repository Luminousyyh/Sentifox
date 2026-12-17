"""
RAG 文档处理模块
将舆情帖子转换为向量库文档，并管理同步。

Only validated embedding batches are written.  Offline mode raises a typed
``LLMNotConfiguredError`` / ``OptionalDependencyUnavailable`` instead of
inventing vectors.
"""
from typing import Any, Dict, List, Optional
from datetime import datetime

from sentifox.adapters.llm_client import get_llm_client
from sentifox.adapters.rag.vector_store import get_vector_store, validate_embeddings
from sentifox.core.errors import EmbeddingValidationError, VectorValidationError


def format_document(post: Dict[str, Any]) -> str:
    """将帖子格式化为文档字符串"""
    platform = post.get("platform", "")
    author = post.get("author", "")
    content = post.get("content", "")
    sentiment = post.get("sentiment_label", "")
    topic_id = post.get("topic_id", "")

    doc = f"[{platform}]"
    if author:
        doc += f" {author}:"
    doc += f" {content}"
    if sentiment:
        doc += f" [情感:{sentiment}]"
    if topic_id is not None:
        doc += f" [话题:{topic_id}]"
    return doc


def _prepare(posts: List[Dict[str, Any]]) -> tuple[List[str], List[str], List[Dict[str, Any]]]:
    ids: List[str] = []
    documents: List[str] = []
    metadatas: List[Dict[str, Any]] = []
    for post in posts:
        post_id = post.get("post_id", "")
        if not post_id:
            continue
        ids.append(str(post_id))
        documents.append(format_document(post))
        meta: Dict[str, Any] = {
            "platform": str(post.get("platform", "")),
            "sentiment_label": str(post.get("sentiment_label", "")),
            "author": str(post.get("author", "")),
            "likes": int(post.get("likes", 0) or 0),
        }
        topic_id = post.get("topic_id")
        if topic_id is not None:
            meta["topic_id"] = int(topic_id)
        publish_time = post.get("publish_time")
        if isinstance(publish_time, datetime):
            meta["publish_time"] = publish_time.isoformat()
        elif publish_time:
            meta["publish_time"] = str(publish_time)
        metadatas.append(meta)
    return ids, documents, metadatas


def sync_posts_to_vector_store(
    posts: List[Dict[str, Any]],
    batch_size: int = 100,
) -> int:
    """将帖子同步到向量库，返回实际写入数。

    A failed embedding batch raises before any document from that batch is
    written.  No zero-vector fallback exists.
    """
    if not posts:
        return 0
    if batch_size <= 0:
        raise VectorValidationError("batch_size must be positive")

    llm_client = get_llm_client()
    ids, documents, metadatas = _prepare(posts)
    if not ids:
        return 0

    written = 0
    for start in range(0, len(ids), batch_size):
        batch_ids = ids[start:start + batch_size]
        batch_docs = documents[start:start + batch_size]
        batch_metas = metadatas[start:start + batch_size]
        embeddings = llm_client.embeddings(batch_docs)
        if len(embeddings) != len(batch_docs):
            raise EmbeddingValidationError(
                f"embedding cardinality mismatch: {len(embeddings)} != {len(batch_docs)}"
            )
        embeddings = validate_embeddings(embeddings)
        dimension = len(embeddings[0]) if embeddings else None
        store = get_vector_store(
            provider=llm_client.provider,
            model=llm_client.embedding_model,
            dimension=dimension,
        )
        written += store.add_documents(
            ids=batch_ids,
            documents=batch_docs,
            embeddings=embeddings,
            metadatas=batch_metas,
        )
    return written


def sync_all_posts_from_db(
    platforms: Optional[List[str]] = None,
    limit: int = 5000,
) -> int:
    """从数据库全量同步帖子到向量库"""
    from sentifox.adapters.database import get_posts

    posts = get_posts(platforms=platforms, limit=limit)
    return sync_posts_to_vector_store(posts, batch_size=10)


__all__ = ["format_document", "sync_posts_to_vector_store", "sync_all_posts_from_db"]
