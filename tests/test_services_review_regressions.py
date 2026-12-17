"""Offline regressions for the six bounded shared-service review findings."""
from contextlib import closing
import json
import os
from pathlib import Path
import socket
import sqlite3
from types import SimpleNamespace

import pytest

from sentifox.adapters import database
from sentifox.adapters.llm_client import LLMClient
from sentifox.adapters.rag import document_processor
from sentifox.adapters.rag.vector_store import VectorStore, build_collection_name
from sentifox.core import config as paths
from sentifox.core.contracts import RunConfig
from sentifox.core.errors import EmbeddingValidationError, MigrationError, MigrationVerificationError
from sentifox.core.protocols import CancellationToken
from sentifox.services.data_service import IngestBundle
from sentifox.services.migration_service import LegacyMigrationService
from sentifox.services.pipeline_service import PipelineService


@pytest.fixture(autouse=True)
def forbid_network(monkeypatch):
    def forbidden(*args, **kwargs):
        pytest.fail("review regressions must not access the network")
    monkeypatch.setattr(socket.socket, "connect", forbidden)
    monkeypatch.setattr(socket, "create_connection", forbidden)


def _alert_source(path, details=("same", "same")):
    database.init_db(str(path))
    with closing(sqlite3.connect(path)) as conn, conn:
        conn.executemany(
            "INSERT INTO alerts(alert_type,severity,message,details,triggered_at) "
            "VALUES ('negative','high','repeated alert',?,'2026-01-01 00:00:00')",
            [(value,) for value in details],
        )
    return path


def test_migration_rejects_hard_link_before_changing_source(tmp_path):
    source = tmp_path / "legacy.db"
    database.init_db(str(source))
    with closing(sqlite3.connect(source)) as conn, conn:
        conn.execute("DROP TABLE runs")
        conn.execute("DROP TABLE data_provenance")
    original = source.read_bytes()
    target_dir = tmp_path / "target"
    target_dir.mkdir()
    os.link(source, target_dir / "sentiment.db")

    with pytest.raises(MigrationError, match="same"):
        LegacyMigrationService().migrate(str(source), data_dir=str(target_dir))

    assert source.read_bytes() == original
    assert not (target_dir / "migration-backups").exists()


@pytest.mark.parametrize("existing_count", [0, 1])
def test_alert_migration_preserves_multiplicity_and_is_idempotent(tmp_path, existing_count):
    source = _alert_source(tmp_path / "legacy.db")
    original = source.read_bytes()
    target = tmp_path / "target" / "sentiment.db"
    database.init_db(str(target))
    with closing(sqlite3.connect(target)) as conn, conn:
        for _ in range(existing_count):
            conn.execute(
                "INSERT INTO alerts(alert_type,severity,message,details,triggered_at) "
                "VALUES ('negative','high','repeated alert','same','2026-01-01 00:00:00')"
            )
    service = LegacyMigrationService()

    first = service.migrate(str(source), data_dir=str(target.parent))

    assert first.verified
    assert first.source_counts["alerts"] == first.target_counts["alerts"] == 2
    assert first.inserted["alerts"] == 2 - existing_count
    assert first.skipped["alerts"] == existing_count
    again = service.migrate(str(source), data_dir=str(target.parent))
    assert again.status == "noop"
    assert again.inserted["alerts"] == 0
    assert again.skipped["alerts"] == 2
    assert source.read_bytes() == original


def test_alert_migration_compares_the_full_payload(tmp_path):
    source = _alert_source(tmp_path / "legacy.db", details=("first details", "other details"))
    target_dir = tmp_path / "target"

    report = LegacyMigrationService().migrate(str(source), data_dir=str(target_dir))

    assert report.verified
    with closing(sqlite3.connect(report.target_path)) as conn:
        assert conn.execute("SELECT details FROM alerts ORDER BY id").fetchall() == [
            ("first details",), ("other details",),
        ]
    assert LegacyMigrationService().migrate(str(source), data_dir=str(target_dir)).status == "noop"


def test_alert_verification_rejects_missing_duplicate_and_rolls_back(tmp_path, monkeypatch):
    source = _alert_source(tmp_path / "legacy.db")
    service = LegacyMigrationService()
    original_insert = service._insert_alerts

    def lose_duplicate(conn, rows):
        counts = original_insert(conn, rows)
        conn.execute("DELETE FROM alerts WHERE id > (SELECT MIN(id) FROM alerts)")
        return counts

    monkeypatch.setattr(service, "_insert_alerts", lose_duplicate)
    target_dir = tmp_path / "target"
    with pytest.raises(MigrationVerificationError, match="alert"):
        service.migrate(str(source), data_dir=str(target_dir))
    with closing(sqlite3.connect(target_dir / "sentiment.db")) as conn:
        assert conn.execute("SELECT COUNT(*) FROM alerts").fetchone()[0] == 0


