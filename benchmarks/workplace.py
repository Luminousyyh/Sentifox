"""Time-split contact retrieval and constrained task replay on SocioPatterns InVS.

Usage from the repository after installation:
    python benchmarks/workplace.py workplace.zip
The input is read locally. No identifiers or per-person predictions are exported.
"""

from __future__ import annotations

import argparse
import hashlib
import json
from collections import Counter, defaultdict
from pathlib import Path
from zipfile import ZipFile

import numpy as np

from sentifox.simulation.swarm import Config, Society

URL = "https://sociopatterns.org/assets/data/workplace_InVS_tij.dat.zip"
SHA256 = "bf818f7e819864e134c90ed82f2cda6ca9d9548d43fe4d05002ac068c91258c0"
DAY = 86400
START = 8 * 3600
BIN = 66 * 60  # Ten equal rounds, from 08:00 to 19:00.
ROOT = Path(__file__).resolve().parents[1]
DOCS = ROOT / "docs/benchmarks/swarm-3"


def read_contacts(path):
    if hashlib.sha256(path.read_bytes()).hexdigest() != SHA256:
        raise ValueError("Unexpected archive. See the pinned SocioPatterns source and SHA-256.")
    with ZipFile(path) as archive:
        events = [tuple(map(int, line.split())) for line in archive.read("tij_InVS.dat").splitlines()]
    if len(events) != 9827 or any(t % 20 or t <= 0 or a >= b for t, a, b in events):
        raise ValueError("Unexpected contact record")
    return sorted(events)


def day(t):
    # t is the end of the 20-second observation interval.
    return (t - 1) // DAY


def shortlist(train):
    """Rank by observed duration, last encounter or overall popularity. Never read test rows."""
    weights, recent, global_counts = defaultdict(Counter), defaultdict(dict), Counter()
    for t, a, b in train:
        for src, dst in ((a, b), (b, a)):
            weights[src][dst] += 1
            recent[src][dst] = max(recent[src].get(dst, 0), t)
            global_counts[src] += 1

    def top(scores):
        return sorted(scores, key=lambda x: (-scores[x], x))[:8]

    return {
        "frequency": {a: top(weights[a]) for a in global_counts},
        "recency": {a: top(recent[a]) for a in global_counts},
        "popularity": {a: top({b: c for b, c in global_counts.items() if b != a}) for a in global_counts},
    }


def evaluate(events, lists):
    """Micro recall for directed contact intervals and distinct directed pairs."""
    intervals = [(x, y) for _, a, b in events for x, y in ((a, b), (b, a))]
    unique = set(intervals)

    def hits(pairs, ranking):
        return sum(b in ranking.get(a, ()) for a, b in pairs)

    return {
        "intervals": len(intervals),
        "pairs": len(unique),
        "unseen_source_intervals": sum(a not in lists["frequency"] for a, _ in intervals),
        "hits": {k: [hits(intervals, v), hits(unique, v)] for k, v in lists.items()},
    }


def snapshots(test, roster, days, allowed=None):
    """Aggregate ex post contacts. There is only one auction at the end of each window."""
    bins = [defaultdict(Counter) for _ in range(10 * len(days))]
    index = {a: i for i, a in enumerate(roster)}
    for t, a, b in test:
        slot = ((t - 1) % DAY - START) // BIN
        if not 0 <= slot < 10:
            raise ValueError("Encounter outside the specified replay window")
        for x, y in ((a, b), (b, a)):
            if allowed is None or y in allowed.get(x, ()):
                bins[10 * days.index(day(t)) + slot][index[x]][index[y]] += 1
    matrix = np.repeat(np.arange(len(roster), dtype=np.int32)[:, None], 8, axis=1)
    stack = np.tile(matrix, (len(bins), 1, 1))
    for i, window in enumerate(bins):
        for src, counts in window.items():
            neighbors = sorted(counts, key=lambda dst: (-counts[dst], dst))[:8]
            stack[i, src, : len(neighbors)] = neighbors
    return stack


