from pathlib import Path
import json
import sqlite3
import threading
from concurrent.futures import ThreadPoolExecutor

import pytest

from sentifox.core import config as paths
from sentifox.core.contracts import RunConfig
from sentifox.adapters import database
from sentifox.services.data_service import DataService, IngestBundle
from sentifox.services.pipeline_service import PipelineService


def post(key="p", **kw):
    return dict(post_id=key, platform="test", content="great product", **kw)


def test_context_paths_do_not_block_other_threads(tmp_path):
    barrier = threading.Barrier(2, timeout=2)
    def worker(name):
        with paths.data_dir_scope(str(tmp_path / name)):
            barrier.wait()
            database.init_db()
            database.insert_posts([post(name)])
            return paths.get_data_dir()
    with ThreadPoolExecutor(2) as pool:
        futures = [pool.submit(worker, name) for name in ("a", "b")]
        assert [f.result() for f in futures] == [str(tmp_path / n) for n in ("a", "b")]
    for name in ("a", "b"):
        with paths.data_dir_scope(str(tmp_path / name)):
            assert [p["post_id"] for p in database.get_posts()] == [name]


def test_persist_rolls_back_posts_edges_and_provenance_together(tmp_path):
    with paths.data_dir_scope(str(tmp_path)):
        database.init_db()
        with database.get_connection() as conn:
            conn.execute("CREATE TRIGGER fail_edge BEFORE INSERT ON graph_edges BEGIN SELECT RAISE(ABORT, 'broken edge'); END")
            conn.commit()
        bundle = IngestBundle(posts=[post()], edges=[dict(source_id="a", target_id="b", relation_type="reply")], source_kind="mock")
        with pytest.raises(Exception, match="broken edge"):
            DataService().persist(bundle, run_id="broken")
        with database.get_connection() as conn:
            for table in ("posts", "graph_edges", "data_provenance"):
                assert conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0] == 0


def test_invalid_row_raises_and_rolls_back_batch(tmp_path):
    with paths.data_dir_scope(str(tmp_path)):
        database.init_db()
        with pytest.raises(Exception):
            database.insert_posts([post("valid"), dict(post_id="invalid", platform="test")])
        assert database.get_posts() == []


def test_top_level_provenance_survives_storage(tmp_path):
    with paths.data_dir_scope(str(tmp_path)):
        database.init_db()
        database.insert_posts([post(source_kind="live")])
        assert database.get_posts()[0]["source_kind"] == "live"


def test_pipeline_final_documents_match_terminal_result(tmp_path):
    result = PipelineService().run(RunConfig(data_dir=str(tmp_path), count=4))
    assert result.status == "completed", result.errors
    run_dir = Path(result.manifest.run_dir)
    payload = json.loads((run_dir / "run.json").read_text(encoding="utf-8"))
    manifest = json.loads((run_dir / "manifest.json").read_text(encoding="utf-8"))
    assert manifest == result.manifest.to_dict()
    assert payload["manifest"] == manifest
    assert payload["reports"] == result.reports
    assert {a["name"] for a in payload["artifacts"]} == {a.name for a in result.artifacts}
    assert all(s["status"] in {"completed", "skipped"} for s in manifest["stages"])


def test_manifest_db_failure_is_failed_without_success_downloads(tmp_path, monkeypatch):
    def fail(*a, **kw):
        raise sqlite3.OperationalError("manifest disk full")
    monkeypatch.setattr(database, "insert_or_update_run", fail)
    result = PipelineService().run(RunConfig(data_dir=str(tmp_path), count=2))
    assert result.status == "failed"
    assert result.reports == {}
    assert result.artifacts == []
    assert not (Path(result.manifest.run_dir) / "report.html").exists()
    assert json.loads((Path(result.manifest.run_dir) / "manifest.json").read_text(encoding="utf-8"))["status"] == "failed"
