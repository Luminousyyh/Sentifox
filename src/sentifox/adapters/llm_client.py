"""OpenAI-compatible LLM adapter with typed failures and strict embeddings.

Base installations never import ``openai``.  The SDK is loaded lazily only
when a client is actually constructed.  Embedding responses are validated for
batch cardinality, index/order, dimension, finite values and non-zero norm
before the caller can write them anywhere.  A failed batch is never replaced
with zero vectors.
"""
from __future__ import annotations

import hashlib
import json
import math
import os
import time
from typing import Any, Dict, List, Optional, Sequence

from sentifox.core.config import LLM_CONFIG
from sentifox.core.errors import (
    EmbeddingValidationError,
    LLMNotConfiguredError,
    LLMRequestError,
    LLMResponseError,
    OptionalDependencyUnavailable,
)

PROVIDER_NAME = "openai-compatible"


class LLMClient:
    """统一 LLM 客户端（OpenAI 兼容协议）"""

    @property
    def provider(self) -> str:
        endpoint = self.base_url.rstrip("/")
        return PROVIDER_NAME + "-" + hashlib.sha256(endpoint.encode()).hexdigest()[:16]

    def __init__(
        self,
        *,
        api_key: Optional[str] = None,
        base_url: Optional[str] = None,
        chat_model: Optional[str] = None,
        embedding_model: Optional[str] = None,
        timeout: Optional[float] = None,
        max_retries: Optional[int] = None,
        client: Any = None,
        retry_delay: float = 1.0,
        sleep_func: Any = time.sleep,
    ):
        self.api_key = api_key if api_key is not None else os.environ.get("VOLCES_API_KEY", "") or LLM_CONFIG.get("api_key", "")
        self.base_url = base_url or LLM_CONFIG.get("base_url", "")
        self.chat_model = chat_model or LLM_CONFIG.get("chat_model", "")
        self.embedding_model = embedding_model or LLM_CONFIG.get("embedding_model", "")
        self.timeout = timeout if timeout is not None else LLM_CONFIG.get("timeout", 30)
        self.max_retries = max_retries if max_retries is not None else LLM_CONFIG.get("max_retries", 3)
        self.retry_delay = retry_delay
        self._sleep = sleep_func
        self._client = client
        self.embedding_dim: Optional[int] = None
        self._embedding_dims: Dict[tuple[str, str], int] = {}

    @property
    def client(self) -> Any:
        return self._ensure_client()

    @property
    def configured(self) -> bool:
        return bool(self.api_key or self._client is not None)

    def _ensure_client(self) -> Any:
        if self._client is not None:
            return self._client
        if not self.api_key:
            raise LLMNotConfiguredError(
                "online LLM request requires credentials (set VOLCES_API_KEY); "
                "offline mode never invents an LLM response"
            )
        try:
            from openai import OpenAI  # type: ignore
        except ImportError as exc:
            raise OptionalDependencyUnavailable(
                "online LLM support requires the 'online' extra (install sentifox[online])"
            ) from exc
        self._client = OpenAI(
            api_key=self.api_key,
            base_url=self.base_url,
            timeout=self.timeout,
            max_retries=self.max_retries,
        )
        return self._client

    # ── Chat ──────────────────────────────────────────────
    def chat_completion(
        self,
        messages: List[Dict[str, str]],
        model: Optional[str] = None,
        temperature: float = 0.7,
        max_tokens: int = 2048,
        stream: bool = False,
        response_format: Optional[Dict] = None,
    ) -> str:
        kwargs: Dict[str, Any] = {
            "model": model or self.chat_model,
            "messages": messages,
            "temperature": temperature,
            "max_tokens": max_tokens,
            "stream": stream,
        }
        if response_format:
            kwargs["response_format"] = response_format
        client = self._ensure_client()
        try:
            response = client.chat.completions.create(**kwargs)
        except Exception as exc:
            raise LLMRequestError(f"LLM chat request failed: {exc}") from exc
        if stream:
            return response  # type: ignore[return-value]
        try:
            content = response.choices[0].message.content
        except Exception as exc:
            raise LLMResponseError(f"malformed chat completion response: {exc}") from exc
        if content is None:
            raise LLMResponseError("chat completion returned no content")
        return content

    # ── Embeddings ────────────────────────────────────────
    def _response_items(self, response: Any) -> List[Any]:
        data = getattr(response, "data", None)
        if data is None and isinstance(response, dict):
            data = response.get("data")
        if not isinstance(data, (list, tuple)):
            raise LLMResponseError("embedding response has no data list")
        return list(data)

    @staticmethod
    def _item_vector(item: Any) -> Any:
        if isinstance(item, dict):
            return item.get("embedding")
        return getattr(item, "embedding", None)

    @staticmethod
    def _item_index(item: Any, fallback: int) -> int:
        if isinstance(item, dict):
            value = item.get("index")
        else:
            value = getattr(item, "index", None)
        if not isinstance(value, int) or isinstance(value, bool):
            raise EmbeddingValidationError("embedding response index must be an integer")
        return value

    def _validate_batch(
        self,
        vectors: Sequence[Sequence[Any]],
        expected_count: int,
        *,
        expected_dim: Optional[int] = None,
    ) -> List[List[float]]:
        if len(vectors) != expected_count:
            raise EmbeddingValidationError(
                f"embedding cardinality mismatch: expected {expected_count}, got {len(vectors)}"
            )
        validated: List[List[float]] = []
        batch_dim: Optional[int] = None
        for row_index, vector in enumerate(vectors):
            if vector is None or isinstance(vector, (str, bytes)):
                raise EmbeddingValidationError(f"embedding row {row_index} is not a numeric sequence")
            try:
                values = list(vector)
            except TypeError as exc:
                raise EmbeddingValidationError(
                    f"embedding row {row_index} is not a numeric sequence"
                ) from exc
            if not values:
                raise EmbeddingValidationError(f"embedding row {row_index} is empty")
            if batch_dim is None:
                batch_dim = len(values)
                expected = expected_dim
                if expected is not None and batch_dim != expected:
                    raise EmbeddingValidationError(
                        f"embedding dimension mismatch: expected {expected}, got {batch_dim}"
                    )
            elif len(values) != batch_dim:
                raise EmbeddingValidationError(
                    f"embedding dimension mismatch inside batch at row {row_index}: "
                    f"expected {batch_dim}, got {len(values)}"
                )
            clean: List[float] = []
            norm_sq = 0.0
            for col_index, raw in enumerate(values):
                if isinstance(raw, bool) or not isinstance(raw, (int, float)):
                    raise EmbeddingValidationError(
                        f"embedding value at row {row_index}, column {col_index} is not numeric"
                    )
                value = float(raw)
                if not math.isfinite(value):
                    raise EmbeddingValidationError(
                        f"embedding value at row {row_index}, column {col_index} is not finite"
                    )
                norm_sq += value * value
                clean.append(value)
            if norm_sq <= 0.0:
                raise EmbeddingValidationError(f"embedding row {row_index} is all zeros")
            validated.append(clean)
        return validated

    def embeddings(
        self,
        texts: List[str],
        model: Optional[str] = None,
        batch_size: int = 100,
        expected_dim: Optional[int] = None,
    ) -> List[List[float]]:
        texts = list(texts or [])
        if not texts:
            return []
        if batch_size <= 0:
            raise EmbeddingValidationError("batch_size must be positive")
        model = model or self.embedding_model
        identity = (self.provider, model)
        model_dim = self._embedding_dims.get(identity)
        if expected_dim is not None and model_dim is not None and expected_dim != model_dim:
            raise EmbeddingValidationError(
                f"embedding dimension mismatch: expected {model_dim}, got {expected_dim}"
            )
        dimension = expected_dim if expected_dim is not None else model_dim
        client = self._ensure_client()
        all_embeddings: List[List[float]] = []

        for start in range(0, len(texts), batch_size):
            batch = texts[start:start + batch_size]
            last_error: Optional[Exception] = None
            response = None
            for attempt in range(max(1, int(self.max_retries) + 1)):
                try:
                    response = client.embeddings.create(model=model, input=batch)
                    last_error = None
                    break
                except Exception as exc:
                    last_error = exc
                    text = str(exc)
                    rate_limited = any(
                        marker in text for marker in ("429", "RateLimit", "TooManyRequests")
                    )
                    if not rate_limited or attempt >= int(self.max_retries):
                        break
                    if self.retry_delay:
                        self._sleep(self.retry_delay * (2 ** attempt))
            if response is None:
                raise LLMRequestError(
                    f"embedding request failed for batch starting at {start}: {last_error}"
                ) from last_error

            items = self._response_items(response)
            if len(items) != len(batch):
                raise EmbeddingValidationError(
                    f"embedding cardinality mismatch for batch starting at {start}: "
                    f"expected {len(batch)}, got {len(items)}"
                )
            indexed = []
            seen = set()
            for position, item in enumerate(items):
                index = self._item_index(item, position)
                if index < 0 or index >= len(batch) or index in seen:
                    raise EmbeddingValidationError(
                        f"embedding batch index/order invalid at batch starting at {start}: {index}"
                    )
                seen.add(index)
                indexed.append((index, self._item_vector(item)))
            indexed.sort(key=lambda pair: pair[0])
            vectors = [vector for _, vector in indexed]
            validated = self._validate_batch(vectors, len(batch), expected_dim=dimension)
            if dimension is None:
                dimension = len(validated[0])
            all_embeddings.extend(validated)
        if dimension is not None:
            self._embedding_dims[identity] = dimension
            self.embedding_dim = dimension
        return all_embeddings

    def generate_json(
        self,
        messages: List[Dict[str, str]],
        model: Optional[str] = None,
        temperature: float = 0.3,
    ) -> Dict[str, Any]:
        content = self.chat_completion(
            messages,
            model=model,
            temperature=temperature,
            response_format={"type": "json_object"},
        )
        try:
            payload = json.loads(content or "{}")
        except (TypeError, ValueError) as exc:
            raise LLMResponseError(f"LLM did not return valid JSON: {exc}") from exc
        if not isinstance(payload, dict):
            raise LLMResponseError("LLM JSON response must be an object")
        return payload


# 全局单例
_llm_client: Optional[LLMClient] = None


def get_llm_client() -> LLMClient:
    """获取 LLM 客户端单例（未配置凭据时抛出 ``LLMNotConfiguredError``）。"""
    global _llm_client
    if _llm_client is None:
        _llm_client = LLMClient()
    return _llm_client


def reset_llm_client() -> None:
    global _llm_client
    _llm_client = None


__all__ = ["LLMClient", "get_llm_client", "reset_llm_client", "PROVIDER_NAME"]
