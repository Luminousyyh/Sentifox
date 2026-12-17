"""Unified JSON + standalone safe HTML report writer.

No CDN or external asset is referenced.  All human text is HTML-escaped and
the embedded JSON is encoded for the script context.  Failed/cancelled runs
only receive a truthful manifest/diagnostics file; they never produce a
``report.html`` that could be mistaken for a successful artifact.
"""
from __future__ import annotations

import html
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from sentifox.core.contracts import Artifact, RunResult, RunStatus
from sentifox.core.errors import ReportError
from sentifox.core.serialization import (
    atomic_write_json,
    atomic_write_text,
    dumps,
    safe_script_json,
    sha256_file,
    utc_now_iso,
)


def _esc(value: Any) -> str:
    return html.escape("" if value is None else str(value), quote=True)


def _pct(value: Any) -> str:
    try:
        return f"{float(value) * 100:.1f}%"
    except (TypeError, ValueError):
        return "n/a"


def _table(headers: List[str], rows: List[List[Any]]) -> str:
    head = "".join(f"<th>{_esc(item)}</th>" for item in headers)
    body = "".join(
        "<tr>" + "".join(f"<td>{_esc(cell)}</td>" for cell in row) + "</tr>" for row in rows
    )
    if not body:
        body = f'<tr><td colspan="{len(headers)}" class="muted">No rows.</td></tr>'
    return f"<table><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table>"


def _list(items: List[Any]) -> str:
    if not items:
        return '<p class="muted">None.</p>'
    return "<ul>" + "".join(f"<li>{_esc(item)}</li>" for item in items) + "</ul>"


