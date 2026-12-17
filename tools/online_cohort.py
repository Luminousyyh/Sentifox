"""Two per-identity paid decisions, at most once each. No simulator or fallback.

Input is a validated work manifest derived from the public SentiFox AST.
SQLite is the durable request fence. An interrupted reservation is never sent
again, even if no response was recorded. Use the same directory to resume.
"""
from __future__ import annotations

import argparse
import asyncio
from collections import Counter, deque
from dataclasses import dataclass
import getpass
from hashlib import sha256
import json
from pathlib import Path
import re
import sqlite3
import time

import aiohttp

from sentifox.services.peer_review import ROOT, MODEL, URL, catalogue

N = 100_000
LIMIT = 200_000
MAXOUT = 16
INPUT_LIMIT = 80_000_000
OUTPUT_LIMIT = 6_400_000
MAX_IN_FLIGHT = 48
PLAN_DIGEST = "f1344d575c9362d94cdbef3d3ee6c21a30eb35cd4f7bb9f18f8ff3a7c1eddcff"
SOURCE = "4ef0049e3a2e381b22d50fe626cf4f25495fc468"
RUN = "sf-" + PLAN_DIGEST[:12]
CLOCK = time.monotonic


@dataclass(slots=True)
class Work:
    modules: str
    candidates: tuple
    sync: int
    asynchronous: int
    total: int


