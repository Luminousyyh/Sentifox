"""Typed exceptions shared by the service, adapter and interface layers.

Callers must never have to parse an error string to know what failed.  The
legacy modules used to return ``"[错误] ..."`` strings from the LLM client and
zero vectors from failed embedding batches; Stage 2 replaces that with the
exceptions below.
"""
from __future__ import annotations


class SentifoxError(Exception):
    """Base class for all application errors."""


class ConfigurationError(SentifoxError):
    """Invalid user configuration or incompatible option combination."""


class OptionalDependencyUnavailable(SentifoxError):
    """An optional extra (``ml``/``online``/``web``) is not installed."""


class OfflineUnavailableError(OptionalDependencyUnavailable):
    """The requested capability is intentionally unavailable in offline mode."""


class CredentialsMissingError(ConfigurationError):
    """An online request was made without the required credentials."""


class LiveSourceError(SentifoxError):
    """A live collection failed.  Mock data is never substituted."""


class DatabaseError(SentifoxError):
    """SQLite access failed."""


class AnalysisError(SentifoxError):
    """Analysis could not be completed."""


class SimulationError(SentifoxError):
    """Simulation could not be completed."""


class ReportError(SentifoxError):
    """Report generation or writing failed."""


class LLMError(SentifoxError):
    """Base class for typed LLM failures."""


class LLMNotConfiguredError(LLMError):
    """No API key/client is configured for an online LLM request."""


class LLMRequestError(LLMError):
    """The provider rejected a chat or embedding request."""


class LLMResponseError(LLMError):
    """The provider returned a malformed response."""


class EmbeddingValidationError(LLMError):
    """An embedding batch failed cardinality/order/dimension/value checks."""


class VectorStoreError(SentifoxError):
    """Vector store unavailable or failed."""


class VectorValidationError(VectorStoreError):
    """Documents/embeddings failed validation before an insert."""


class MigrationError(SentifoxError):
    """Legacy data migration could not start or complete."""


class MigrationVerificationError(MigrationError):
    """Migration verification failed; the target transaction was rolled back."""


class RunCancelled(SentifoxError):
    """Cooperative cancellation was requested."""


__all__ = [
    "SentifoxError",
    "ConfigurationError",
    "OptionalDependencyUnavailable",
    "OfflineUnavailableError",
    "CredentialsMissingError",
    "LiveSourceError",
    "DatabaseError",
    "AnalysisError",
    "SimulationError",
    "ReportError",
    "LLMError",
    "LLMNotConfiguredError",
    "LLMRequestError",
    "LLMResponseError",
    "EmbeddingValidationError",
    "VectorStoreError",
    "VectorValidationError",
    "MigrationError",
    "MigrationVerificationError",
    "RunCancelled",
]