@pytest.mark.parametrize("kind", ["post", "edge"])
def test_duplicate_insert_does_not_attach_new_provenance(tmp_path, kind):
    with paths.data_dir_scope(str(tmp_path)):
        database.init_db()
        with database.get_connection() as conn, conn:
            if kind == "post":
                conn.execute("INSERT INTO posts(post_id,platform,content) VALUES ('same','legacy','original')")
            else:
                conn.execute(
                    "INSERT INTO graph_edges(source_id,target_id,relation_type,weight) "
                    "VALUES ('a','b','reply',1)"
                )
        if kind == "post":
            inserted = database.insert_posts(
                [{"post_id": "same", "platform": "new", "content": "replacement"}],
                source_kind="live", run_id="new-run", adapter="live-adapter",
            )
            stored = database.get_posts()[0]
            assert stored["content"] == "original"
            assert stored["platform"] == "legacy"
        else:
            inserted = database.insert_edges(
                [{"source_id": "a", "target_id": "b", "relation_type": "reply", "weight": 9}],
                source_kind="live", run_id="new-run", adapter="live-adapter",
            )
            stored = database.get_edges()[0]
            assert stored["weight"] == 1
        assert inserted == 0
        assert stored["source_kind"] == "unknown"
        assert stored["run_id"] is None
        with database.get_connection() as conn:
            assert conn.execute("SELECT COUNT(*) FROM data_provenance").fetchone()[0] == 0


@pytest.mark.parametrize("cancel_at", ["vectors", "simulate-skipped", "report-started"])
def test_pipeline_cancellation_never_publishes_success(tmp_path, monkeypatch, cancel_at):
    token = CancellationToken()

    def sync(*args, **kwargs):
        if cancel_at == "vectors":
            token.cancel()
        return 0

    def on_event(event):
        if cancel_at == "simulate-skipped" and event.stage == "simulate" and event.event_type == "stage_skipped":
            token.cancel()
        if cancel_at == "report-started" and event.stage == "report" and event.event_type == "stage_started":
            token.cancel()

    monkeypatch.setattr(document_processor, "sync_posts_to_vector_store", sync)
    bundle = IngestBundle(
        posts=[{"post_id": "p", "platform": "test", "content": "local fixture"}],
        source_kind="live", adapter="local-test", requested_count=1,
    )
    data = SimpleNamespace(acquire=lambda *a: bundle, persist=lambda *a, **k: {"posts": 0, "edges": 0})
    analysis = SimpleNamespace(analyze=lambda *a: {
        "post_count": 1, "empty": False, "sentiment": {"method": "keyword-rule-v1"},
        "platforms": {"test": 1},
    })
    config = RunConfig(
        mode="online", source="live", steps=0, data_dir=str(tmp_path),
        metadata={"sync_vectors": True},
    )

    result = PipelineService(data=data, analysis=analysis, simulation=object()).run(
        config, cancel=token, on_event=on_event,
    )

    assert token.is_cancelled()
    assert result.status == result.manifest.status == "cancelled"
    assert result.artifacts == [] and result.reports == {}
    run_dir = Path(result.manifest.run_dir)
    assert not (run_dir / "report.html").exists()
    assert not (run_dir / "run.json").exists()
    for filename in ("manifest.json", "diagnostics.json"):
        assert json.loads((run_dir / filename).read_text(encoding="utf-8"))["status"] == "cancelled"
    with paths.data_dir_scope(str(tmp_path)):
        assert database.get_run(result.run_id)["status"] == "cancelled"


class _Collection:
    def __init__(self, name):
        self.name = name
        self.rows = {}

    def count(self):
        return len(self.rows)

    def get(self, ids):
        return {"ids": [key for key in ids if key in self.rows]}

    def add(self, ids, documents, embeddings, **kwargs):
        self.rows.update(zip(ids, zip(documents, embeddings)))


class _VectorClient:
    def __init__(self):
        self.collections = {}

    def get_or_create_collection(self, name, **kwargs):
        return self.collections.setdefault(name, _Collection(name))


def test_dimension_inference_reopens_the_correct_collection():
    client = _VectorClient()
    store = VectorStore(client=client, provider="provider", model="model")
    assert store.get_count() == 0

    assert store.add_documents(["p"], ["document"], [[1.0, 0.0]]) == 1

    expected = build_collection_name(provider="provider", model="model", dimension=2)
    assert store.collection_name == store.collection.name == expected
    fresh = VectorStore(client=client, provider="provider", model="model", dimension=2)
    assert fresh.get_count() == 1
    unset = build_collection_name(provider="provider", model="model")
    assert client.collections[unset].count() == 0


class _EmbeddingAPI:
    def __init__(self):
        self.dimensions = {"model-a": 2, "model-b": 3}

    def create(self, *, model, input):
        vector = [1.0] + [0.0] * (self.dimensions[model] - 1)
        return {"data": [{"index": index, "embedding": vector} for index in range(len(input))]}


def test_embedding_dimensions_follow_each_model_and_still_reject_drift():
    api = _EmbeddingAPI()
    client = LLMClient(client=SimpleNamespace(embeddings=api), max_retries=0)
    assert len(client.embeddings(["a"], model="model-a")[0]) == 2

    assert len(client.embeddings(["b"], model="model-b")[0]) == 3
    assert len(client.embeddings(["a again"], model="model-a")[0]) == 2
    api.dimensions["model-a"] = 4
    with pytest.raises(EmbeddingValidationError, match="dimension"):
        client.embeddings(["invalid drift"], model="model-a")


def test_embedding_dimensions_follow_provider_identity():
    api = _EmbeddingAPI()
    client = LLMClient(
        client=SimpleNamespace(embeddings=api), base_url="https://provider-a.test/v1", max_retries=0,
    )
    assert len(client.embeddings(["a"], model="model-a")[0]) == 2
    client.base_url = "https://provider-b.test/v1"
    api.dimensions["model-a"] = 3

    assert len(client.embeddings(["b"], model="model-a")[0]) == 3
    client.base_url = "https://provider-a.test/v1"
    with pytest.raises(EmbeddingValidationError, match="dimension"):
        client.embeddings(["wrong dimension at original provider"], model="model-a")
