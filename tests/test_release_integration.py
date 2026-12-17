"""Release acceptance across service, persistence and safe report boundaries."""
import json
from pathlib import Path

from sentifox.core.contracts import RunConfig, RunManifest, RunResult
from sentifox.core.serialization import safe_script_json
from sentifox.services.pipeline_service import PipelineService
from sentifox.services.report_service import ReportService
from sentifox.services.workspace_service import WorkspaceService


def test_script_json_cannot_close_its_container():
    malicious = "</script><img src=x onerror=window.PWNED=1>&\u2028\u2029"
    encoded = safe_script_json({"text": malicious})
    assert "</script>" not in encoded
    assert "<img" not in encoded
    assert json.loads(encoded)["text"] == malicious


def test_completed_report_is_scoped_and_accessible_by_manifest(tmp_path):
    config = RunConfig(data_dir=str(tmp_path), count=8, steps=0)
    result = PipelineService().run(config)
    assert result.status == "completed", result.errors
    workspace = WorkspaceService(config)
    assert workspace.overview()["total_posts"] == 8
    persisted = workspace.load_run(result.run_id)
    assert persisted["manifest"] == result.manifest.to_dict()
    assert persisted["config"] == result.config
    assert persisted["analysis"]["post_count"] == 8
    for name in ("run.json", "report.html"):
        path = workspace.report_artifact(result.run_id, name)
        assert path.is_file()
        assert path.parent == Path(result.manifest.run_dir)
    assert all(row["source_kind"] == "mock" for row in workspace.posts())


def test_empty_report_draws_no_reassuring_conclusion(tmp_path):
    result = PipelineService().run(RunConfig(data_dir=str(tmp_path), count=0, steps=3))
    assert result.status == "completed", result.errors
    assert result.empty
    assert not result.conclusions
    report = Path(result.reports["html"]).read_text(encoding="utf-8")
    assert "No data available" in report
    assert "整体平稳" not in report


def test_report_text_is_escaped_and_local(tmp_path):
    evil = '</script><img src=x onerror="window.PWNED=1">'
    result = RunResult(run_id="safe", status="completed", config={},
        manifest=RunManifest(run_id="safe", run_dir=str(tmp_path), config={}, status="completed"),
        analysis={"post_count": 1, "posts_preview": [{"post_id": "evil", "content": evil}], "conclusions": [evil]},
        provenance={"source_kind": "mock", "mode": "offline"})
    artifacts, paths = ReportService().write(result, tmp_path)
    report = Path(paths["html"]).read_text(encoding="utf-8")
    assert evil not in report
    assert "&lt;img" in report
    assert '<script src="http' not in report
    assert '<link href="http' not in report
    assert {item.name for item in artifacts} == {"report.html", "run.json"}



def test_legacy_simulation_export_is_safe_and_standalone(tmp_path):
    from types import SimpleNamespace
    from sentifox.simulation.simulation_report import generate_simulation_report
    evil = '</script><img src=x onerror="window.PWNED=1">'
    result = SimpleNamespace(timeline=[], agent_logs={evil: []}, events=[], final_graph_stats={}, interventions_applied=[])
    path = generate_simulation_report(result, {"entities": [{"entity_id": "a", "name": evil}], "relations": []},
        cognitive_data={"bdi_samples": [{"agent_name": evil, "reasoning": [evil]}]}, output_path=str(tmp_path / "legacy.html"))
    report = Path(path).read_text(encoding="utf-8")
    assert evil not in report
    assert "innerHTML" not in report
    assert '<script src="http' not in report
    assert "textContent" in report
    assert "\\u003c/script" in report



def test_person_entities_use_person_color_in_console_graph():
    import pytest
    pytest.importorskip("plotly")
    from sentifox.interfaces.visualization.console import graph_at, CYAN
    rendered = graph_at({"entities": [{"entity_id": "a", "name": "Alice", "entity_type": "person"}], "relations": []})
    assert rendered["nodes"][0]["color"] == CYAN
    assert rendered["nodes"][0]["shape"] == "dot"
