"""Artifact lifecycle, replay and comparative measurements for the task market."""

from __future__ import annotations

from dataclasses import asdict
from pathlib import Path
import json
import math
import os
import re
import statistics
import time
import uuid

import numpy as np
from sentifox.core.config import get_data_dir
from sentifox.simulation.swarm import Config, Society, SCENARIOS, STRATEGIES, RULES

SEEDS = (7, 19, 31, 42, 97)


def directory(data=None):
    return Path(data or get_data_dir()) / "swarm"


def location(data, name):
    if not re.fullmatch(r"sw-[0-9a-f]{16}", name or ""):
        raise ValueError("Invalid swarm ID")
    return directory(data) / name


def dump(path, data):
    tmp = path.with_suffix(".partial")
    tmp.write_text(json.dumps(data, ensure_ascii=False, allow_nan=False), encoding="utf-8")
    os.replace(tmp, path)


def rss():
    if os.name == "nt":
        import ctypes

        counters = (ctypes.c_size_t * 12)()
        counters[0] = ctypes.sizeof(counters)
        handle = ctypes.c_void_p(-1)
        if ctypes.windll.psapi.GetProcessMemoryInfo(handle, ctypes.byref(counters), ctypes.sizeof(counters)):
            return int(counters[1]) if ctypes.sizeof(ctypes.c_size_t) == 8 else int(counters[2])
        return None
    import resource
    import sys

    return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss * (1 if sys.platform == "darwin" else 1024)


def checkpoint(folder, state, frames):
    arrays = {k: v for k, v in vars(state).items() if isinstance(v, np.ndarray)}
    scalars = {k: v for k, v in vars(state).items() if isinstance(v, (int, float, str))}
    with (folder / "tmp.npz").open("wb") as file:
        np.savez(file, **arrays, info=json.dumps([scalars, frames]))
    os.replace(folder / "tmp.npz", folder / "checkpoint.npz")


def restore(folder, cfg):
    state = Society(cfg)
    state._new_tasks(np.random.default_rng(cfg.seed))
    with np.load(folder / "checkpoint.npz", allow_pickle=False) as data:
        scalars, frames = json.loads(str(data["info"]))
        for k in data.files:
            if k != "info" and isinstance(getattr(state, k, None), np.ndarray):
                setattr(state, k, data[k])
        for k, v in scalars.items():
            if type(getattr(state, k, None)) is type(v):
                setattr(state, k, v)
    state._graph()
    return state, frames


def experiment(cfg, data=None, *, delegate=None, resume=None, cancel=None, progress=None, archive=True):
    if (cfg.strategy == "hybrid") != (delegate is not None):
        raise ValueError("Hybrid requires an explicit delegate and no other strategy uses one")
    run_id = resume or ("sw-" + uuid.uuid4().hex[:16])
    folder = location(data, run_id)
    started = time.perf_counter()
    manifest = dict(id=run_id, config=asdict(cfg), status="running", version="swarm-3.0")
    if resume:
        previous = read(data, resume)
        if previous["config"] != asdict(cfg) or previous["status"] not in ("failed", "cancelled", "running"):
            raise ValueError("Only an unfinished matching run may resume")
        state, frames = restore(folder, cfg)
    else:
        state, frames = Society(cfg), []
        if archive:
            folder.mkdir(parents=True, exist_ok=False)
    if archive:
        dump(folder / "run.json", manifest)
    try:
        while state.tick < cfg.steps:
            if cancel and cancel():
                manifest["status"] = "cancelled"
                break
            if delegate and state.tick % max(1, math.ceil(cfg.steps / 3)) == 0:
                choice = delegate(state.context())
                if choice not in RULES:
                    raise ValueError("Invalid policy")
                state.policy = choice
            frame, record = state.step()
            frames.append(frame)
            if archive:
                np.save(folder / f"events-{state.tick:05d}.npy", record, allow_pickle=False)
                if state.tick % 20 == 0:
                    checkpoint(folder, state, frames)
            if progress:
                progress(frame)
        else:
            manifest["status"] = "completed"
    except BaseException:
        manifest["status"] = "failed"
        raise
    finally:
        if archive:
            checkpoint(folder, state, frames)
            dump(folder / "run.json", {**manifest, "frames": frames})
    if manifest["status"] != "completed":
        return manifest
    elapsed = time.perf_counter() - started
    metrics = dict(
        seconds=round(elapsed, 4),
        agent_steps_per_s=round(cfg.agents * cfg.steps / elapsed) if not resume else None,
        peak_process_rss=rss(),
        success=state.completed / state.created,
        completed=state.completed,
        created=state.created,
        attempts=state.work,
        spent=state.spent,
        handoffs=state.handoffs,
        joins=state.joins,
        splits=state.splits,
        stability=frames[-1]["stability"],
        active_teams=frames[-1]["teams"],
        fingerprint=state.fingerprint(),
    )
    result = dict(**manifest, metrics=metrics, frames=frames)
    if archive:
        dump(folder / "run.json", result)
    return result


