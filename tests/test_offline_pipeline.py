from pathlib import Path
import json
import socket
import sys

import pytest

from sentifox.adapters import database
from sentifox.core.config import data_dir_scope
from sentifox.core.contracts import RunConfig
from sentifox.core.protocols import CancellationToken
from sentifox.services.pipeline_service import PipelineService


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    def deny(*args, **kwargs):
        raise AssertionError("network access prohibited")
    monkeypatch.setattr(socket.socket, "connect", deny)
    monkeypatch.setattr(socket, "create_connection", deny)
    monkeypatch.setattr(socket, "getaddrinfo", deny)


def test_full_pipeline_uses_real_simulator_and_local_artifacts(tmp_path, monkeypatch):
    for module in ("torch", "transformers", "openai", "chromadb"):
        monkeypatch.setitem(sys.modules, module, None)
    events = []
    config = RunConfig(data_dir=str(tmp_path), count=18, steps=3, metadata={"sync_vectors": True})
    result = PipelineService().run(config, on_event=events.append)
    assert result.status == "completed", result.errors
    assert result.simulation.snapshots
    assert result.simulation.emotion_samples
    assert result.simulation.bdi_samples
    assert result.manifest.source_kind == 'mock'
    assert result.analysis['sentiment']['method'].startswith('keyword-rule')
    assert result.provenance['sentiment_method'] == result.analysis['sentiment']['method']
    for artifact in result.artifacts:
        assert Path(artifact.path).is_file()
    run_dir = Path(result.manifest.run_dir)
    assert json.loads((run_dir / 'manifest.json').read_text(encoding='utf-8')) == result.manifest.to_dict()
    assert json.loads((run_dir / 'run.json').read_text(encoding='utf-8')) == result.to_dict()
    with data_dir_scope(str(tmp_path)):
        posts = database.get_posts()
        assert len(posts) == 18
        assert all(p['sentiment_label'] in {'positive','negative','neutral'} for p in posts)
        assert all(p['topic_id'] is not None for p in posts)
        assert all(p['source_kind'] == 'mock' for p in posts)
        with database.get_connection() as conn:
            row = conn.execute('SELECT status, manifest_json FROM runs').fetchone()
            assert row['status'] == 'completed'
            assert json.loads(row['manifest_json']) == result.manifest.to_dict()
    assert events[-1].event_type == 'run_finished'


def test_pipeline_determinism_without_run_ids(tmp_path):
    a = PipelineService().run(RunConfig(data_dir=str(tmp_path/'a'), seed=7, count=12, steps=2))
    b = PipelineService().run(RunConfig(data_dir=str(tmp_path/'b'), seed=7, count=12, steps=2))
    assert a.status == b.status == 'completed', (a.errors, b.errors)
    assert a.analysis == b.analysis
    assert a.simulation.snapshots == b.simulation.snapshots
    assert a.simulation.emotion_samples == b.simulation.emotion_samples
    assert a.simulation.bdi_samples == b.simulation.bdi_samples


def test_empty_and_cancelled_runs_are_truthful(tmp_path):
    empty = PipelineService().run(RunConfig(data_dir=str(tmp_path/'empty'), count=0))
    assert empty.status == 'completed', empty.errors
    assert empty.empty and empty.conclusions == [] and empty.simulation is None
    html = Path(empty.reports['html']).read_text(encoding='utf-8')
    assert 'No data available' in html
    token = CancellationToken()
    token.cancel()
    cancelled = PipelineService().run(RunConfig(data_dir=str(tmp_path/'cancel')), cancel=token)
    assert cancelled.status == 'cancelled'
    assert cancelled.artifacts == [] and cancelled.reports == {}
    assert not (Path(cancelled.manifest.run_dir)/'report.html').exists()
