# Sentifox synchronous simulation (v2)

The Stage 1 simulation keeps the existing cognitive, emotional, memory,
communication, intervention, interview, temporal-graph, and report-facing
APIs while making the trajectory instance-local and synchronous.

## Determinism and random state

`SentifoxSimulator.from_data(..., config={"seed": n})` creates one local
`random.Random` and one NumPy `Generator`. They are passed through graph
construction, persona inference, temporal scheduling, cognition, memory,
communication, propagation, and embeddings. Callers may supply `rng=` and
`np_rng=` directly; supplied generators are used as-is. The service never
calls `random.seed`, `numpy.random.seed`, or saves/restores process-global RNG
state. Inputs and node/edge traversals are canonicalized before random draws,
so equal-version runs remain equal across input order, hash seeds, processes,
and interleaving with unrelated simulations.

## Synchronous step semantics

Each step takes an `S0/I0/R0` state boundary. All `I0` agents evaluate their
outgoing exposures before any new infection is committed; an `I0` agent may
therefore transmit and recover in the same step. New infections are not
sources until the next step. The SIR and agent-based helper functions accept
`seed=`, `rng=`, and `cancel=` and reject missing explicit seed nodes.

Cancellation is checked at the start and end of every full-engine step, after
callbacks, and at every helper-model step. `RunCancelled` is propagated rather
than wrapped as a simulation failure.

## Service result

`SimulationService.run(posts, edges, config, cancel=..., events=...)` forwards
`RunConfig.seed`, `RunConfig.seed_nodes`, and `RunConfig.metadata`. Metadata
supports `beta`, `gamma`, `use_cognitive`, `use_communication`,
`interventions`, and `compare_baseline`. Web dictionaries use `{"type":
"reduce_beta"|"fact_check", "step": int}`. CLI strings such as
`delete:user@step1`, `kol:user@step2:oppose`, `platform:微博@step3`, and
`official@step4` are also accepted.

The unified result contains the canonical full graph, emotion samples, truthful
BDI samples, and `engine` data. `engine["agent_details"]` contains each
surviving agent's persona state plus actual emotion, belief, desire, intention,
reasoning log, and working/episodic/semantic memory. `engine["agent_logs"]`,
`engine["events"]`, communication records, interventions, and optional
interview/baseline comparison are retained. A short run with no decision is
represented as `status: "no_decision"` with empty reasoning, not fabricated
BDI text.

## Perception cache and benchmark

Hot-event caching is scoped to one `perception_snapshot()` context and keyed by
snapshot revision, step, window, and limit. Mutations invalidate the revision;
uncached and cached trajectories are required to be identical. Counters expose
`calls`, `scans`, and `cache_hits` in `engine["perception_counters"]`.

Run the offline paired benchmark with:

```text
PYTHONPATH=src python benchmarks/simulation_benchmark.py
```

It compares at least three seeds and multiple agent counts, reports wall time,
Python allocation peak, query counters, and a trajectory fingerprint. Wall time
is observational only and is not a CI gate; the cache-equivalence assertion is
semantic.

The current simulation module version is `sentifox-synchronous-v2`. The shared
core contract should expose the same value.


## Scenario comparison

`infected_total` uses the engine's recorded unique ever-infected history,
including agents that later recover or are deleted. `final_active_infected`
is a separate current-I metric. Legacy snapshots without history can only
supply the surviving I+R lower bound; comparison marks it inexact and does
not issue a definitive intervention-effectiveness verdict. Final negative
sentiment ratios are computed from the recorded sentiment distribution;
missing/empty distributions remain unknown rather than silently zero.