class ReportService:
    """Write the run manifest, unified JSON and standalone HTML report."""

    def write_manifest(self, result: RunResult, run_dir: Path) -> Artifact:
        result.manifest.status = result.status
        result.manifest.finished_at = result.finished_at or utc_now_iso()
        result.manifest.warnings = list(result.warnings)
        result.manifest.errors = list(result.errors)
        result.manifest.artifacts = [artifact.name for artifact in result.artifacts]
        path = Path(run_dir) / "manifest.json"
        try:
            atomic_write_json(path, result.manifest.to_dict())
        except Exception as exc:
            raise ReportError(f"failed to write run manifest: {exc}") from exc
        return Artifact(
            name="manifest.json",
            path=str(path),
            kind="manifest",
            media_type="application/json",
            bytes=path.stat().st_size,
            sha256=sha256_file(path),
        )

    def write(self, result: RunResult, run_dir: Path) -> Tuple[List[Artifact], Dict[str, str]]:
        run_dir = Path(run_dir)
        run_dir.mkdir(parents=True, exist_ok=True)
        if result.status != RunStatus.COMPLETED.value:
            result.artifacts = []
            result.reports = {}
            # A late persistence/report error must revoke success downloads.
            for name in ("report.html", "run.json"):
                (run_dir / name).unlink(missing_ok=True)
            self.write_manifest(result, run_dir)
            atomic_write_json(run_dir / "diagnostics.json", result.to_dict())
            return [], {}

        html_path = run_dir / "report.html"
        json_path = run_dir / "run.json"
        html_artifact = Artifact(
            name="report.html", path=str(html_path), kind="report", media_type="text/html"
        )
        # A document cannot contain its own checksum/size. Those two fields
        # deliberately remain empty for the self-referencing JSON artifact.
        json_artifact = Artifact(
            name="run.json", path=str(json_path), kind="result", media_type="application/json"
        )
        result.artifacts = [html_artifact, json_artifact]
        result.reports = {"html": str(html_path), "json": str(json_path)}
        result.manifest.artifacts = [item.name for item in result.artifacts]
        result.manifest.provenance = dict(result.provenance)
        result.manifest.warnings = list(result.warnings)
        result.manifest.errors = list(result.errors)
        html_tmp = run_dir / ".report.html.tmp"
        json_tmp = run_dir / ".run.json.tmp"
        try:
            atomic_write_text(html_tmp, self._render_html(result))
            html_artifact.bytes = html_tmp.stat().st_size
            html_artifact.sha256 = sha256_file(html_tmp)
            atomic_write_json(json_tmp, result.to_dict())
            html_tmp.replace(html_path)
            json_tmp.replace(json_path)
            self.write_manifest(result, run_dir)
            return list(result.artifacts), dict(result.reports)
        except Exception as exc:
            for temp in (html_tmp, json_tmp):
                temp.unlink(missing_ok=True)
            raise ReportError(f"failed to write report: {exc}") from exc

    # ── HTML ──────────────────────────────────────────────
    def _render_html(self, result: RunResult) -> str:
        payload = result.to_dict()
        provenance = result.provenance or {}
        scope = result.scope or {}
        analysis = result.analysis or {}
        sentiment = analysis.get("sentiment", {})
        simulation = result.simulation
        empty = bool(result.empty or analysis.get("empty"))

        status_class = "ok" if result.status == RunStatus.COMPLETED.value else "bad"
        source_kind = _esc(provenance.get("source_kind", "unknown"))
        mode = _esc(provenance.get("mode", scope.get("mode", "unknown")))
        method = _esc(sentiment.get("method", provenance.get("sentiment_method", "unknown")))

        scope_rows = [
            ["posts analyzed", scope.get("accepted_posts", analysis.get("post_count", 0))],
            ["requested count", scope.get("requested_count", "n/a")],
            ["platforms", ", ".join(scope.get("platforms", [])) or "all available"],
            ["keywords", ", ".join(scope.get("keywords", [])) or "n/a"],
            ["input clock", scope.get("clock") or "fixed mock default"],
            ["truncated", "yes" if scope.get("truncated") else "no"],
            ["missing", ", ".join(scope.get("missing", [])) or "none"],
        ]
        provenance_rows = [
            ["run id", result.run_id],
            ["mode", mode],
            ["source kind", source_kind],
            ["sentiment method", method],
            ["algorithm version", provenance.get("algorithm_version", "unknown")],
            ["data directory", provenance.get("data_dir", "unknown")],
            ["database", provenance.get("db_path", "unknown")],
        ]

        if empty:
            analysis_html = (
                '<div class="empty"><strong>No data available.</strong> '
                "This report deliberately draws no conclusions from an empty data set.</div>"
            )
        else:
            topic_rows = [
                [item.get("topic_id"), item.get("size"), ", ".join(item.get("keywords", [])[:5])]
                for item in analysis.get("topics", [])
            ]
            influencer_rows = [
                [
                    item.get("author"),
                    item.get("platform"),
                    item.get("post_count"),
                    f"{float(item.get('pagerank', 0)):.4f}",
                ]
                for item in analysis.get("influencers", [])[:10]
            ]
            post_rows = [
                [
                    item.get("post_id"),
                    item.get("platform"),
                    item.get("author"),
                    item.get("sentiment_label"),
                    item.get("topic_id"),
                    item.get("content"),
                ]
                for item in analysis.get("posts_preview", [])
            ]
            analysis_html = f"""
<section>
  <h2>Analysis</h2>
  <div class="metric-grid">
    <div class="metric"><div class="metric-label">Posts</div><div class="metric-value">{_esc(analysis.get("post_count", 0))}</div></div>
    <div class="metric"><div class="metric-label">Positive</div><div class="metric-value">{_esc(sentiment.get("counts", {}).get("positive", 0))}</div></div>
    <div class="metric"><div class="metric-label">Negative</div><div class="metric-value">{_esc(sentiment.get("counts", {}).get("negative", 0))}</div></div>
    <div class="metric"><div class="metric-label">Neutral</div><div class="metric-value">{_esc(sentiment.get("counts", {}).get("neutral", 0))}</div></div>
    <div class="metric"><div class="metric-label">Negative share</div><div class="metric-value">{_pct(sentiment.get("negative_ratio", 0))}</div></div>
  </div>
  <h3>Descriptive conclusions</h3>
  {_list(analysis.get("conclusions", []))}
  <h3>Topics</h3>
  {_table(["topic", "posts", "keywords"], topic_rows)}
  <h3>Propagation graph</h3>
  {_table(["nodes", "edges", "density", "components"], [[analysis.get("graph", {}).get("nodes"), analysis.get("graph", {}).get("edges"), analysis.get("graph", {}).get("density"), analysis.get("graph", {}).get("components")]])}
  <h3>Top influencers (PageRank)</h3>
  {_table(["author", "platform", "posts", "pagerank"], influencer_rows)}
  <h3>Post sample</h3>
  <p class="muted">Showing {len(post_rows)} of {analysis.get("post_count", 0)} posts. The JSON payload contains the same bounded preview; full rows remain in SQLite.</p>
  {_table(["post id", "platform", "author", "sentiment", "topic", "content"], post_rows)}
</section>
"""

        if simulation and not simulation.empty:
            summary = simulation.summary or {}
            final = summary.get("final", {})
            simulation_html = f"""
<section>
  <h2>Simulation</h2>
  <p class="muted">Existing cognitive Sentifox engine (BDI, emotion, working/episodic/semantic memory, discussions, echo chambers, interventions). It is not a toy SIR replacement.</p>
  {_table(["steps executed", "agents", "final infected", "final recovered", "peak infected", "discussions", "echo chambers"], [[summary.get("steps_executed", 0), summary.get("agent_count", 0), final.get("infected", "n/a"), final.get("recovered", "n/a"), summary.get("peak_infected", "n/a"), summary.get("total_discussions", "n/a"), summary.get("peak_echo_chambers", "n/a")]])}
  <p><strong>Seed nodes:</strong> {_esc(", ".join(summary.get("seed_nodes", [])) or "none")}</p>
  <h3>Emotion samples ({len(simulation.emotion_samples)})</h3>
  {_table(["agent", "dominant", "intensity", "arousal", "valence"], [[item.get("agent_name"), item.get("dominant"), item.get("intensity"), item.get("arousal"), item.get("valence")] for item in simulation.emotion_samples[:15]])}
  <h3>BDI reasoning samples ({len(simulation.bdi_samples)})</h3>
  {_table(["agent", "step", "desire", "intention", "emotion"], [[item.get("agent_name"), item.get("step"), item.get("desire"), item.get("intention"), item.get("emotion")] for item in simulation.bdi_samples[:15]])}
  <h3>Graph</h3>
  {_table(["entities", "relations", "truncated"], [[simulation.graph.get("stats", {}).get("entity_count", 0), simulation.graph.get("stats", {}).get("relation_count", 0), "yes" if simulation.graph.get("truncated") else "no"]])}
</section>
"""
        elif simulation is not None:
            simulation_html = f"""
<section>
  <h2>Simulation</h2>
  <div class="empty">Simulation was skipped or produced no snapshots. {_esc(" ".join(simulation.warnings))}</div>
</section>
"""
        else:
            simulation_html = '<section><h2>Simulation</h2><p class="muted">Not run for this report.</p></section>'

        warnings_html = _list(result.warnings)
        errors_html = _list(result.errors)
        script_json = safe_script_json(payload)

        return f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; img-src data:; base-uri 'none'; form-action 'none'">
