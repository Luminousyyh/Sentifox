"""Same-version full cognitive trajectories, including process/hash isolation."""
from dataclasses import asdict
import json
import os
from pathlib import Path
import random
import subprocess
import sys

import numpy as np
import pytest

from sentifox.core.contracts import RunConfig
from sentifox.core.protocols import EventEmitter
from sentifox.services.simulation_service import SimulationService
from sentifox.simulation.sentifox_simulator import SentifoxSimulator


def data(count=12):
    posts = [dict(post_id=f"p{i:02}", author_id=f"u{i:02}", author=f"User {i}",
                  content="\u534e\u4e3a \u82f9\u679c \u5317\u4eac \u4e0a\u6d77 iPhone 16", platform="weibo", likes=i * 5,
                  sentiment_label="negative" if i % 2 else "positive") for i in range(count)]
    edges = [dict(source_id=f"u{i:02}", target_id=f"u{(i + delta) % count:02}",
                  relation_type="trust", weight=3.0) for i in range(count) for delta in (1, 2)]
    return posts, edges


def make_engine(seed=7, cache=True, reverse=False):
    posts, edges = data()
    if reverse:
        posts.reverse()
        edges.reverse()
    engine = SentifoxSimulator.from_data(posts, edges, {"seed": seed, "perception_cache": cache, "gamma": 0.05})
    engine.temporal_engine.is_agent_active = lambda *args: True
    engine.cognitive_agents["u00"].record_infection(0, "seed")
    engine.temporal_graph.record_event_activity("original", 0)
    return engine


def payload(engine, result):
    return {"result": asdict(result), "graph": engine.temporal_graph.to_dict(),
            "cognitive": {aid: {"logs": cog.reasoning_log, "emotion": cog.emotion.to_dict(),
                                "belief": asdict(cog.belief), "desire": asdict(cog.desire) if cog.desire else None,
                                "intention": asdict(cog.intention),
                                "working": [asdict(item) for item in cog.memory.working.items],
                                "episodic": [asdict(item) for item in cog.memory.episodic.episodes],
                                "semantic": vars(cog.memory.semantic)}
                          for aid, cog in engine.cognitive_agents.items()},
            "messages": [asdict(item) for item in engine.communication.message_log],
            "threads": {key: asdict(value) for key, value in engine.communication.threads.items()},
            "embedding": engine.temporal_graph.embedding.to_dict()}


def test_full_engine_input_order_is_irrelevant():
    first, second = make_engine(), make_engine(reverse=True)
    left, right = payload(first, first.run(steps=8)), payload(second, second.run(steps=8))
    assert left == right
    assert all(item["logs"] for item in left["cognitive"].values())
    assert any(item["episodic"] for item in left["cognitive"].values())
    assert first.interview_agent("u00", "why")


def test_full_engine_interleaved_trajectories_include_cognitive_records():
    serial = make_engine()
    expected = payload(serial, serial.run(steps=8))
    outer = make_engine()
    inner = make_engine(seed=19)
    def interleave(step, snapshot, actions):
        random.random()
        np.random.random(7)
        if step == 0:
            inner.run(steps=8)
    actual = payload(outer, outer.run(steps=8, realtime_callback=interleave))
    assert actual == expected


def test_service_interleaves_with_other_service_and_honors_seed():
    posts, edges = data()
    config = RunConfig(seed=31, steps=24)
    service = SimulationService()
    expected = service.run(posts, edges, config).to_dict()
    nested = []
    def interleave(event):
        if not nested:
            nested.append(service.run(posts, edges, RunConfig(seed=19, steps=5)))
    actual = service.run(posts, edges, config, events=EventEmitter(interleave)).to_dict()
    assert actual == expected
    assert actual != service.run(posts, edges, RunConfig(seed=32, steps=24)).to_dict()
    assert any(item["status"] == "decision" for item in actual["bdi_samples"])


def test_full_engine_and_service_cross_process_hash_seed():
    script = """
import json, runpy
scope = runpy.run_path(PATH)
engine = scope['make_engine']()
full = scope['payload'](engine, engine.run(steps=8))
posts, edges = scope['data']()
service = scope['SimulationService']().run(posts, edges, scope['RunConfig'](seed=7, steps=24)).to_dict()
print(json.dumps({'full': full, 'service': service}, sort_keys=True, ensure_ascii=True))
""".replace("PATH", repr(str(Path(__file__).resolve())))
    outputs = []
    for hash_seed in ("1", "222"):
        completed = subprocess.run([sys.executable, "-c", script], env={**os.environ, "PYTHONHASHSEED": hash_seed},
                                   capture_output=True, text=True, check=True, timeout=45)
        outputs.append(json.loads(completed.stdout))
    assert outputs[0] == outputs[1]


@pytest.mark.parametrize("seed", [7, 19, 31])
def test_perception_cache_matches_uncached_full_trajectory(seed):
    cached, uncached = make_engine(seed=seed), make_engine(seed=seed, cache=False)
    assert payload(cached, cached.run(steps=8)) == payload(uncached, uncached.run(steps=8))
    fast, slow = cached.temporal_graph.hot_event_counters, uncached.temporal_graph.hot_event_counters
    assert fast["calls"] == slow["calls"]
    assert fast["cache_hits"] > 0 and slow["cache_hits"] == 0
    assert fast["scans"] < slow["scans"]


def test_from_data_accepts_instance_local_generators_without_reseeding():
    posts, edges = data(8)
    py_rng = random.Random(101)
    np_rng = np.random.default_rng(101)
    before = py_rng.getstate()
    engine = SentifoxSimulator.from_data(posts, edges, {"seed": 999}, rng=py_rng, np_rng=np_rng)
    assert py_rng is engine.rng
    assert np_rng is engine.np_rng
    assert py_rng.getstate() != before
    engine.temporal_engine.is_agent_active = lambda *args: True
    engine.cognitive_agents["u00"].record_infection(0, "seed")
    engine.run(steps=2)
