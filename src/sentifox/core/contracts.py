"""Core contracts shared by services, adapters, CLI and (later) the web UI.

These dataclasses are deliberately free of SQLite, HTTP, UI and simulation
imports.  They are the stable seam between adapters and the service layer.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from pathlib import Path
from typing import Any, Dict, List, Optional

from sentifox.core.errors import ConfigurationError
from sentifox.core.serialization import jsonable, utc_now_iso

SCHEMA_VERSION = "sentifox.run.v1"
ALGORITHM_VERSION = "sentifox-synchronous-v2"
SENTIMENT_RULE_VERSION = "keyword-rule-v1"


class RunMode(str, Enum):
    OFFLINE = "offline"
    ONLINE = "online"


class RunStatus(str, Enum):
    PENDING = "pending"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"


class StageStatus(str, Enum):
    PENDING = "pending"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"
    SKIPPED = "skipped"


class SourceKind(str, Enum):
    MOCK = "mock"
    LIVE = "live"
    UNKNOWN = "unknown"


def _default_data_dir() -> str:
    from sentifox.core import config

    return config.get_data_dir()


@dataclass
class RunConfig:
    """Everything needed to reproduce a run except the run id and timestamps.

    ``seed`` is the RNG seed only.  ``seed_nodes`` is the list of initially
    infected agent ids.  The legacy ``simulate --seed`` option keeps its
    historical meaning (node ids); new commands use an integer ``--seed``.
    """

    mode: str = RunMode.OFFLINE.value
    seed: int = 42
    seed_nodes: List[str] = field(default_factory=list)
    data_dir: str = field(default_factory=_default_data_dir)
    output_dir: str = ""
    source: str = SourceKind.MOCK.value
    keywords: List[str] = field(default_factory=lambda: ["品牌", "产品"])
    platforms: List[str] = field(default_factory=list)
    count: int = 50
    steps: int = 0
    simulation: bool = True
    max_posts: int = 2000
    sentiment_method: str = SENTIMENT_RULE_VERSION
    clock: Optional[str] = None
    report_limit: int = 200
    metadata: Dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        self.mode = str(self.mode).lower()
        if self.mode not in {item.value for item in RunMode}:
            raise ConfigurationError(f"mode must be 'offline' or 'online', got {self.mode!r}")
        self.source = str(self.source).lower()
        if self.source not in {item.value for item in SourceKind} | {"legacy"}:
            raise ConfigurationError(
                f"source must be mock/live/unknown/legacy, got {self.source!r}"
            )
        if self.mode == RunMode.OFFLINE.value and self.source == SourceKind.LIVE.value:
            raise ConfigurationError("live collection requires mode='online'")
        if self.mode == RunMode.ONLINE.value and self.source != SourceKind.LIVE.value:
            raise ConfigurationError(
                "online mode requires source='live'; mock data never masquerades as live"
            )
        if not isinstance(self.seed, int) or isinstance(self.seed, bool):
            raise ConfigurationError("seed must be an integer RNG seed")
        if self.seed < 0:
            raise ConfigurationError("seed must be non-negative")
        if self.count < 0:
            raise ConfigurationError("count must be >= 0")
        if self.steps < 0:
            raise ConfigurationError("steps must be >= 0")
        self.keywords = [str(item) for item in self.keywords if str(item).strip()]
        self.platforms = [str(item) for item in self.platforms if str(item).strip()]
        self.seed_nodes = [str(item) for item in self.seed_nodes if str(item).strip()]
        self.data_dir = str(Path(self.data_dir).expanduser())

    @property
    def rng_seed(self) -> int:
        """Explicit alias so callers cannot confuse it with seed_nodes."""
        return self.seed

    @property
    def initial_seed_nodes(self) -> List[str]:
        return list(self.seed_nodes)

    def to_dict(self) -> Dict[str, Any]:
        return jsonable(
            {
                "mode": self.mode,
                "seed": self.seed,
                "rng_seed": self.rng_seed,
                "seed_nodes": self.seed_nodes,
                "initial_seed_nodes": self.initial_seed_nodes,
                "data_dir": self.data_dir,
                "output_dir": self.output_dir,
                "source": self.source,
                "keywords": self.keywords,
                "platforms": self.platforms,
                "count": self.count,
                "steps": self.steps,
                "simulation": self.simulation,
                "max_posts": self.max_posts,
                "sentiment_method": self.sentiment_method,
                "clock": self.clock,
                "report_limit": self.report_limit,
                "metadata": self.metadata,
            }
        )


@dataclass
class StageRecord:
    name: str
    status: str = StageStatus.PENDING.value
    detail: str = ""
    error: str = ""
    started_at: str = ""
    finished_at: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return jsonable(self)


@dataclass
class RunManifest:
    run_id: str
    run_dir: str
    config: Dict[str, Any]
    mode: str = RunMode.OFFLINE.value
    source_kind: str = SourceKind.UNKNOWN.value
    algorithm_version: str = ALGORITHM_VERSION
    schema_version: str = SCHEMA_VERSION
    status: str = RunStatus.PENDING.value
    provenance: Dict[str, Any] = field(default_factory=dict)
    stages: Dict[str, StageRecord] = field(default_factory=dict)
    warnings: List[str] = field(default_factory=list)
    errors: List[str] = field(default_factory=list)
    artifacts: List[str] = field(default_factory=list)
    created_at: str = field(default_factory=utc_now_iso)
    finished_at: str = ""

    def stage(self, name: str) -> StageRecord:
        record = self.stages.get(name)
        if record is None:
            record = StageRecord(name=name)
            self.stages[name] = record
        return record

    def to_dict(self) -> Dict[str, Any]:
        payload = jsonable(self)
        payload["stages"] = [stage.to_dict() for stage in self.stages.values()]
        return payload


@dataclass
class RunEvent:
    event_type: str
    stage: str = ""
    message: str = ""
    level: str = "info"
    progress: Optional[float] = None
    step: Optional[int] = None
    timestamp: str = field(default_factory=utc_now_iso)
    data: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return jsonable(self)


@dataclass
class SimulationResult:
    """ADAPTER-neutral simulation output.

    The existing ``sentifox.simulation.sentifox_simulator.SimulationResult``
    remains the rich engine result.  This contract always exposes the same
    four views: ``snapshots``, ``graph``, ``emotion_samples`` and
    ``bdi_samples``.
    """

    snapshots: List[Dict[str, Any]] = field(default_factory=list)
    graph: Dict[str, Any] = field(default_factory=dict)
    emotion_samples: List[Dict[str, Any]] = field(default_factory=list)
    bdi_samples: List[Dict[str, Any]] = field(default_factory=list)
    bridge_nodes: List[Dict[str, Any]] = field(default_factory=list)
    seed_nodes: List[str] = field(default_factory=list)
    summary: Dict[str, Any] = field(default_factory=dict)
    engine: Dict[str, Any] = field(default_factory=dict)
    warnings: List[str] = field(default_factory=list)
    empty: bool = False

    def to_dict(self) -> Dict[str, Any]:
        return jsonable(self)


@dataclass
class Artifact:
    name: str
    path: str
    kind: str
    media_type: str = ""
    bytes: int = 0
    sha256: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return jsonable(self)


@dataclass
class RunResult:
    run_id: str
    status: str
    config: Dict[str, Any]
    manifest: RunManifest
    scope: Dict[str, Any] = field(default_factory=dict)
    provenance: Dict[str, Any] = field(default_factory=dict)
    analysis: Dict[str, Any] = field(default_factory=dict)
    simulation: Optional[SimulationResult] = None
    artifacts: List[Artifact] = field(default_factory=list)
    reports: Dict[str, str] = field(default_factory=dict)
    warnings: List[str] = field(default_factory=list)
    errors: List[str] = field(default_factory=list)
    conclusions: List[str] = field(default_factory=list)
    empty: bool = False
    started_at: str = field(default_factory=utc_now_iso)
    finished_at: str = ""

    @property
    def completed(self) -> bool:
        return self.status == RunStatus.COMPLETED.value

    def to_dict(self) -> Dict[str, Any]:
        return {
            "schema_version": SCHEMA_VERSION,
            "run_id": self.run_id,
            "status": self.status,
            "started_at": self.started_at,
            "finished_at": self.finished_at,
            "config": jsonable(self.config),
            "scope": jsonable(self.scope),
            "provenance": jsonable(self.provenance),
            "analysis": jsonable(self.analysis),
            "simulation": self.simulation.to_dict() if self.simulation else None,
            "artifacts": [item.to_dict() for item in self.artifacts],
            "reports": jsonable(self.reports),
            "warnings": list(self.warnings),
            "errors": list(self.errors),
            "conclusions": list(self.conclusions),
            "empty": bool(self.empty),
            "manifest": self.manifest.to_dict(),
        }


def ensure_run_id(prefix: str = "run") -> str:
    """Unique, filesystem-safe run id (ids are deliberately not reproducible)."""
    import secrets

    stamp = datetime.now().strftime("%Y%m%dT%H%M%S")
    return f"{prefix}-{stamp}-{secrets.token_hex(3)}"


__all__ = [
    "SCHEMA_VERSION",
    "ALGORITHM_VERSION",
    "SENTIMENT_RULE_VERSION",
    "RunMode",
    "RunStatus",
    "StageStatus",
    "SourceKind",
    "RunConfig",
    "StageRecord",
    "RunManifest",
    "RunEvent",
    "SimulationResult",
    "Artifact",
    "RunResult",
    "ensure_run_id",
]
