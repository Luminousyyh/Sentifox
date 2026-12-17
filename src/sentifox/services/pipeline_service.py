"""Synchronous pipeline orchestration shared by CLI (and later the web UI).

The service owns storage/report access, emits ``RunEvent``s, honours a
``threading.Event``-backed cancellation token at stage boundaries and writes
each run into a unique directory.  Failed/cancelled runs never publish the
success-report artifacts from a previous run.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, List, Optional

from sentifox.adapters import database
from sentifox.core import config as app_config
from sentifox.core.contracts import (
    ALGORITHM_VERSION,
    RunConfig,
    RunEvent,
    RunManifest,
    RunResult,
    RunStatus,
    StageStatus,
    ensure_run_id,
)
from sentifox.core.errors import (
    LLMNotConfiguredError,
    OptionalDependencyUnavailable,
    RunCancelled,
    VectorStoreError,
)
from sentifox.core.protocols import CancellationSignal, EventEmitter, NullCancellationToken
from sentifox.core.serialization import utc_now_iso
from sentifox.services.analysis_service import AnalysisService
from sentifox.services.data_service import DataService, IngestBundle
from sentifox.services.report_service import ReportService
from sentifox.services.simulation_service import SimulationService

EXPECTED_STAGES = ("prepare", "ingest", "analyze", "persist", "simulate", "report")


def _unique_run_dir(root: Path, run_id: str) -> Path:
    candidate = root / run_id
    if not candidate.exists():
        return candidate
    for index in range(1, 1000):
        alternative = root / f"{run_id}-{index:02d}"
        if not alternative.exists():
            return alternative
    raise RuntimeError(f"unable to allocate a unique run directory under {root}")


class PipelineService:
    """Deterministic offline analysis -> simulation -> report orchestration."""

    def __init__(
        self,
        *,
        data: Optional[DataService] = None,
        analysis: Optional[AnalysisService] = None,
        simulation: Optional[SimulationService] = None,
        reports: Optional[ReportService] = None,
    ):
        self.data = data or DataService()
        self.analysis = analysis or AnalysisService()
        self.simulation = simulation or SimulationService()
        self.reports = reports or ReportService()

    def run(
        self,
        config: RunConfig,
        cancel: Optional[CancellationSignal] = None,
        on_event: Optional[Any] = None,
    ) -> RunResult:
        cancel = cancel or NullCancellationToken()
        emitter = EventEmitter(on_event)
        started_at = utc_now_iso()
        run_id = ensure_run_id("run")
        data_dir = Path(config.data_dir).expanduser().resolve()
        if config.output_dir:
            run_root = Path(config.output_dir).expanduser().resolve()
        else:
            run_root = data_dir / "runs"
        run_root.mkdir(parents=True, exist_ok=True)
        run_dir = _unique_run_dir(run_root, run_id)

        manifest = RunManifest(
            run_id=run_id,
            run_dir=str(run_dir),
            config=config.to_dict(),
            mode=config.mode,
            source_kind=config.source,
            algorithm_version=ALGORITHM_VERSION,
            status=RunStatus.RUNNING.value,
            provenance={
                "run_id": run_id,
                "mode": config.mode,
                "source_kind": config.source,
                "requested_source": config.source,
                "sentiment_method": config.sentiment_method,
                "algorithm_version": ALGORITHM_VERSION,
                "data_dir": str(data_dir),
                "db_path": str(data_dir / "sentiment.db"),
                "clock": config.clock,
            },
        )
        result = RunResult(
            run_id=run_id,
            status=RunStatus.RUNNING.value,
            config=config.to_dict(),
            manifest=manifest,
            provenance=dict(manifest.provenance),
            started_at=started_at,
        )

        current_stage = ""
        bundle: Optional[IngestBundle] = None

        def start_stage(name: str, message: str) -> None:
            nonlocal current_stage
            current_stage = name
            record = manifest.stage(name)
            record.status = StageStatus.RUNNING.value
            record.started_at = utc_now_iso()
            emitter.emit("stage_started", stage=name, message=message, progress=0.0)

        def finish_stage(name: str, detail: str = "") -> None:
            record = manifest.stage(name)
            record.status = StageStatus.COMPLETED.value
            record.detail = detail
            record.finished_at = utc_now_iso()
            emitter.emit("stage_completed", stage=name, message=detail or name, progress=1.0)

        def skip_stage(name: str, detail: str) -> None:
            record = manifest.stage(name)
            record.status = StageStatus.SKIPPED.value
            record.detail = detail
            record.started_at = record.started_at or utc_now_iso()
            record.finished_at = utc_now_iso()
            emitter.emit("stage_skipped", stage=name, message=detail, level="warning")

        try:
            with app_config.data_dir_scope(str(data_dir)):
                # ── prepare ──────────────────────────────
                start_stage("prepare", "creating unique run directory")
                run_dir.mkdir(parents=True, exist_ok=False)
                database.init_db()
                finish_stage("prepare", str(run_dir))
                cancel.raise_if_cancelled()

                # ── ingest ───────────────────────────────
                start_stage("ingest", f"acquiring {config.source} data")
                bundle = self.data.acquire(config, cancel)
                manifest.source_kind = bundle.source_kind
                result.provenance.update(
                    {
                        "source_kind": bundle.source_kind,
                        "adapter": bundle.adapter,
                        "requested_count": bundle.requested_count,
                        "truncated": bundle.truncated,
                    }
                )
                result.warnings.extend(bundle.warnings)
                manifest.warnings.extend(bundle.warnings)
                finish_stage("ingest", f"{len(bundle.posts)} posts, {len(bundle.edges)} edges")
                cancel.raise_if_cancelled()

                # ── analyze ──────────────────────────────
                start_stage("analyze", "sentiment, topics, graph and KOL analysis")
                analysis = self.analysis.analyze(bundle.posts, bundle.edges, config, cancel)
                result.analysis = analysis
                result.warnings.extend(analysis.get("warnings", []))
                manifest.warnings.extend(analysis.get("warnings", []))
                result.conclusions = list(analysis.get("conclusions", []))
                result.empty = bool(analysis.get("empty"))
                finish_stage(
                    "analyze",
                    f"{analysis.get('post_count', 0)} posts, sentiment={analysis.get('sentiment', {}).get('method')}",
                )
                cancel.raise_if_cancelled()

                # ── persist ──────────────────────────────
                start_stage("persist", "writing posts, edges and provenance")
                persisted = self.data.persist(bundle, run_id=run_id, adapter=bundle.adapter)
                finish_stage(
                    "persist",
                    f"inserted {persisted['posts']} posts, {persisted['edges']} edges",
                )
                cancel.raise_if_cancelled()

                # ── optional vector sync (never silently faked) ──
                if config.metadata.get("sync_vectors") and config.mode == "offline":
                    skip_stage("vectors", "offline vector/RAG unavailable; no request attempted")
                    result.warnings.append("vector sync skipped: offline mode")
                elif config.metadata.get("sync_vectors"):
                    start_stage("vectors", "optional vector sync")
                    try:
                        from sentifox.adapters.rag.document_processor import sync_posts_to_vector_store

                        written = sync_posts_to_vector_store(bundle.posts, batch_size=10)
                        finish_stage("vectors", f"{written} vectors written")
                    except (OptionalDependencyUnavailable, LLMNotConfiguredError, VectorStoreError) as exc:
                        skip_stage("vectors", f"offline vector/RAG unavailable: {exc}")
                        result.warnings.append(f"vector sync skipped: {exc}")
                        manifest.warnings.append(f"vector sync skipped: {exc}")
                elif config.mode == "offline":
                    # Make the optional boundary explicit without trying a
                    # network or model call.
                    result.provenance["rag_available"] = False
                    result.provenance["llm_available"] = False

                cancel.raise_if_cancelled()

                # ── simulate ─────────────────────────────
                if config.steps > 0 and config.simulation and not result.empty:
                    start_stage("simulate", "driving existing cognitive SentifoxSimulator")
                    simulation = self.simulation.run(
                        bundle.posts, bundle.edges, config, cancel=cancel, events=emitter
                    )
                    result.simulation = simulation
                    result.warnings.extend(simulation.warnings)
                    manifest.warnings.extend(simulation.warnings)
                    finish_stage("simulate", f"{len(simulation.snapshots)} snapshots")
                    cancel.raise_if_cancelled()
                else:
                    reason = (
                        "no data" if result.empty else
                        "disabled by config" if config.steps <= 0 or not config.simulation else
                        "skipped"
                    )
                    skip_stage("simulate", f"simulation skipped: {reason}")
                    if result.empty:
                        result.warnings.append("simulation skipped because no data was available")
                        manifest.warnings.append("simulation skipped because no data was available")

                scope = {
                    "mode": config.mode,
                    "requested_count": bundle.requested_count,
                    "accepted_posts": len(bundle.posts),
                    "accepted_edges": len(bundle.edges),
                    "platforms": config.platforms or sorted(analysis.get("platforms", {})),
                    "keywords": config.keywords,
                    "clock": config.clock or "fixed mock default",
                    "truncated": bundle.truncated or bool(analysis.get("preview_truncated")),
                    "missing": bundle.missing,
                    "max_posts": config.max_posts,
                    "preview_limit": config.report_limit,
                }
                result.scope = scope
                result.provenance.update(
                    {
                        "source_kind": bundle.source_kind,
                        "adapter": bundle.adapter,
                        "sentiment_method": analysis.get("sentiment", {}).get("method"),
                        "post_count": analysis.get("post_count", 0),
                        "truncated": scope["truncated"],
                        "missing": scope["missing"],
                    }
                )
                if result.empty:
                    result.warnings.append("empty data set: no conclusions were generated")
                    manifest.warnings.append("empty data set: no conclusions were generated")

                # ── report ───────────────────────────────
                cancel.raise_if_cancelled()
                start_stage("report", "writing JSON and standalone safe HTML")
                cancel.raise_if_cancelled()
                result.status = RunStatus.COMPLETED.value
                result.finished_at = utc_now_iso()
                manifest.status = result.status
                manifest.finished_at = result.finished_at
                finish_stage("report", "report.html, run.json")

        except RunCancelled as exc:
            result.status = RunStatus.CANCELLED.value
            result.finished_at = utc_now_iso()
            result.warnings.append(str(exc))
            manifest.warnings.append(str(exc))
            if current_stage:
                manifest.stage(current_stage).status = StageStatus.CANCELLED.value
                manifest.stage(current_stage).detail = str(exc)
                manifest.stage(current_stage).finished_at = utc_now_iso()
        except Exception as exc:
            result.status = RunStatus.FAILED.value
            result.finished_at = utc_now_iso()
            message = f"{type(exc).__name__}: {exc}"
            result.errors.append(message)
            manifest.errors.append(message)
            if current_stage:
                manifest.stage(current_stage).status = StageStatus.FAILED.value
                manifest.stage(current_stage).error = message
                manifest.stage(current_stage).finished_at = utc_now_iso()
        finally:
            if not result.finished_at:
                result.finished_at = utc_now_iso()
            status = result.status
            if status == RunStatus.RUNNING.value:
                status = RunStatus.FAILED.value
                result.status = status
                result.errors.append("pipeline finished without a terminal status")

            for stage_name in EXPECTED_STAGES:
                record = manifest.stage(stage_name)
                if record.status in (StageStatus.PENDING.value, StageStatus.RUNNING.value):
                    if status == RunStatus.CANCELLED.value:
                        record.status = StageStatus.CANCELLED.value
                        record.detail = "remaining stage cancelled"
                    elif status == RunStatus.FAILED.value:
                        record.status = StageStatus.SKIPPED.value
                        record.detail = "remaining stage skipped after failure"
                    record.finished_at = utc_now_iso()

            manifest.status = status
            manifest.finished_at = result.finished_at
            manifest.warnings = list(dict.fromkeys(manifest.warnings))
            manifest.errors = list(manifest.errors)
            result.warnings = list(dict.fromkeys(result.warnings))

            manifest.provenance = dict(result.provenance)

            def fail_finalization(message: str) -> None:
                result.status = manifest.status = RunStatus.FAILED.value
                result.errors.append(message)
                manifest.errors = list(result.errors)
                record = manifest.stage("report")
                record.status = StageStatus.FAILED.value
                record.error = message
                record.finished_at = utc_now_iso()
                result.artifacts = []
                result.reports = {}
                manifest.artifacts = []

            try:
                result.artifacts, result.reports = self.reports.write(result, run_dir)
            except Exception as exc:
                fail_finalization(f"report finalization failed: {exc}")
                try:
                    self.reports.write(result, run_dir)
                except Exception as diagnostic_exc:
                    result.errors.append(f"diagnostics write failed: {diagnostic_exc}")
                    manifest.errors = list(result.errors)

            try:
                with app_config.data_dir_scope(str(data_dir)):
                    database.insert_or_update_run(
                        run_id, mode=config.mode, source_kind=manifest.source_kind,
                        status=result.status, config=config.to_dict(), manifest=manifest.to_dict(),
                    )
            except Exception as exc:
                fail_finalization(f"run manifest persistence failed: {exc}")
                try:
                    self.reports.write(result, run_dir)
                except Exception as diagnostic_exc:
                    result.errors.append(f"diagnostics write failed: {diagnostic_exc}")
                    manifest.errors = list(result.errors)

            emitter.emit(
                "run_finished",
                message=f"run {result.status}",
                level="info" if result.status == RunStatus.COMPLETED.value else "error",
                progress=1.0,
                data={"run_id": run_id, "status": result.status},
            )

        return result


__all__ = ["PipelineService", "EXPECTED_STAGES"]