def read_jobs(folder):
    meta = json.loads((folder / "plan.json").read_text(encoding="utf8"))
    raw = (folder / "work-orders.jsonl").read_bytes()
    if sha256(raw).hexdigest() != PLAN_DIGEST or meta["source"] != SOURCE:
        raise ValueError("Wrong source manifest")
    modules = catalogue(ROOT / "src/sentifox")
    if [t.name for t in modules] != meta["modules"]:
        raise ValueError("Source catalogue changed")
    jobs = []
    for line in raw.splitlines():
        rec = json.loads(line)
        ids = rec["modules"]
        if rec["identity"] != len(jobs) or len(set(ids)) != 4:
            raise ValueError("Bad identity")
        tags = " ".join(chr(65+i//26)+chr(65+i%26) for i in ids)
        jobs.append(Work(tags, tuple(rec["candidates"]),
                         *[sum(getattr(modules[i], x) for i in ids) for x in ("sync","asynchronous","total")]))
    if len(jobs) != N or len({j.modules for j in jobs}) != N:
        raise ValueError("Bad number of distinct assignments")
    return jobs


def prompt(jobs, a, prior, inbox, phase):
    owner = jobs[a]
    head = f"Agent {a}. My modules: {owner.modules}."
    if phase == 1:
        options = owner.candidates
        question = " Choose a reviewer sharing the most modules."
    elif inbox:
        options = sorted(inbox)
        memory = f" Invited {prior}." if prior is not None else ""
        if a >= 138 and len(options)==1:
            other = jobs[options[0]]
            return (head + memory + f" One incoming request (A) for {other.modules}."
                    f" Accept A. Compute {other.sync} + {other.asynchronous}."
                    " Reply only A followed by the sum."), options
        question = memory + " Accept one related review."
    else:
        options = [a]
        return head + f" No requests. Self-check {owner.sync} + {owner.asynchronous}. Reply only A followed by the result.", options
    for k,b in enumerate(options):
        t = jobs[b]
        question += f"\n{chr(65+k)} {t.modules}"
        if phase == 2:
            question += f" {t.sync} + {t.asynchronous}"
    if phase == 1:
        question += f"\nCompute {owner.sync} + {owner.asynchronous}. Output only reviewer letter then numeric result."
    elif a>=138:
        letters = "ABCD"[:len(options)]
        question += f"\nChoose one of {' or '.join(letters)}. Reply only its letter followed by the sum for that row."
    else:
        question += "\nOutput only chosen letter then result of its addition."
    return head + question, options


def parse(text, options):
    match = re.fullmatch(r"\s*([A-D])[\s,:=]*(\d{1,5})[.]?\s*",text,re.I)
    if not match:
        return None
    slot = ord(match[1].upper()) - 65
    if slot >= len(options):
        return None
    return options[slot], int(match[2])


def connect(path):
    db = sqlite3.connect(path,timeout=20)
    db.execute("pragma journal_mode=wal")
    db.execute("pragma synchronous=FULL")
    db.executescript("""
    create table if not exists info(k text primary key, v text not null);
    create table if not exists decisions(
        id integer primary key check(id>=0 and id<200000),
        phase integer not null, actor integer not null, state text not null,
        target integer, answer integer, expected integer,
        inp integer not null, out integer not null, hit integer not null default 0,
        ts integer not null, latency integer, receipt text,
        unique(phase,actor), check(phase in (1,2) and actor>=0 and actor<100000),
        check(id=(phase-1)*100000+actor)
    );
    """)
    with db:
        for k,v in (("plan", PLAN_DIGEST),("started",str(int(time.time()))),("model",MODEL)):
            db.execute("insert or ignore into info values(?,?)",(k,v))
    if dict(db.execute("select * from info"))["plan"] != PLAN_DIGEST:
        raise ValueError("run mismatch")
    return db


def note(db, status):
    with db:
        db.executemany("insert or replace into info values (?,?)",
                       (("status",status),("heartbeat",str(int(time.time())))))


async def request(client, key, call):
    pos, query, options, cap = call
    start=CLOCK()
    state, target, answer, receipt = "network",None,None,None
    inp,out,hit=cap,MAXOUT,0
    try:
        async with client.post(URL,allow_redirects=False,headers={"Authorization":"Bearer "+key},json={
            "model":MODEL,"thinking":{"type":"disabled"},"temperature":0,"stream":False,
            "max_tokens":MAXOUT,"messages":[{"role":"user","content":query}]}) as r:
            state="http_"+str(r.status)
            payload=await r.read()
        if r.status==200:
            state="invalid"
            data=json.loads(payload)
            u=data["usage"]
            i,o=int(u["prompt_tokens"]),int(u["completion_tokens"])
            if not 0<i<=cap or not 0<=o<=MAXOUT:
                state="budget_anomaly"
            else:
                inp,out=i,o
                hit=max(0,min(inp,int(u.get("prompt_cache_hit_tokens",0))))
                receipt=sha256(str(data["id"]).encode()).hexdigest()[:24]
                choice=data["choices"][0]
                result=parse(choice["message"]["content"],options)
                if result and choice["finish_reason"]=="stop":
                    target,answer=result
                    state="ok"
    except (aiohttp.ClientError,asyncio.TimeoutError,OSError,KeyError,IndexError,ValueError,TypeError):
        pass
    return pos,state,target,answer,inp,out,hit,int(time.time()),round((CLOCK()-start)*1000),receipt


class Study:
    def __init__(self,folder,jobs):
        self.folder=folder
        self.db=connect(folder/"study.sqlite3")
        self.jobs=jobs
        self.started=CLOCK()
        self.inbox=[[] for _ in jobs]
        self.prior={}
        self.next=0
        self.counts=Counter()
        self.inp=self.out=0
        for pos,state,target,i,o in self.db.execute("select id,state,target,inp,out from decisions order by id"):
            if self.next!=pos:
                raise ValueError("Non-contiguous request ledger")
            self.next+=1
            self.inp+=i
            self.out+=o
            self.counts[state]+=1
            if pos<N and state=="ok":
                self.prior[pos]=target
                self.inbox[target].append(pos)
        self.offset=self.next
        self.cap=1
        self.last=0
        self.slow=0

    def reserve(self, count):
        phase=1 if self.next<N else 2
        end=min(self.next+count,N*phase,LIMIT)
        batch=[]
        si,so=self.inp,self.out
        for pos in range(self.next,end):
            a=pos%N
            query,options=prompt(self.jobs,a,self.prior.get(a),self.inbox[a],phase)
            cap=len(query.encode())+128
            si+=cap
            so+=MAXOUT
            if si>INPUT_LIMIT or so>OUTPUT_LIMIT or si*2+so*8>48_500_000:
                break
            batch.append((pos,query,options,cap))
        if not batch:
            return []
        with self.db:
            self.db.executemany("insert into decisions(id,phase,actor,state,inp,out,ts) values(?,?,?,'reserved',?,?,?)",
                                [(p,phase,p%N,cap,MAXOUT,int(time.time())) for p,_,_,cap in batch])
        self.inp+=sum(c[-1] for c in batch)
        self.out+=len(batch)*MAXOUT
        self.next+=len(batch)
        return batch

    def settle(self, packets):
        changes=[]
        for cap, row in packets:
            pos,state,target,answer,i,o,hit,ts,ms,receipt=row
            expected=None
            if state=="ok":
                if pos<N:
                    self.prior[pos]=target
                    self.inbox[target].append(pos)
                    expected=self.jobs[pos].total
                else:
                    expected=self.jobs[target].total
            changes.append((state,target,answer,expected,i,o,hit,ts,ms,receipt,pos))
            self.counts[state]+=1
            self.inp+=i-cap
            self.out+=o-MAXOUT
        with self.db:
            self.db.executemany("""update decisions set state=?,target=?,answer=?,expected=?,inp=?,out=?,
                hit=?,ts=?,latency=?,receipt=? where id=? and state='reserved'""",changes)

    def report(self, status):
        note(self.db,status)
        done=sum(self.counts.values())
        print("METRIC",status,done,self.counts["ok"],self.inp,self.out,
              round((done-self.offset)/max(CLOCK()-self.started,.1),1),self.cap,dict(self.counts),flush=True)
        self.last=CLOCK()

    async def execute(self, client, keys, ceiling):
        pending={}
        stop=None
        # Evaluate new work independently after a network incident. Never resend
        # failed or unresolved ledger slots when restarting with lower concurrency.
        failures=deque(maxlen=1000)
        while self.next<ceiling or pending:
            if (self.folder/"STOP").exists():
                stop="operator_stop"
            if self.next==N and pending:
                free=0
            else:
                free=min(self.cap-len(pending),ceiling-self.next)
            if not stop and free>0:
                batch=self.reserve(free)
                if not batch:
                    stop="budget"
                for item in batch:
                    pending[asyncio.create_task(request(client,keys[(item[0] % N) % len(keys)],item))]=item[3]
            if not pending:
                break
            done,_=await asyncio.wait(pending,timeout=5,return_when=asyncio.FIRST_COMPLETED)
            if len(pending)>10 and len(done)<8:
                await asyncio.sleep(.04)
                done={t for t in pending if t.done()}
            packets=[(pending.pop(t),t.result()) for t in done]
            self.settle(packets)
            states=Counter(row[1] for _,row in packets)
            failures.extend(row[1]!="ok" for _,row in packets)
            if any(k in ("http_401","http_403","http_402","http_400","http_404","budget_anomaly") for k in states):
                stop="provider_stop"
            if states["http_429"] or states["network"]:
                self.cap=max(1,self.cap//2)
                self.slow=CLOCK()+20
                await asyncio.sleep(.45)
            if CLOCK()>=self.slow:
                good=sum(self.counts.values())-self.offset
                self.cap=min(MAX_IN_FLIGHT, 1 if good<1 else 4 if good<12 else 12 if good<48 else
                             24 if good<180 else 32 if good<500 else MAX_IN_FLIGHT)
            count=sum(self.counts.values())
            if sum(failures)>max(4,len(failures)*.02) or states["network"]>=4:
                stop="error_limit"
            if self.last==0 or CLOCK()-self.last>=10 or count==N:
                self.report("reviewing" if count>=N else "proposing")
            if stop and not pending:
                break
        status=stop or ("complete" if self.next==LIMIT else "checkpoint")
        self.report(status)
        return status


def main():
    ap=argparse.ArgumentParser()
    ap.add_argument("folder",type=Path)
    ap.add_argument("--paid",action="store_true",required=True)
    ap.add_argument("--through",type=int,required=True)
    args=ap.parse_args()
    if not 1<=args.through<=LIMIT:
        ap.error("Request ceiling exceeded")
    jobs=read_jobs(args.folder)
    study=Study(args.folder,jobs)
    if study.next>=args.through:
        print("STOP no unused slots")
        return
    keys=json.loads(getpass.getpass("DeepSeek credential: "))
    if not isinstance(keys,list) or not keys or not all(k.startswith("sk-") for k in keys):
        ap.error("Missing credentials")

    async def start():
        limits=aiohttp.TCPConnector(limit=MAX_IN_FLIGHT,keepalive_timeout=25)
        timeout=aiohttp.ClientTimeout(total=95,connect=38)
        async with aiohttp.ClientSession(timeout=timeout,connector=limits) as client:
            await study.execute(client,keys,args.through)
    try:
        asyncio.run(start())
    except BaseException:
        note(study.db,"interrupted")
        raise
    finally:
        study.db.close()


if __name__=="__main__":
    main()
