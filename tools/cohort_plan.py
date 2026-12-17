"""Rebuild the frozen workload and the small, public task index. No API access."""
import argparse
import hashlib
import itertools
import json
import math
from pathlib import Path
import random
from sentifox.services.peer_review import ROOT, catalogue
from cohort_snapshot import DIGEST, N

SOURCE = "4ef0049e3a2e381b22d50fe626cf4f25495fc468"


def generate():
    modules = catalogue(ROOT / "src/sentifox")
    rng = random.Random(675)
    chosen = set(rng.sample(range(math.comb(len(modules),4)),N))
    jobs = [m for i,m in enumerate(itertools.combinations(range(len(modules)),4)) if i in chosen]
    rng.shuffle(jobs)
    lines = bytearray()
    for a,job in enumerate(jobs):
        peers = [(a+k)%N for k in (1,-1,N//3,-(N//4))]
        row = dict(identity=a, modules=job,candidates=peers)
        lines.extend((json.dumps(row,separators=(',',':'))+'\n').encode())
    if hashlib.sha256(lines).hexdigest() != DIGEST:
        raise ValueError('Unexpected workload. Check the pinned source and Python version.')
    return modules, jobs, lines


if __name__ == '__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('folder',type=Path)
    parser.add_argument('--site',type=Path)
    args=parser.parse_args()
    modules,jobs,lines=generate()
    args.folder.mkdir(parents=True,exist_ok=True)
    plan=dict(source=SOURCE,modules=[m.name for m in modules],tasks=N,sha256=DIGEST)
    with (args.folder/'work-orders.jsonl').open('xb') as f:
        f.write(lines)
    with (args.folder/'plan.json').open('x',encoding='utf8') as f:
        json.dump(plan,f)
    if args.site:
        info=[[m.name,m.sync,m.asynchronous] for m in modules]
        (args.site/'modules.json').write_bytes((json.dumps(info)+'\n').encode())
        (args.site/'orders.bin').write_bytes(bytes(itertools.chain.from_iterable(jobs)))
    print(len(modules),len(jobs),DIGEST)
