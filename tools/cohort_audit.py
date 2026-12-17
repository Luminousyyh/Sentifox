"""Recompute the public two-round study using only Python's standard library.

Usage: python tools/cohort_audit.py
The default path needs neither network nor API credentials. Use --ledger to
export a local terminal ledger, or --inspect to check an in-progress run.
"""
import argparse
import ast
from collections import Counter
import csv
import gzip
import hashlib
from itertools import combinations
import json
import math
from pathlib import Path
import random
import re
import sqlite3

ROOT = Path(__file__).resolve().parents[1]
SITE = ROOT / 'site'
N = 100000
COLS = 'id phase actor state target answer expected inp out hit ts latency receipt'.split()
PLAN = 'f1344d575c9362d94cdbef3d3ee6c21a30eb35cd4f7bb9f18f8ff3a7c1eddcff'


def require(test, why):
    if not test:
        raise ValueError(why)


def catalogue():
    root = ROOT/'src/sentifox'
    counts = []
    for path in sorted(root.rglob('*.py'),key=lambda p:p.relative_to(root).as_posix()):
        kinds = Counter(type(n) for n in ast.walk(ast.parse(path.read_text(encoding='utf-8-sig'))))
        if kinds[ast.FunctionDef]+kinds[ast.AsyncFunctionDef]:
            counts.append([path.relative_to(root).as_posix(),kinds[ast.FunctionDef],kinds[ast.AsyncFunctionDef]])
    require(counts == json.loads((SITE/'modules.json').read_bytes()), 'module inventory')
    return counts


def peers(a):
    return ((a+1)%N,(a-1)%N,(a+33333)%N,(a-25000)%N)


def workload():
    modules = catalogue()
    packed = (SITE/'orders.bin').read_bytes()
    require(len(packed)==4*N, 'order length')
    rng = random.Random(675)
    positions = set(rng.sample(range(math.comb(len(modules),4)),N))
    tasks = [job for i,job in enumerate(combinations(range(len(modules)),4)) if i in positions]
    rng.shuffle(tasks)
    digest = hashlib.sha256()
    for a,ids in enumerate(tasks):
        require(bytes(ids)==packed[4*a:4*a+4], 'wrong module order')
        order = dict(identity=a,modules=ids,candidates=peers(a))
        digest.update((json.dumps(order,separators=(',',':'))+'\n').encode())
    require(digest.hexdigest()==PLAN, 'plan digest')
    return [set(job) for job in tasks], [sum(sum(modules[j][1:]) for j in job) for job in tasks]


def read_ledger(folder):
    db = sqlite3.connect((folder/'study.sqlite3').resolve().as_uri()+'?mode=ro',uri=True)
    try:
        db.execute('begin')
        info = dict(db.execute('select * from info'))
        require(info['plan']==PLAN and info['model']=='deepseek-flash','ledger identity')
        records = list(db.execute('select '+','.join(COLS)+' from decisions order by id'))
        return info['status'], records
    finally:
        db.close()


def public_row(row):
    # Without a receipt the local token budget is a reservation, not usage.
    return row if row[-1] else row[:7]+(None,None,None)+row[10:]


def export(rows, dest):
    import io
    with dest.open('wb') as handle, gzip.GzipFile(fileobj=handle,mode='wb',mtime=0,filename='') as stream:
        with io.TextIOWrapper(stream,encoding='ascii',newline='') as text:
            out = csv.writer(text,lineterminator='\n')
            out.writerow(COLS)
            out.writerows(map(public_row,rows))


def read_public(path):
    with gzip.open(path,'rt',encoding='ascii',newline='') as file:
        rows=csv.reader(file)
        require(next(rows)==COLS,'column order')
        for row in rows:
            require(len(row)==len(COLS), 'columns')
            yield tuple(None if not c else c if j in (3,12) else int(c) for j,c in enumerate(row))


def component_sizes(adj):
    visited = set()
    result = Counter()
    for root,nodes in enumerate(adj):
        if not nodes or root in visited:
            continue
        visited.add(root)
        stack=[root]
        size=0
        while stack:
            a=stack.pop()
            size+=1
            for b in adj[a]:
                if b not in visited:
                    visited.add(b)
                    stack.append(b)
        result[size]+=1
    return {str(s):result[s] for s in sorted(result)}