<title>Sentifox run { _esc(result.run_id) }</title>
<style>
:root {{ --bg:#121417; --panel:#1b1f24; --text:#e7edf3; --muted:#9aa7b4; --accent:#ff8a3d; --cyan:#4dd7e8; --bad:#ff5d5d; --ok:#61d095; }}
* {{ box-sizing: border-box; }}
body {{ margin:0; background:var(--bg); color:var(--text); font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", "Microsoft YaHei", sans-serif; line-height:1.55; }}
main {{ max-width:1180px; margin:0 auto; padding:32px 20px 60px; }}
h1 {{ font-size:30px; margin:0 0 8px; }}
h2 {{ color:var(--accent); margin-top:34px; border-bottom:1px solid #2b333c; padding-bottom:6px; }}
h3 {{ color:var(--cyan); margin-top:24px; }}
section {{ background:var(--panel); border:1px solid #2b333c; border-radius:10px; padding:18px 20px; margin-top:20px; }}
.badge {{ display:inline-block; padding:3px 10px; border-radius:999px; font-weight:600; }}
.badge.ok {{ background:rgba(97,208,149,.15); color:var(--ok); border:1px solid var(--ok); }}
.badge.bad {{ background:rgba(255,93,93,.15); color:var(--bad); border:1px solid var(--bad); }}
.muted {{ color:var(--muted); }}
table {{ width:100%; border-collapse:collapse; margin:10px 0; font-size:14px; }}
th, td {{ border:1px solid #2b333c; padding:7px 9px; text-align:left; vertical-align:top; }}
th {{ background:#222a32; color:var(--cyan); }}
.metric-grid {{ display:flex; flex-wrap:wrap; gap:12px; margin:14px 0; }}
.metric {{ min-width:140px; background:#151a1f; border:1px solid #2b333c; border-radius:8px; padding:12px; }}
.metric-label {{ color:var(--muted); font-size:12px; }}
.metric-value {{ font-size:24px; font-weight:700; color:var(--accent); }}
.empty {{ border-left:4px solid var(--bad); padding:10px 12px; background:rgba(255,93,93,.08); }}
ul {{ margin:6px 0 6px 20px; }}
</style>
</head>
<body>
<main>
<h1>Sentifox unified run report</h1>
<p><span class="badge {status_class}">{_esc(result.status)}</span> <span class="muted">run { _esc(result.run_id) } · generated { _esc(result.finished_at) }</span></p>
{('<div class="empty"><strong>No data.</strong> This report contains no conclusions.</div>' if empty else '')}
<section>
  <h2>Scope and provenance</h2>
  <h3>Scope</h3>
  {_table(["field", "value"], scope_rows)}
  <h3>Provenance</h3>
  {_table(["field", "value"], provenance_rows)}
  <p class="muted">Source kind is recorded honestly as mock, live or unknown. Legacy rows without provenance remain unknown rather than being relabelled.</p>
</section>
{analysis_html}
{simulation_html}
<section>
  <h2>Warnings and errors</h2>
  <h3>Warnings</h3>
  {warnings_html}
  <h3>Errors</h3>
  {errors_html}
</section>
<section>
  <h2>Machine-readable payload</h2>
  <p class="muted">The JSON below is escaped for a script context and is also written to run.json.</p>
  <script type="application/json" id="sentifox-run-data">{script_json}</script>
  <p class="muted">Payload length: {len(script_json)} characters.</p>
</section>
</main>
</body>
</html>
"""


__all__ = ["ReportService"]