def replay(windows, seed):
    sim = Society(Config(windows.shape[1], len(windows), seed, "local", "skills"))
    by_day = []
    for i, snapshot in enumerate(windows):
        _, records = sim.step_on_contacts(snapshot)
        for _, old, worker, *_ in records:
            if old != worker and worker not in snapshot[old]:
                raise RuntimeError("unobserved handoff")
        if i % 10 == 9:
            by_day.append(sim.completed - sum(by_day))
    return dict(seed=seed, created=sim.created, completed=sim.completed, handoffs=sim.handoffs, daily=by_day)


def run(events, seeds=range(100)):
    days = sorted({day(t) for t, _, _ in events})
    if len(days) != 10:
        raise ValueError("Expected ten observed days")
    train = [e for e in events if day(e[0]) in days[:5]]
    test = [e for e in events if day(e[0]) in days[5:]]
    lists = shortlist(train)
    roster = sorted({v for _, a, b in events for v in (a, b)})
    # The known full roster belongs only to the retrospective simulation.
    arms = {"solo": {}, "frequency": lists["frequency"], "observed": None}
    runs = {}
    for arm, allowed in arms.items():
        windows = snapshots(test, roster, days[5:], allowed)
        runs[arm] = [replay(windows, seed) for seed in seeds]
    return {
        "source": URL,
        "sha256": SHA256,
        "roster": len(roster),
        "train_roster": len(lists["frequency"]),
        "train_days": days[:5],
        "test_days": days[5:],
        "train_rows": len(train),
        "test_rows": len(test),
        "retrieval": evaluate(test, lists),
        "by_day": [evaluate([e for e in test if day(e[0]) == d], lists) for d in days[5:]],
        "synthetic_tasks": runs,
    }


def site_data(result, benchmark):
    if benchmark.get("status") != "completed" or len(benchmark["rows"]) != 60:
        raise ValueError("Expected a completed 60-run comparison")
    expected = {
        (s, m, i)
        for s in ("allocation", "information", "outage", "skills")
        for m in ("fixed", "local", "independent")
        for i in (7, 19, 31, 42, 97)
    }
    rows = benchmark["rows"]
    if {(r["scenario"], r["strategy"], r["seed"]) for r in rows} != expected or any(
        r["agents"] != 100000
        or r["steps"] != 100
        or r["created"] != 62500
        or r["success"] != r["completed"] / r["created"]
        for r in rows
    ):
        raise ValueError("Inconsistent benchmark rows")
    totals = {}
    for r in rows:
        group = totals.setdefault(r["scenario"], {})
        group[r["strategy"]] = group.get(r["strategy"], 0) + r["completed"]
    tasks = {
        name: [sum(r["completed"] for r in runs), sum(r["created"] for r in runs)]
        for name, runs in result["synthetic_tasks"].items()
    }
    return dict(benchmark=totals, retrieval=result["retrieval"], daily=result["by_day"], tasks=tasks)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("--site", action="store_true", help="also rebuild the public aggregate chart")
    parser.add_argument("--output", type=Path, default=DOCS / "workplace.json")
    args = parser.parse_args()
    result = run(read_contacts(args.archive))
    args.output.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    if args.site:
        benchmark = json.loads((DOCS / "coordination-100k.json").read_text(encoding="utf-8"))
        view = site_data(result, benchmark)
        (ROOT / "site/results.js").write_text(
            "// Generated by benchmarks/workplace.py --site\nconst fieldResults = "
            + json.dumps(view, separators=(",", ":"))
            + ";\n",
            encoding="utf-8",
        )
    print(result["retrieval"])
    for name, runs in result["synthetic_tasks"].items():
        print(name, sum(r["completed"] for r in runs), "/", sum(r["created"] for r in runs))


if __name__ == "__main__":
    main()
