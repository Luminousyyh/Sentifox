# Shared services and runtime boundaries

`RunConfig` describes the requested mode, source, seed, data path, filters and simulation options. `RunManifest` records the actual configuration/provenance, algorithm version, stages, terminal status and artifact names. `RunResult` is consumed unchanged by Web, CLI and exports; `SimulationResult` consistently exposes snapshots, graph, emotion samples and BDI samples.

## Offline use

```text
python -m sentifox doctor --data-dir ./workspace --json
python -m sentifox demo --seed 42 --count 50 --steps 12 --data-dir ./workspace --json
```

Offline synthetic inputs have deterministic IDs and a fixed input clock. Sentiment is explicitly `keyword-rule-v1`, not model inference. No API, model download or vector-store model is invoked. The full cognitive simulator remains active. Optional RAG/LLM/vector actions report unavailable. CLI pipe output is UTF-8, including Windows legacy code pages.

Data paths default to `~/.sentifox`, with environment/CLI overrides. `data_dir_scope()` is context-local, so a background task cannot redirect another thread's database access. DataService persists posts, edges and provenance in one transaction. Duplicate ignored IDs do not overwrite their stored source identity.

The shared PipelineService performs acquisition, analysis, persistence, optional vectors, simulation and report generation. It checks cooperative cancellation at boundaries. Full simulation additionally checks each step. Completion, cancellation and failure have separate manifests; failed/cancelled artifacts are not offered as successful downloads. A committed prior stage remains recorded after cancellation.

## Optional online functions

Install `sentifox[online]` deliberately. `VOLCES_API_KEY` is read at client construction; endpoint/chat/embedding settings live in `sentifox.core.config.LLM_CONFIG` and are also constructor parameters on the LLM adapter. Optional local-model inference needs `sentifox[ml]` and user-prepared local weights; no implicit download is performed by the default pipeline.

`crawl --mode online` requires configured live adapters and their credentials (`WEIBO_COOKIE`, `ZHIHU_COOKIE`, `XIAOHONGSHU_COOKIE` as applicable). Unsupported/empty sources fail rather than claim mock data is live. Stored-data RAG/insight/vector commands use the selected data scope rather than triggering collection. Timeout/provider/JSON failures raise typed exceptions. Embeddings validate count/order, finite nonzero values and per-provider/model dimension before insertion; vector collections isolate provider/model/dimension identity. Tests use injected clients and do not establish real service connectivity.

## Legacy migration

```text
python -m sentifox migrate-data --source ./data/sentiment.db --data-dir ./workspace --dry-run --json
python -m sentifox migrate-data --source ./data/sentiment.db --data-dir ./workspace --json
```

Migration refuses identical files and aliases, backs up the committed SQLite snapshot (including WAL state), validates logical source/target contents and counts, preserves repeated alerts, and is idempotent. The source is retained. Source rows lacking provenance remain `unknown`; a later skipped duplicate cannot relabel them as live data.

## Reports and access

Each run receives a unique directory under its data workspace (or explicit output root). JSON and HTML use the same result contract and include actual scope, truncation/missing data and source labels. Empty sets produce no reassuring conclusions. HTML uses script-safe JSON and text nodes; local exports need no remote resources. WorkspaceService confines known artifacts to completed runs and their validated run directory.

See `docs/cli.md`, `docs/console.md`, `docs/simulation.md` and `docs/benchmarks/swarm-3/README.md` for behavior and measured verification.
