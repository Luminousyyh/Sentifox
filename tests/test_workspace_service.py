"""Public workspace API used by both CLI and Web."""
import json
from pathlib import Path

import pytest

from sentifox.adapters import database
from sentifox.core.config import data_dir_scope
from sentifox.core.contracts import RunConfig
from sentifox.services.workspace_service import WorkspaceService


def seed_workspace(tmp_path):
    with data_dir_scope(str(tmp_path)):
        database.init_db()
        database.insert_posts([
            {"post_id": "a", "platform": "微博", "author_id": "alice", "content": "品牌好", "publish_time": "2026-01-02 00:00:00", "sentiment_label": "positive"},
            {"post_id": "b", "platform": "知乎", "author_id": "bob", "content": "品牌坏", "publish_time": "2026-01-02 01:00:00", "sentiment_label": "negative"},
        ], source_kind="mock")
        database.insert_posts([{"post_id": "c", "platform": "微博", "author_id": "carol", "content": "旧数据", "publish_time": "2025-01-01 00:00:00"}])
        database.insert_edges([{"source_id": "alice", "target_id": "bob", "relation_type": "repost", "platform": "微博"}])


def test_empty_workspace_is_truthful_and_read_only(tmp_path):
    service = WorkspaceService(RunConfig(data_dir=str(tmp_path / "empty")))
    overview = service.overview()
    assert overview["total_posts"] == 0
    assert overview["sentiment_distribution"] == {"positive": 0, "negative": 0, "neutral": 0}
    assert overview["alerts"] == []
    assert overview["provenance"]["source_distribution"] == {}
    assert service.posts() == service.edges() == service.recent_runs() == []
    assert not (tmp_path / "empty").exists()


def test_filters_and_provenance_apply_to_all_views(tmp_path):
    seed_workspace(tmp_path)
    cfg = RunConfig(data_dir=str(tmp_path), platforms=["微博"], metadata={"start_time": "2026-01-01", "end_time": "2026-02-01"})
    service = WorkspaceService(cfg)
    overview = service.overview()
    assert overview["total_posts"] == 1
    assert overview["platform_distribution"] == {"微博": 1}
    assert overview["sentiment_distribution"]["positive"] == 1
    assert overview["provenance"]["source_distribution"] == {"mock": 1}
    assert [p["post_id"] for p in service.posts()] == ["a"]
    assert service.edges() == []  # bob is outside the selected scope
    assert sum(item["count"] for item in overview["trend"]) == 1
    assert WorkspaceService(RunConfig(data_dir=str(tmp_path))).overview()["provenance"]["source_distribution"] == {"mock": 2, "unknown": 1}


