"""Offline paired benchmark; counters and equality, never a wall-clock CI gate.

Run with PYTHONPATH=src: python benchmarks/simulation_benchmark.py
"""
from __future__ import annotations

import argparse
from dataclasses import asdict
import gc
import hashlib
import json
import platform
from statistics import median
import time
import tracemalloc

from sentifox.simulation.sentifox_simulator import ALGORITHM_VERSION, SentifoxSimulator
from sentifox.simulation.temporal_graph import TemporalEntity


def build_case(count, seed, cached):
    posts = [dict(post_id=f"post_{i:04}", author_id=f"agent_{i:04}", author=f"User {i}",
                  content="benchmark", platform="weibo", likes=i % 100) for i in range(count)]
    edges = [dict(source_id=f"agent_{i:04}", target_id=f"agent_{(i + offset) % count:04}",
                  relation_type="trust", weight=3.0)
             for i in range(count) for offset in (1, 2, 3)]
    engine = SentifoxSimulator.from_data(posts, edges, {"seed": seed, "perception_cache": cached,
                                                       "gamma": 0.01})
    engine.cognitive_agents["agent_0000"].record_infection(0, "seed")
    for i in range(count):
        event_id = f"initial_event_{i:04}"
        engine.temporal_graph.add_entity(TemporalEntity(event_id, "event", event_id))
        engine.temporal_graph.record_event_activity(event_id, 0)
    return engine


def fingerprint(engine, result):
    state = {"result": asdict(result), "graph": engine.temporal_graph.to_dict(),
             "cognitive": {aid: {"logs": cog.reasoning_log, "emotion": cog.emotion.to_dict(),
                                  "belief": asdict(cog.belief),
                                  "desire": asdict(cog.desire) if cog.desire else None,
                                  "intention": asdict(cog.intention),
                                  "working": [asdict(item) for item in cog.memory.working.items],
                                  "episodic": [asdict(item) for item in cog.memory.episodic.episodes],
                                  "semantic": vars(cog.memory.semantic)}
                           for aid, cog in engine.cognitive_agents.items()},
             "messages": [asdict(item) for item in engine.communication.message_log],
             "threads": {key: asdict(value) for key, value in engine.communication.threads.items()},
             "embedding": engine.temporal_graph.embedding.to_dict()}
    return hashlib.sha256(json.dumps(state, sort_keys=True).encode("utf-8")).hexdigest()


def measure(count, seed, steps, cached):
    gc.collect()
    tracemalloc.start()
    start = time.perf_counter()
    engine = build_case(count, seed, cached)
    result = engine.run(steps=steps)
    elapsed = time.perf_counter() - start
    _, peak = tracemalloc.get_traced_memory()
    tracemalloc.stop()
    return {"agents": len(engine.agents), "seed": seed, "steps": steps, "cached": cached,
            "wall_seconds": round(elapsed, 6), "peak_python_bytes": peak,
            **engine.temporal_graph.hot_event_counters, "fingerprint": fingerprint(engine, result)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--counts", type=int, nargs="+", default=[24, 72])
    parser.add_argument("--seeds", type=int, nargs="+", default=[7, 19, 31])
    parser.add_argument("--steps", type=int, default=24)
    args = parser.parse_args()
    if min(args.counts) < 4 or args.steps < 1 or len(set(args.seeds)) < 3:
        parser.error("use counts >= 4, steps >= 1 and at least three distinct seeds")
    # Load the local dictionary before paired measurements; no model download.
    warmup = build_case(4, args.seeds[0], False)
    del warmup
    rows = []
    for count in args.counts:
        for seed in args.seeds:
            pair = [measure(count, seed, args.steps, cached) for cached in (False, True)]
            if pair[0]["fingerprint"] != pair[1]["fingerprint"]:
                raise RuntimeError(f"cache changed trajectory: agents={count}, seed={seed}")
            rows.extend(pair)
    summary = []
    for count in args.counts:
        for cached in (False, True):
            group = [row for row in rows if row["agents"] == count and row["cached"] == cached]
            summary.append({"agents": count, "cached": cached,
                            "median_wall_seconds": round(median(r["wall_seconds"] for r in group), 6),
                            "median_peak_python_bytes": median(r["peak_python_bytes"] for r in group),
                            "calls": sum(r["calls"] for r in group),
                            "scans": sum(r["scans"] for r in group),
                            "cache_hits": sum(r["cache_hits"] for r in group)})
    print(json.dumps({"algorithm_version": ALGORITHM_VERSION, "python": platform.python_version(),
                      "platform": platform.platform(), "workload": "full cognitive engine: build + run",
                      "memory_scope": "tracemalloc Python allocations; excludes native NumPy/BLAS allocations",
                      "paired_trajectories_equal": True, "rows": rows, "summary": summary}, indent=2))


if __name__ == "__main__":
    main()
