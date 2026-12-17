"""Project a consistent read transaction into the public SentiFox dashboard."""
from collections import Counter
from pathlib import Path
import argparse
import json
import sqlite3

N = 100_000
DIGEST = 'f1344d575c9362d94cdbef3d3ee6c21a30eb35cd4f7bb9f18f8ff3a7c1eddcff'


def snapshot(db):
    info = dict(db.execute('select * from info'))
    if info['plan'] != DIGEST or info['model'] != 'deepseek-flash':
        raise ValueError('Wrong study')
    status = info['status']
    if status not in ('proposing','reviewing','complete','budget','operator_stop',
                      'error_limit','provider_stop','interrupted','checkpoint'):
        raise ValueError('Unrecognized state')
    parent = list(range(N))
    def root(a):
        while a != parent[a]:
            parent[a] = parent[parent[a]]
            a = parent[a]
        return a
    invitations = [None] * N
    answers = [None] * N
    grid = bytearray(b'0' * N)
    valid = [0,0]
    correct = [0,0]
    counts = Counter()
    accepted = verified = selfchecks = both = active = 0
    inp = out = hit = receipts = 0
    updated = int(info['heartbeat'])
    sql = """select phase,actor,state,target,answer,expected,inp,out,hit,ts,receipt
             from decisions order by id"""
    for phase,a,state,b,y,t,i,o,h,ts,r in db.execute(sql):
        counts[state] += 1
        if state == 'reserved':
            continue
        updated = max(updated,ts)
        if r:
            receipts += 1
            inp += i
            out += o
            hit += h
        if state != 'ok':
            grid[a] = 52
            continue
        valid[phase-1] += 1
        correct[phase-1] += int(y == t)
        if phase == 1:
            invitations[a] = b
            answers[a] = y
            grid[a] = 49
            active += 1
        else:
            if invitations[a] is not None:
                both += 1
            else:
                active += 1
            if b == a:
                selfchecks += 1
                grid[a] = 50
            else:
                if invitations[b] != a:
                    raise ValueError('Acceptance without invitation')
                accepted += 1
                verified += int(answers[b] == t == y)
                parent[root(a)] = root(b)
                grid[a] = 51
    groups = Counter(root(i) for i in range(N)) if accepted else {}
    sizes = sorted((k for k in groups.values() if k > 1),reverse=True)
    cols = 'phase,actor,target,answer,expected,ts,latency'
    recent = [list(r) for r in db.execute(f"""select {cols} from decisions
              where state='ok' order by ts desc,id desc limit 32""")]
    for item in recent:
        item.append(answers[item[2]] if item[0]==2 else None)
    n = sum(counts.values())
    finished = n - counts['reserved']
    return dict(schema=2, plan=DIGEST, model=info['model'], status=status, n=N,
                started=int(info['started']),updated=updated,booked=n,settled=finished,
                receipts=receipts,pending=counts['reserved'],active=active,both=both,
                valid=valid,correct=correct,errors=finished-sum(valid),
                accepted=accepted,verified=verified,selfchecks=selfchecks,
                teams=len(sizes),largest=max(sizes,default=0),members=sum(sizes),
                usage=[inp,out,hit], grid=grid.decode('ascii'), recent=recent)


def make(folder):
    db = sqlite3.connect((folder/'study.sqlite3').resolve().as_uri()+'?mode=ro', uri=True)
    try:
        db.execute('begin')
        data = snapshot(db)
    finally:
        db.close()
    payload = json.dumps(data,separators=(',',':'))+'\n'
    temp = folder/'cohort.tmp'
    temp.write_bytes(payload.encode('ascii'))
    temp.replace(folder/'cohort.json')
    return data, payload


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('folder',type=Path)
    s,_ = make(parser.parse_args().folder)
    print({k:v for k,v in s.items() if k not in ('grid','recent')})
