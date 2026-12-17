"""Safe JSON/serialisation helpers for services, reports and tests.

Only the standard library is used so these helpers also work in a base
installation with no optional extras.
"""
from __future__ import annotations

import dataclasses
import hashlib
import json
import os
import tempfile
from datetime import date, datetime, timezone
from enum import Enum
from pathlib import Path
from typing import Any, Mapping


def utc_now_iso() -> str:
    """Current UTC timestamp in a stable, JSON-friendly form."""
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def jsonable(value: Any) -> Any:
    """Recursively convert values into JSON-safe primitives."""
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    if isinstance(value, Enum):
        return jsonable(value.value)
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if isinstance(value, Path):
        return str(value)
    if dataclasses.is_dataclass(value) and not isinstance(value, type):
        return jsonable(dataclasses.asdict(value))
    if isinstance(value, Mapping):
        return {str(key): jsonable(item) for key, item in value.items()}
    if isinstance(value, (set, frozenset)):
        return [jsonable(item) for item in sorted(value, key=lambda item: str(item))]
    if isinstance(value, (list, tuple)):
        return [jsonable(item) for item in value]
    # numpy scalars/arrays and similar containers are common in the
    # simulation layer.  Avoid importing numpy here.
    if hasattr(value, "tolist"):
        try:
            return jsonable(value.tolist())
        except Exception:  # pragma: no cover - defensive
            pass
    if hasattr(value, "item"):
        try:
            return jsonable(value.item())
        except Exception:  # pragma: no cover - defensive
            pass
    return str(value)


def dumps(value: Any, *, indent: int | None = 2, sort_keys: bool = True) -> str:
    """Deterministic-ish JSON string with non-ASCII text preserved."""
    return json.dumps(
        jsonable(value),
        ensure_ascii=False,
        indent=indent,
        sort_keys=sort_keys,
        default=str,
        allow_nan=False,
    )


def safe_script_json(value: Any) -> str:
    """Encode JSON that is safe to embed in a ``<script>`` element.

    ``</script>``, HTML comments and JS line separators cannot terminate the
    script context because all angle brackets, ampersands and U+2028/U+2029
    are escaped as JSON unicode escapes.  The result is still valid JSON.
    """
    text = json.dumps(
        jsonable(value),
        ensure_ascii=False,
        separators=(",", ":"),
        sort_keys=True,
        default=str,
        allow_nan=False,
    )
    return (
        text.replace("&", "\\u0026")
        .replace("<", "\\u003c")
        .replace(">", "\\u003e")
        .replace("\u2028", "\\u2028")
        .replace("\u2029", "\\u2029")
    )


def sha256_bytes(payload: bytes) -> str:
    return hashlib.sha256(payload).hexdigest()


def sha256_text(text: str) -> str:
    return sha256_bytes(text.encode("utf-8"))


def sha256_file(path: str | Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def atomic_write_text(path: str | Path, text: str, *, encoding: str = "utf-8") -> Path:
    """Write text to a sibling temp file then atomically replace ``path``."""
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, temp_name = tempfile.mkstemp(prefix=f".{target.name}.", suffix=".tmp", dir=str(target.parent))
    try:
        with os.fdopen(fd, "w", encoding=encoding, newline="") as handle:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temp_name, target)
    except BaseException:
        try:
            os.unlink(temp_name)
        except OSError:
            pass
        raise
    return target


def atomic_write_json(path: str | Path, value: Any, *, indent: int | None = 2) -> Path:
    return atomic_write_text(path, dumps(value, indent=indent) + "\n")


def stable_checksum(value: Any) -> str:
    """Checksum used by migration verification and artifact manifests."""
    return sha256_text(dumps(value, indent=None, sort_keys=True))


__all__ = [
    "utc_now_iso",
    "jsonable",
    "dumps",
    "safe_script_json",
    "sha256_bytes",
    "sha256_text",
    "sha256_file",
    "atomic_write_text",
    "atomic_write_json",
    "stable_checksum",
]
