"""ChromaDB-backed vector store (optional ``online`` extra).

The module imports without Chroma installed.  Collection names include the
embedding provider, model and dimension so vectors from different models can
never be mixed.  Every batch is validated before a single document is written.
"""
from __future__ import annotations

import hashlib
import math
import os
import re
from typing import Any, Dict, List, Optional, Sequence

from sentifox.core.config import RAG_CONFIG, get_vector_db_path
from sentifox.core.errors import (
    OptionalDependencyUnavailable,
    VectorStoreError,
    VectorValidationError,
)


def _slug(value: Any) -> str:
    text = re.sub(r"[^a-zA-Z0-9_-]+", "_", str(value or "unknown")).strip("_")
    return (text or "unknown")[:24]


def build_collection_name(
    base: Optional[str] = None,
    provider: str = "unknown",
    model: str = "unknown",
    dimension: Optional[int] = None,
) -> str:
    """Deterministic, Chroma-safe collection name keyed by model identity."""
    base = base or RAG_CONFIG.get("collection_name", "sentiment_posts")
    identity = f"{base}|{provider}|{model}|{dimension}"
    digest = hashlib.sha256(identity.encode("utf-8")).hexdigest()[:16]
    return f"{_slug(base)}__{_slug(model)[:12]}__{dimension or 'unset'}__{digest}"[:63]


def validate_embeddings(
    embeddings: Sequence[Sequence[Any]],
    *,
    expected_dim: Optional[int] = None,
    label: str = "embedding",
) -> List[List[float]]:
    """Validate all vectors before any write.  Raises on the first bad row."""
    checked: List[List[float]] = []
    dim = expected_dim
    for row_index, vector in enumerate(embeddings):
        if vector is None or isinstance(vector, (str, bytes)):
            raise VectorValidationError(f"{label} row {row_index} is not a numeric sequence")
        try:
            values = list(vector)
        except TypeError as exc:
            raise VectorValidationError(
                f"{label} row {row_index} is not a numeric sequence"
            ) from exc
        if not values:
            raise VectorValidationError(f"{label} row {row_index} is empty")
        if dim is None:
            dim = len(values)
        elif len(values) != dim:
            raise VectorValidationError(
                f"{label} dimension mismatch at row {row_index}: expected {dim}, got {len(values)}"
            )
        clean: List[float] = []
        norm_sq = 0.0
        for col_index, raw in enumerate(values):
            if isinstance(raw, bool) or not isinstance(raw, (int, float)):
                raise VectorValidationError(
                    f"{label} value at row {row_index}, column {col_index} is not numeric"
                )
            value = float(raw)
            if not math.isfinite(value):
                raise VectorValidationError(
                    f"{label} value at row {row_index}, column {col_index} is not finite"
                )
            norm_sq += value * value
            clean.append(value)
        if norm_sq <= 0.0:
            raise VectorValidationError(f"{label} row {row_index} is all zeros")
        checked.append(clean)
    return checked