def register_run(tmp_path, *, status="completed", run_dir=None, artifacts=None):
    folder = run_dir or (tmp_path / "runs" / "run-safe")
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "report.html").write_text("safe", encoding="utf-8")
    manifest = {"run_id": "run-safe", "run_dir": str(folder), "status": status, "config": {"data_dir": str(tmp_path)}, "artifacts": ["report.html"]}
    payload = {"run_id": "run-safe", "status": status, "artifacts": artifacts or [{"name": "report.html", "path": str(folder / "report.html")}], "manifest": manifest}
    (folder / "run.json").write_text(json.dumps(payload), encoding="utf-8")
    (folder / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    with data_dir_scope(str(tmp_path)):
        database.init_db()
        database.insert_or_update_run("run-safe", mode="offline", source_kind="mock", status=status, config=manifest["config"], manifest=manifest)
    return folder


def test_run_loading_and_completed_artifact_allowlist(tmp_path):
    folder = register_run(tmp_path)
    service = WorkspaceService(RunConfig(data_dir=str(tmp_path)))
    assert service.load_run("run-safe")["manifest"]["run_id"] == "run-safe"
    assert service.report_artifact("run-safe", "report.html") == folder / "report.html"
    for name in ("../report.html", "run.json", "missing.html", str(folder / "report.html")):
        with pytest.raises((ValueError, FileNotFoundError)):
            service.report_artifact("run-safe", name)


def test_failed_and_outside_run_artifacts_are_rejected(tmp_path):
    register_run(tmp_path, status="failed")
    service = WorkspaceService(RunConfig(data_dir=str(tmp_path)))
    with pytest.raises(ValueError):
        service.report_artifact("run-safe", "report.html")
    outside = tmp_path / "outside"
    register_run(tmp_path, run_dir=outside)
    with pytest.raises(ValueError):
        service.report_artifact("run-safe", "report.html")


def test_clear_is_transactional_and_never_deletes_artifacts(tmp_path):
    seed_workspace(tmp_path)
    folder = register_run(tmp_path)
    with data_dir_scope(str(tmp_path)), database.get_connection() as conn:
        conn.execute("CREATE TRIGGER prevent_clear BEFORE DELETE ON posts BEGIN SELECT RAISE(ABORT, 'blocked'); END")
        conn.commit()
    service = WorkspaceService(RunConfig(data_dir=str(tmp_path)))
    with pytest.raises(Exception, match="blocked"):
        service.clear_data()
    assert service.overview()["total_posts"] == 3
    assert len(service.edges()) == 1
    with data_dir_scope(str(tmp_path)), database.get_connection() as conn:
        conn.execute("DROP TRIGGER prevent_clear")
        conn.commit()
    service.clear_data()
    assert service.overview()["total_posts"] == 0
    assert service.recent_runs() == []
    assert (folder / "report.html").exists()


def test_offline_online_features_fail_explicitly(tmp_path):
    from sentifox.core.errors import OfflineUnavailableError
    service = WorkspaceService(RunConfig(data_dir=str(tmp_path)))
    for operation in (lambda: service.ask("why?"), service.insight, service.sync_vectors):
        with pytest.raises(OfflineUnavailableError):
            operation()


def test_edge_provenance_filters_do_not_leak_other_sources(tmp_path):
    with data_dir_scope(str(tmp_path)):
        database.init_db()
        database.insert_posts([
            {"post_id": "a", "content": "good", "author_id": "alice", "platform": "微博", "publish_time": "2026-01-02 12:00:00"},
            {"post_id": "b", "content": "good", "author_id": "bob", "platform": "微博", "publish_time": "2026-01-02 12:00:00"},
        ], source_kind="mock", run_id="mock-run")
        database.insert_edges([{"source_id": "alice", "target_id": "bob", "relation_type": "repost", "platform": "微博", "timestamp": "2026-01-02 12:00:00"}], source_kind="live", run_id="live-run")
    service = WorkspaceService(RunConfig(data_dir=str(tmp_path), metadata={"source_kind": "mock"}))
    assert len(service.posts()) == 2
    assert service.edges() == []


def test_edge_time_filter_and_unknown_provenance(tmp_path):
    seed_workspace(tmp_path)
    with data_dir_scope(str(tmp_path)), database.get_connection() as conn:
        conn.execute("UPDATE graph_edges SET timestamp='2025-01-01 00:00:00'")
        conn.commit()
    service = WorkspaceService(RunConfig(data_dir=str(tmp_path), metadata={"start_time": "2026-01-01"}))
    assert len(service.posts()) == 2
    assert service.edges() == []
    edge = WorkspaceService(RunConfig(data_dir=str(tmp_path))).edges()[0]
    assert edge["source_kind"] == "unknown"


def test_load_run_cannot_resolve_another_run_manifest(tmp_path):
    folder = register_run(tmp_path)
    payload = json.loads((folder / "run.json").read_text())
    payload["manifest"]["run_id"] = "wrong"
    # manifest is authoritative in the DB as well as the file.
    with data_dir_scope(str(tmp_path)), database.get_connection() as conn:
        conn.execute("UPDATE runs SET manifest_json=?", (json.dumps(payload["manifest"]),))
        conn.commit()
    with pytest.raises(ValueError, match="run id"):
        WorkspaceService(RunConfig(data_dir=str(tmp_path))).load_run("run-safe")


def test_invalid_limits_rejected_even_without_database(tmp_path):
    with pytest.raises(ValueError):
        WorkspaceService(RunConfig(data_dir=str(tmp_path))).posts(-1)