def verify(records,partial=False):
    jobs, totals = workload()
    valid,correct,states = [0,0],[0,0],Counter()
    answers, target = [None]*N,[None]*N
    graph, inbox = [[] for _ in range(N)], [[] for _ in range(N)]
    reviewers = [-1]*N
    eligible = [0]*N
    changes = [0]*4
    seen,agents,responded = set(),set(),set()
    accepted_multi = 0
    accepted = good = selfchecks = both = hit = inp = out = 0
    choice = {k:[0]*4 for k in ['all','equal','unique','matched']}
    count = first = last = candidates = optimal = uniform_quarters = 0
    for index,row in enumerate(records):
        no,phase,a,state,b,y,e,i,o,h,t,latency,receipt=row
        require(index==no==a+(phase-1)*N and phase in (1,2) and 0<=a<N,'slot order')
        count+=1
        states[state]+=1
        if state=='reserved':
            require(partial,'unresolved reservation')
            continue
        require(re.fullmatch('ok|network|invalid|http_[0-9]{3}|budget_anomaly',state),'status')
        require(t>0 and latency>=0,'bad timestamp')
        first=min(first or t,t)
        last=max(last,t)
        if receipt:
            require(re.fullmatch('[0-9a-f]{24}',receipt) and receipt not in seen,'duplicate or bad receipt')
            require(0<=h<=i and 0<=o<=16,'token limits')
            seen.add(receipt)
            responded.add(a)
            inp+=i
            out+=o
            hit+=h
        if state!='ok':
            require((b,y,e)==(None,None,None),'action from failed response')
            continue
        require(receipt and 0<=b<N and 0<=y<=99999, 'decision')
        valid[phase-1]+=1
        agents.add(a)
        correct[phase-1]+=int(y==e)
        if phase==1:
            require(e==totals[a] and b in peers(a),'proposal')
            target[a],answers[a]=b,y
            inbox[b].append(a)
            for j in peers(a):
                eligible[j]+=1
            # Use the post-pilot prompt only for candidate-position comparisons.
            if a<64:
                continue
            k=peers(a).index(b)
            scores=[len(jobs[a]&jobs[p]) for p in peers(a)]
            best=max(scores)
            candidates+=1
            choice['all'][k]+=1
            optimal+=int(scores[k]==best)
            uniform_quarters+=scores.count(best)
            if min(scores)==best:
                choice['equal'][k]+=1
            if scores.count(best)==1:
                u=scores.index(best)
                choice['unique'][u]+=1
                choice['matched'][u]+=int(u==k)
        else:
            require(e==totals[b],'wrong reviewed task')
            both+=int(target[a] is not None)
            if a==b:
                require(not inbox[a],'self-check with invitations')
                selfchecks+=1
            else:
                require(target[b]==a and b in inbox[a], 'acceptance without actual invitation')
                accepted+=1
                accepted_multi+=int(len(inbox[a])>1)
                good+=int(y==e==answers[b])
                changes[2*int(answers[b]==e)+int(y==e)]+=1
                reviewers[a]=b
                graph[a].append(b)
                graph[b].append(a)
    require(partial or count==2*N,'short ledger')
    sizes=component_sizes(graph)
    mutual=sum(1 for a,b in enumerate(reviewers) if a<b and reviewers[b]==a)
    # If each valid inviter chose uniformly and independently among four peers,
    # this is the exact expected count of nonempty inboxes, times 256.
    random256=sum(256-3**d*4**(4-d) for d in eligible)
    return dict(count=count,states=dict(states),receipts=len(seen),usage=[inp,out,hit],active=len(agents),
                responded=len(responded),accepted_multi=accepted_multi,
                valid=valid,correct=correct,both=both,accepted=accepted,verified=good,selfchecks=selfchecks,
                teams=sum(sizes.values()),largest=max(map(int,sizes),default=0),
                members=sum(int(k)*v for k,v in sizes.items()),sizes=sizes,
                inbox=[sum(len(i)==n for i in inbox) for n in range(5)],
                changes=changes,mutual=mutual,uniform_inboxes_256=random256,
                post64={**choice,'n':candidates,'optimal':optimal,'uniform_quarters':uniform_quarters},
                first=first,last=last)


def main():
    ap=argparse.ArgumentParser()
    ap.add_argument('--ledger',type=Path)
    ap.add_argument('--inspect',action='store_true')
    ap.add_argument('--dest',type=Path,default=SITE/'evidence')
    args=ap.parse_args()
    summary=args.dest/'audit.json'
    trace=args.dest/'decisions.csv.gz'
    if args.ledger:
        status,rows=read_ledger(args.ledger)
        stats=verify(rows,partial=args.inspect)
        if args.inspect:
            print(status,stats)
            return
        require(status=='complete','not complete')
        args.dest.mkdir(parents=True,exist_ok=True)
        export(rows,trace)
        stats['sha256']=hashlib.sha256(trace.read_bytes()).hexdigest()
        summary.write_bytes((json.dumps(stats,indent=2)+'\n').encode())
    else:
        stats=json.loads(summary.read_bytes())
    require(stats['sha256']==hashlib.sha256(trace.read_bytes()).hexdigest(),'trace digest')
    require(verify(read_public(trace))=={k:v for k,v in stats.items() if k!='sha256'},'public replay')
    snap=json.loads((SITE/'cohort.json').read_bytes())
    require(snap['status']=='complete' and snap['settled']==stats['count'],'snapshot status')
    for k in stats.keys() & snap.keys():
        require(snap[k]==stats[k],'snapshot mismatch '+k)
    print('Verified',stats)


if __name__=='__main__':
    main()
