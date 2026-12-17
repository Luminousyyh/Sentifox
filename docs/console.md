# Sentifox Web Console

The console is a local Streamlit presentation layer over the shared service
contracts. It does not access SQLite, crawlers, model clients, or simulation
algorithms directly.

## Run locally

From the repository root, with the web environment installed:

```powershell
$env:PYTHONPATH = "$PWD/src"
.venv312/Scripts/python.exe -m streamlit run src/sentifox/interfaces/web/app.py
```

The default mode is **离线演示**. It uses the deterministic mock source and
keyword-rule sentiment analysis; it does not claim to be a live model or live
social-media measurement. The default storage directory is `~/.sentifox` and
can be overridden with `SENTIFOX_DATA_DIR`.

## Workspaces

- **数据工作台**: run ingestion/analysis and inspect persisted post counts,
  sentiment, platform, provenance, alerts, and post records.
- **分析洞察**: inspect trend, topics, KOL/network results, alerts, and the
  honest offline-unavailable state of online Q&A/vector actions.
- **仿真实验室**: configure integer RNG seed, distinct initial seed-node IDs,
  steps, cognitive/communication toggles, `β`/`γ`, and a recorded intervention.
  The graph and timeline are projections of the completed service result.
  Agent emotion/BDI panels show recorded samples only; they do not interpolate
  missing states.
- **报告中心**: select a completed run and download its `run.json` and
  `report.html`. Failed or cancelled runs never expose artifact downloads.

Each background run has a single process-wide active-task guard. The submitted
`RunConfig` is frozen, duplicate starts are rejected, cancellation is
cooperative, and the worker never calls Streamlit. A terminal error is shown as
an error with its original message rather than being presented as successful
output.

## Browser verification

The local browser acceptance suite uses the installed Chromium executable and
never downloads a browser. It checks desktop and narrow/mobile layouts, local
network graph mounting, real completed-run downloads, and a malicious legacy
simulation export. The screenshot evidence is written to
`.test-artifacts/screenshots/` and is intentionally ignored by Git.