class VectorStore:
    """向量存储管理器"""

    def __init__(
        self,
        collection_name: Optional[str] = None,
        persist_path: Optional[str] = None,
        *,
        client: Any = None,
        collection: Any = None,
        provider: str = "unknown",
        model: str = "unknown",
        dimension: Optional[int] = None,
    ):
        self.base_collection_name = collection_name or RAG_CONFIG.get("collection_name", "sentiment_posts")
        self.provider = provider
        self.model = model
        self.dimension = dimension
        self.collection_name = build_collection_name(
            self.base_collection_name, provider=provider, model=model, dimension=dimension
        )
        self.persist_path = persist_path or get_vector_db_path()
        self._client = client
        self._collection = collection
        self._collection_injected = collection is not None

    @property
    def client(self) -> Any:
        if self._client is None:
            try:
                import chromadb  # type: ignore
                from chromadb.config import Settings  # type: ignore
            except ImportError as exc:
                raise OptionalDependencyUnavailable(
                    "vector search requires the 'online' extra (install sentifox[online])"
                ) from exc
            os.makedirs(self.persist_path, exist_ok=True)
            self._client = chromadb.PersistentClient(
                path=self.persist_path,
                settings=Settings(anonymized_telemetry=False),
            )
        return self._client

    @property
    def collection(self) -> Any:
        if self._collection is None:
            metadata: Dict[str, Any] = {
                "hnsw:space": "cosine",
                "provider": str(self.provider),
                "model": str(self.model),
            }
            if self.dimension:
                metadata["dimension"] = int(self.dimension)
            try:
                self._collection = self.client.get_or_create_collection(
                    name=self.collection_name,
                    metadata=metadata,
                    embedding_function=None,
                )
            except Exception as exc:
                raise VectorStoreError(f"failed to open vector collection: {exc}") from exc
        return self._collection

    def add_documents(
        self,
        ids: List[str],
        documents: List[str],
        embeddings: Optional[List[List[float]]] = None,
        metadatas: Optional[List[Dict[str, Any]]] = None,
    ) -> int:
        """Add documents; validate the whole input before touching the store."""
        ids = list(ids or [])
        documents = list(documents or [])
        if not ids and not documents:
            return 0
        if len(ids) != len(documents):
            raise VectorValidationError(
                f"ids/documents cardinality mismatch: {len(ids)} != {len(documents)}"
            )
        if len(set(ids)) != len(ids):
            raise VectorValidationError("duplicate ids inside one vector batch")
        if embeddings is None:
            raise VectorValidationError("explicit validated embeddings are required; automatic model downloads are disabled")
        if embeddings is not None:
            if len(embeddings) != len(ids):
                raise VectorValidationError(
                    f"embeddings cardinality mismatch: {len(embeddings)} != {len(ids)}"
                )
            embeddings = validate_embeddings(embeddings, expected_dim=self.dimension)
            if self.dimension is None:
                self.dimension = len(embeddings[0])
                self.collection_name = build_collection_name(
                    self.base_collection_name, self.provider, self.model, self.dimension
                )
                # A count/query may already have opened the dimensionless
                # namespace. Reopen using the now validated dimension. Keep
                # explicitly injected test/adapter collections intact.
                if not self._collection_injected:
                    self._collection = None
        if metadatas is not None and len(metadatas) != len(ids):
            raise VectorValidationError(
                f"metadatas cardinality mismatch: {len(metadatas)} != {len(ids)}"
            )

        try:
            existing = self.collection.get(ids=ids)["ids"]
        except Exception as exc:
            raise VectorStoreError(f"failed to query existing ids: {exc}") from exc
        existing_set = set(existing)

        new_ids: List[str] = []
        new_docs: List[str] = []
        new_embeds: List[List[float]] = []
        new_metas: List[Dict[str, Any]] = []
        for index, doc_id in enumerate(ids):
            if doc_id in existing_set:
                continue
            new_ids.append(doc_id)
            new_docs.append(documents[index])
            if embeddings is not None:
                new_embeds.append(embeddings[index])
            if metadatas is not None:
                new_metas.append(metadatas[index])

        if not new_ids:
            return 0

        kwargs: Dict[str, Any] = {"ids": new_ids, "documents": new_docs}
        if embeddings is not None:
            kwargs["embeddings"] = new_embeds
        if metadatas is not None:
            kwargs["metadatas"] = new_metas
        try:
            self.collection.add(**kwargs)
        except Exception as exc:
            raise VectorStoreError(f"failed to add vector batch: {exc}") from exc
        return len(new_ids)

    def query(
        self,
        query_embeddings: Optional[List[List[float]]] = None,
        query_texts: Optional[List[str]] = None,
        n_results: int = 5,
        where: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        kwargs: Dict[str, Any] = {"n_results": n_results}
        if query_embeddings:
            kwargs["query_embeddings"] = validate_embeddings(
                query_embeddings, expected_dim=self.dimension, label="query embedding"
            )
        elif query_texts:
            raise VectorValidationError("query requires explicit embeddings; automatic model downloads are disabled")
        else:
            raise VectorValidationError("必须提供 query_embeddings 或 query_texts")
        if where:
            kwargs["where"] = where
        try:
            return self.collection.query(**kwargs)
        except Exception as exc:
            raise VectorStoreError(f"vector query failed: {exc}") from exc

    def delete_by_ids(self, ids: List[str]) -> None:
        try:
            self.collection.delete(ids=list(ids))
        except Exception as exc:
            raise VectorStoreError(f"failed to delete vector ids: {exc}") from exc

    def get_count(self) -> int:
        try:
            return int(self.collection.count())
        except Exception as exc:
            raise VectorStoreError(f"failed to count vectors: {exc}") from exc

    def clear(self) -> None:
        try:
            self.client.delete_collection(self.collection_name)
        except Exception as exc:
            raise VectorStoreError(f"failed to clear vector collection: {exc}") from exc
        self._collection = None


# 全局单例（按 collection 名称隔离）
_vector_stores: Dict[str, VectorStore] = {}


def get_vector_store(
    *,
    provider: str = "unknown",
    model: str = "unknown",
    dimension: Optional[int] = None,
    collection_name: Optional[str] = None,
    persist_path: Optional[str] = None,
) -> VectorStore:
    name = build_collection_name(collection_name, provider=provider, model=model, dimension=dimension)
    key = f"{name}|{persist_path or get_vector_db_path()}"
    if key not in _vector_stores:
        _vector_stores[key] = VectorStore(
            collection_name=collection_name,
            persist_path=persist_path,
            provider=provider,
            model=model,
            dimension=dimension,
        )
    return _vector_stores[key]


def reset_vector_store() -> None:
    _vector_stores.clear()


__all__ = [
    "build_collection_name",
    "validate_embeddings",
    "VectorStore",
    "get_vector_store",
    "reset_vector_store",
]
