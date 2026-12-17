# CLI shared-service console

All fifteen legacy commands and their existing option names, defaults and choices
remain available. The console also provides `doctor`, `demo` and `migrate-data`.
Use `python -m sentifox`, the installed `sentifox` entry point, or `python cli.py`
from a checkout. Calling the Python `main(argv)` function returns an exit code;
module and root launchers pass the same status to the shell.

Global `--mode offline|online`, `--data-dir PATH` and `--json` options work both
before and after a subcommand. Offline is the default. Storage defaults to
`~/.sentifox`, with `SENTIFOX_DATA_DIR` as an environment override. Imports and
help do not create storage directories or load optional ML/online/UI packages.

```text
python -m sentifox init --data-dir ./workspace
python -m sentifox demo --seed 42 --count 50 --steps 12 --json
python -m sentifox mock --count 200 --clusters 5 --no-vectors
python -m sentifox overview --time-range all --platforms 微博
python -m sentifox topics --time-range 7d --clusters 3
python -m sentifox graph --simulate --model sir --beta 0.3 --gamma 0.1 --steps 50 --output graph.html
python -m sentifox graph --simulate --model agent --layout barnes_hut --output agents.html
python -m sentifox simulate --from-data --steps 48 --random-seed 42 --seed alice bob --realtime --report
python -m sentifox simulate --from-data --steps 12 --intervention delete:alice@step5 --compare-baseline --interview bob --query "为什么持有这个立场？"
python -m sentifox report --title "周报" --time-range 7d --platforms 微博
python -m sentifox doctor --json
python -m sentifox migrate-data --source ./data/sentiment.db --dry-run --json
```

`init` creates the SQLite schema. `status` reports local adapter/credential
availability without contacting platforms. `overview`, `topics`, `graph`,
`alert` and `report` read the selected workspace. Time/platform filters apply
before selecting posts; graph edges must have endpoints inside the selected
scope and satisfy their own time/source/run filters. Missing provenance remains
`unknown`. `report` creates the existing Word report under the workspace report
directory, honoring its title, platform and time options.

`mock` acquires, analyzes and persists deterministic mock data through the shared
pipeline. `--clusters` controls clustering. `--no-vectors` explicitly skips vector
synchronization; otherwise offline output records why vectors were skipped and
instructs the user to invoke `sync-vectors --mode online`. No mock operation
contacts a model provider. `crawl --mode online` runs live acquisition with its
legacy per-platform `--count`; missing credentials, unavailable adapters and
empty live collection fail without substituting mock data.

`rag`, `insight`, `overview --insight` and `sync-vectors` require explicit online
mode and configured optional dependencies/credentials. They use the selected
stored data; enabling online mode does not fetch new posts or relabel existing
mock/unknown records as live. RAG passes scoped document content and metadata to
the answer generator. `rag` without `--query` opens its interactive question loop
in online mode; JSON mode requires an explicit query. Provider failures propagate
to a failed result and nonzero process exit.

`graph --simulate` executes the existing SIR or agent propagation algorithm with
its requested beta, gamma and step limit. `--output` writes an HTML network;
`--open` opens the generated file. Layouts are `force_atlas2`, `barnes_hut`,
`repulsion` and `hierarchical`; unknown layout names fail explicitly. The returned
JSON also includes the actual propagation timeline.

`simulate --from-data` runs the complete temporal multi-agent engine, including
cognition, communication, interventions, scenario comparison and rule/BDI Agent
interviews. `--seed` retains its legacy meaning: initial Agent node IDs.
`--random-seed` sets the RNG seed. `--no-cognitive` and `--no-communication`
control those engine layers. `--realtime` emits actual step events, and `--report`
writes the simulation report with cognitive data; `--open` also requests a report.
Unknown seeds/interview Agents, invalid intervention targets, intervention steps
outside the run and nonpositive simulation steps fail explicitly. `--max-posts`
bounds the stored input load. The shared engine owns simulation mathematics.

`pipeline` and `demo` use `PipelineService` and return its run manifest, actual
stage statuses, provenance, reports and warnings. `--no-simulate` or zero
`--simulate-steps` skips simulation. `--output-dir`, `--verbose`, `--max-posts`,
`--simulate-report` and `--open` retain their parser contracts. The pipeline's
unified HTML report includes the available simulation results. `demo --seed`
is an integer RNG seed. `test` runs real local storage diagnostics, mock
acquisition, rule sentiment/topic analysis and a full engine smoke run; it does
not call remote models. Offline sentiment is explicitly `keyword-rule-v1`.

Without arguments the command REPL supports quoted titles/queries, `help`/`?`/`h`,
`history`, `clear` and `exit`/`quit`/`q`; argument errors keep the REPL running.
Batch success exits 0, command/service failure exits 1, invalid arguments exit 2,
and cancellation exits 130. Failed or cancelled pipeline results never become
success merely because a handler returned normally. JSON results remain on stdout;
diagnostics are redirected to stderr.

Tests run without network access, credentials or model downloads. The bounded
CLI gate is:

```text
python -m pytest -q tests/test_cli_contract.py tests/test_cli_services.py tests/test_workspace_service.py
```
