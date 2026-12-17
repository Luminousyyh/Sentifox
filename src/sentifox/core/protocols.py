"""Structural protocols and cooperative cancellation primitives.

The service layer depends on these protocols, not on concrete adapters.  They
are runtime-checkable so tests and alternative UIs can provide fakes without
inheriting from implementation classes.
"""
from __future__ import annotations

import threading
from typing import Any, Callable, Dict, List, Optional, Protocol, Sequence, runtime_checkable

from sentifox.core.contracts import RunEvent
from sentifox.core.errors import RunCancelled


@runtime_checkable
class CancellationSignal(Protocol):
    def is_cancelled(self) -> bool: ...

    def raise_if_cancelled(self) -> None: ...


class CancellationToken:
    """Thread-safe cooperative cancellation token.

    Services check it at stage and batch boundaries.  The simulation engine
    itself is only checked before/after ``run`` in Stage 2; Stage 3 adds the
    full instance-local RNG/step hook without changing the mathematics.
    """

    def __init__(self, event: Optional[threading.Event] = None):
        self._event = event or threading.Event()

    @property
    def event(self) -> threading.Event:
        return self._event

    def cancel(self) -> None:
        self._event.set()

    def is_cancelled(self) -> bool:
        return self._event.is_set()

    def wait(self, timeout: Optional[float] = None) -> bool:
        return self._event.wait(timeout)

    def raise_if_cancelled(self) -> None:
        if self.is_cancelled():
            raise RunCancelled("run cancelled by caller")


class NullCancellationToken(CancellationToken):
    """Token that is never cancelled (useful for tests and CLI one-shots)."""

    def cancel(self) -> None:  # pragma: no cover - intentional no-op
        pass

    def is_cancelled(self) -> bool:
        return False


@runtime_checkable
class EventCallback(Protocol):
    def __call__(self, event: RunEvent) -> None: ...


class EventEmitter:
    """Small wrapper that makes callback failures non-fatal."""

    def __init__(self, callback: Optional[Callable[[RunEvent], Any]] = None):
        self.callback = callback
        self.events: List[RunEvent] = []

    def emit(
        self,
        event_type: str,
        *,
        stage: str = "",
        message: str = "",
        level: str = "info",
        progress: Optional[float] = None,
        step: Optional[int] = None,
        data: Optional[Dict[str, Any]] = None,
    ) -> RunEvent:
        event = RunEvent(
            event_type=event_type,
            stage=stage,
            message=message,
            level=level,
            progress=progress,
            step=step,
            data=data or {},
        )
        self.events.append(event)
        if self.callback is not None:
            try:
                self.callback(event)
            except Exception:
                # A UI callback must never crash the service.
                pass
        return event


@runtime_checkable
class DataSourceProtocol(Protocol):
    def acquire(self, config: Any, cancel: CancellationSignal | None = None) -> Any: ...


@runtime_checkable
class SentimentAnalyzerProtocol(Protocol):
    name: str

    def analyze_posts(self, posts: List[Dict[str, Any]]) -> List[Dict[str, Any]]: ...


@runtime_checkable
class LLMClientProtocol(Protocol):
    @property
    def provider(self) -> str: ...

    @property
    def embedding_model(self) -> str: ...

    def chat_completion(self, messages: List[Dict[str, str]], **kwargs: Any) -> str: ...

    def embeddings(self, texts: Sequence[str], **kwargs: Any) -> List[List[float]]: ...


@runtime_checkable
class VectorStoreProtocol(Protocol):
    def add_documents(
        self,
        ids: List[str],
        documents: List[str],
        embeddings: Optional[List[List[float]]] = None,
        metadatas: Optional[List[Dict[str, Any]]] = None,
    ) -> None: ...

    def query(self, **kwargs: Any) -> Dict[str, Any]: ...


__all__ = [
    "CancellationSignal",
    "CancellationToken",
    "NullCancellationToken",
    "EventCallback",
    "EventEmitter",
    "DataSourceProtocol",
    "SentimentAnalyzerProtocol",
    "LLMClientProtocol",
    "VectorStoreProtocol",
]
