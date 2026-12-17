"""Build the static site's public data from a local archive and aggregate benchmarks."""
import argparse
import json
from pathlib import Path
from statistics import mean, median

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "docs/benchmarks/swarm-3"


def read(path):
    return json.loads(path.read_text(encoding="utf8"))


def build(archive):
    run = read(archive)
    offline = [x for x in read(DATA / "scale.json")["rows"] if x["agents"] == 100000]
    match, = (x for x in offline if x["seed"] == 42)
    if run["metrics"]["fingerprint"] != match["fingerprint"] or len(run["frames"]) != 100:
        raise ValueError("Expected the complete published local skills run, seed 42")
    frames = []
    for f in run["frames"]:
        event = next((e for e in f["sample"] if e[1] != e[2] and e[5]), None)
        frames.append([f["teams"], f["handoffs"], f["completed"], f["created"], event])
    compare = read(DATA / "live-coordination.json")["rows"]
    results = {}
    for scenario in ("allocation", "skills", "information", "outage"):
        results[scenario] = []
        for strategy in ("independent", "fixed", "local", "hybrid"):
            rows = [r for r in compare if r["scenario"] == scenario and r["strategy"] == strategy]
            if len(rows) != 5 or sorted(r["seed"] for r in rows) != [7, 19, 31, 42, 97]:
                raise ValueError("Expected five paired seeds per strategy")
            results[scenario].append(round(100 * mean(r["success"] for r in rows), 3))
    result = dict(frames=frames, results=results, median=median(r["seconds"] for r in offline),
                  success=round(100 * mean(r["success"] for r in offline), 5),
                  fingerprint=match["fingerprint"])
    (ROOT / "site/data.js").write_text("const experiment=" + json.dumps(result, separators=(",", ":"))
                                       + ";\n", encoding="utf8")
    print(results, result["median"], result["success"])


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("archive", type=Path, help="Path to the offline swarm run.json")
    build(parser.parse_args().archive)