def read(data, run_id):
    return json.loads((location(data, run_id) / "run.json").read_text(encoding="utf-8"))


def replay(data, run_id, step=None):
    run = read(data, run_id)
    if run["status"] != "completed":
        raise ValueError("Run incomplete")
    if step is None:
        return run
    if not 1 <= step <= len(run["frames"]):
        raise ValueError("Step outside run")
    records = np.load(location(data, run_id) / f"events-{step:05d}.npy", allow_pickle=False)
    return dict(id=run_id, frame=run["frames"][step - 1], events=records.tolist())


def inspect_person(data, run_id, person):
    run = read(data, run_id)
    if run["status"] != "completed" or not 0 <= person < run["config"]["agents"]:
        raise ValueError("Unavailable agent")
    with np.load(location(data, run_id) / "checkpoint.npz", allow_pickle=False) as f:
        return {
            k: f[k][person].tolist()
            for k in (
                "goal",
                "ability",
                "belief",
                "mood",
                "trust",
                "energy",
                "memory",
                "team",
                "contacts",
                "contribution",
                "active",
            )
        }


def summary(rows):
    from scipy.stats import t

    result = []
    groups = sorted({(r["scenario"], r["strategy"], r["agents"]) for r in rows})
    for scenario, strategy, agents in groups:
        sample = [r for r in rows if (r["scenario"], r["strategy"], r["agents"]) == (scenario, strategy, agents)]
        values = [r["success"] for r in sample]
        n = len(values)
        margin = float(t.ppf(0.975, n - 1)) * statistics.stdev(values) / math.sqrt(n) if n > 1 else None
        result.append(
            dict(
                scenario=scenario,
                strategy=strategy,
                agents=agents,
                n=n,
                success=statistics.mean(values),
                ci95_half_width=margin,
                median_seconds=statistics.median(r["seconds"] for r in sample),
                max_process_rss=max((r["peak_process_rss"] or 0) for r in sample),
            )
        )
    return result


def suite(name, data=None, delegate=None, *, agents=1000, steps=30, output=None):
    if name == "scale":
        grid = (Config(n, 100, s) for n in (100, 1000, 10000, 100000) for s in SEEDS)
    elif name == "coordination":
        grid = (
            Config(agents, steps, s, m, k)
            for k in SCENARIOS
            for s in SEEDS
            for m in STRATEGIES
            if delegate or m != "hybrid"
        )
    else:
        raise ValueError("Unknown suite")
    rows = []
    path = Path(output) if output else directory(data) / (name + ".json")
    path.parent.mkdir(parents=True, exist_ok=True)
    for cfg in grid:
        result = experiment(cfg, data, delegate=delegate if cfg.strategy == "hybrid" else None, archive=False)
        rows.append(
            {
                **asdict(cfg),
                **result["metrics"],
                "decisions": [
                    r["policy"] for r in result["frames"] if (r["step"] - 1) % max(1, math.ceil(steps / 3)) == 0
                ]
                if cfg.strategy == "hybrid"
                else [],
            }
        )
        dump(path, dict(status="running", rows=rows))
    out = dict(status="completed", rows=rows, summary=summary(rows))
    dump(path, out)
    return out


def command(args):
    data = args.data_dir
    if args.action == "replay":
        return replay(data, args.run_id, args.step)
    delegate = None
    if args.provider == "deepseek":
        from sentifox.adapters.delegate import Delegate, Ledger

        delegate = Delegate(Ledger(Path.home() / ".sentifox" / "deepseek-budget.sqlite3"))
    if args.action in ("benchmark", "compare"):
        return suite(args.suite, data, delegate, agents=args.agents, steps=args.steps)
    if args.resume:
        cfg = Config(**read(data, args.resume)["config"])
    else:
        cfg = Config(args.agents, args.steps, args.seed, "hybrid" if delegate else args.strategy, args.scenario)
    result = experiment(cfg, data, delegate=delegate, resume=args.resume)
    return {k: v for k, v in result.items() if k != "frames"}
