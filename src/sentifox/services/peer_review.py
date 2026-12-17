"""Individual DeepSeek decisions with an explicit, shared, fail-closed budget.

There is no model fallback. The public trace contains parsed actions and usage
only. Raw prompts, credentials, model text and HTTP headers stay out of files.
"""

from __future__ import annotations

import argparse
import ast
import asyncio
import getpass
import hashlib
import json
import os
from pathlib import Path
import time
import uuid
from dataclasses import dataclass

import httpx

from sentifox.adapters.delegate import Ledger, MODEL, STAGES, URL

MAX_NEW = 32
STAGE = "peer_review"
ROOT = Path(__file__).resolve().parents[3]


@dataclass(frozen=True)
class Task:
    name: str
    sync: int
    asynchronous: int
    classes: int
    total: int

    def message(self, idx):
        return f"{idx} {self.name} sync={self.sync} async={self.asynchronous} classes={self.classes}"


def catalogue(path):
    result = []
    for f in sorted(path.rglob("*.py"), key=lambda f: f.relative_to(path).as_posix()):
        tree = ast.parse(f.read_text(encoding="utf-8-sig"))
        defs = sum(isinstance(n, ast.FunctionDef) for n in ast.walk(tree))
        asyncs = sum(isinstance(n, ast.AsyncFunctionDef) for n in ast.walk(tree))
        classes = sum(isinstance(n, ast.ClassDef) for n in ast.walk(tree))
        # Verify totals with a second traversal, independent of the reported subtotals.
        class Counter(ast.NodeVisitor):
            count = 0

            def visit_FunctionDef(self, node):
                self.count += 1
                self.generic_visit(node)

            visit_AsyncFunctionDef = visit_FunctionDef

        count = Counter()
        count.visit(tree)
        if count.count != defs + asyncs:
            raise ValueError("AST traversal mismatch")
        if count.count:
            result.append(Task(f.relative_to(path).as_posix(), defs, asyncs, classes, count.count))
    return result


def components(n, edges):
    parent = list(range(n))

    def root(x):
        while x != parent[x]:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    for a, b in edges:
        parent[root(a)] = root(b)
    counts = {}
    for i in range(n):
        r = root(i)
        counts[r] = counts.get(r, 0) + 1
    return sorted([n for n in counts.values() if n > 1], reverse=True)


def parsed(message, choices):
    item = json.loads(message)
    if not isinstance(item, dict):
        raise ValueError("object required")
    target, count = item.get("id"), item.get("count")
    if type(target) is not int or target not in choices or type(count) is not int or not 0 <= count <= 100000:
        raise ValueError("invalid answer")
    return target, count


class Session:
    def __init__(self, tasks, source):
        self.tasks = tasks
        self.start = int(time.time())
        self.run_id = uuid.uuid4().hex[:12]
        self.actions = []
        self.outgoing = {}
        self.incoming = [[] for _ in tasks]
        self.accepted = {}
        self.source = source

    def prompt(self, i, phase):
        prefix = (
            'Independent code census. Count all sync plus async functions, excluding classes. '
            'Return just JSON {"id":integer,"count":integer}. '
        )
        if phase == 1:
            # Each node sees two near and two remote candidates. No reviewer is appointed.
            n = len(self.tasks)
            candidates = list(dict.fromkeys((i + k) % n for k in (1, -1, max(2, n // 3), -(n // 4))))
            brief = (
                f"You are agent {i}. Report your own function count. Choose ONE related peer to review it. "
                "id=chosen peer, count=your result.\nYour data " + self.tasks[i].message(i) +
                "\nPeers\n" + "\n".join(f"{j} {self.tasks[j].name}" for j in candidates)
            )
        else:
            # No proposal answer is revealed to its reviewer before the decision.
            candidates = self.incoming[i] or [i]
            instruction = ("Select ONE incoming request to accept based on relevance. "
                           if self.incoming[i] else "No incoming requests. Recheck your own module. ")
            prior = f"Your outgoing request went to {self.outgoing[i][0]}. " if i in self.outgoing else ""
            brief = (
                f"You are agent {i} of {self.tasks[i].name}. " + prior + instruction +
                "id=author of chosen module, count=your independent count for it.\n" +
                "\n".join(self.tasks[j].message(j) for j in candidates)
            )
        return prefix, brief, candidates

    def record(self, action):
        i, target = action["agent"], action.get("peer")
        if action["state"] == "ok":
            if action["phase"] == 1:
                self.outgoing[i] = (target, action["count"])
                self.incoming[target].append(i)
                expected = self.tasks[i].total
            else:
                expected = self.tasks[target].total
                if target != i:
                    if self.outgoing[target][0] != i:
                        raise ValueError("review without an invitation")
                    self.accepted[target] = (i, action["count"])
            action["expected"] = expected
            action["correct"] = expected == action["count"]
        self.actions.append(action)

    def snapshot(self, status):
        successful = [e for e in self.actions if e["state"] == "ok"]
        active = {e["agent"] for e in successful}
        teams = components(len(self.tasks), ((j, b) for j, (b, _) in self.accepted.items()))
        checked = sum(self.tasks[j].total == result == self.outgoing[j][1]
                      for j, (_, result) in self.accepted.items())
        return dict(
            schema=1, run=self.run_id, status=status, started=self.start, updated=int(time.time()),
            source=self.source, model=MODEL, intended=len(self.tasks), agents=len(active),
            modules=[task.name for task in self.tasks], attempts=len(self.actions), valid=len(successful),
            sent=len(self.outgoing), accepted=len(self.accepted), verified=checked, teams=teams,
            input=sum(e.get("input", 0) for e in self.actions),
            output=sum(e.get("output", 0) for e in self.actions), events=self.actions,
        )


def store_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(value, ensure_ascii=True, separators=(",", ":")) + "\n", encoding="utf8")
    tmp.replace(path)


async def ask(client, ledger, token, session, agent, phase):
    system, user, candidates = session.prompt(agent, phase)
    cap = len(user.encode()) + len(system.encode()) + 512
    ticket = ledger.reserve(STAGE, cap, MAX_NEW)
    body = dict(model=MODEL, thinking={"type": "disabled"}, max_tokens=MAX_NEW,
                temperature=0, response_format={"type": "json_object"}, stream=False,
                messages=[dict(role="system", content=system), dict(role="user", content=user)])
    action = dict(phase=phase, agent=agent, state="transport_error")
    used = None
    start = time.perf_counter()
    try:
        response = await client.post(URL, json=body, headers={"Authorization": "Bearer " + token})
        action["state"] = "http_" + str(response.status_code)
        if response.status_code == 200:
            action["state"] = "malformed"
            result = response.json()
            usage = result["usage"]
            inp, out = int(usage["prompt_tokens"]), int(usage["completion_tokens"])
            if not 1 <= inp <= cap or not 0 <= out <= MAX_NEW:
                action["state"] = "overrun"
                return action
            used = inp, out
            receipt = hashlib.sha256(str(result["id"]).encode()).hexdigest()[:20]
            action.update(input=inp, output=out, receipt=receipt)
            choice = result["choices"][0]
            if choice["finish_reason"] == "stop":
                target, count = parsed(choice["message"]["content"], candidates)
                action.update(state="ok", peer=target, count=count)
    except (httpx.HTTPError, ValueError, TypeError, IndexError, KeyError):
        pass
    finally:
        action.update(at=int(time.time()), ms=round(1000 * (time.perf_counter() - start)))
        ledger.settle(ticket, action["state"], used)
    return action


async def run(session, ledger, token, path, parallel, interval, client):
    def save(status):
        data = session.snapshot(status)
        store_json(path, data)
        print(status, data["attempts"], data["agents"], data["sent"], data["accepted"],
              data["verified"], flush=True)

    try:
        for phase in (1, 2):
            phase_name = "proposing" if phase == 1 else "reviewing"
            # First request probes the live provider. No automatic retries or substitutions.
            i = 0
            while i < len(session.tasks):
                end = min(i + (1 if i == 0 and phase == 1 else parallel), len(session.tasks))
                batch = [ask(client, ledger, token, session, idx, phase) for idx in range(i, end)]
                replies = await asyncio.gather(*batch, return_exceptions=True)
                failed = False
                for item in replies:
                    if isinstance(item, BaseException):
                        failed = True
                        continue
                    session.record(item)
                    if item["state"] not in ("ok", "malformed"):
                        failed = True
                if failed or not session.outgoing:
                    save("stopped")
                    return False
                save(phase_name)
                i = end
                if interval and not (phase == 2 and end == len(session.tasks)):
                    await asyncio.sleep(interval)
        save("complete" if all(e["state"] == "ok" for e in session.actions) else "partial")
        return True
    except BaseException:
        save("stopped")
        raise


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--agents", type=int, required=True)
    parser.add_argument("--source", required=True, help="Audited source revision")
    parser.add_argument("--parallel", type=int, default=3)
    parser.add_argument("--interval", type=float, default=0)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--paid", required=True, action="store_true", help="Enable two real requests per participant")
    args = parser.parse_args()
    tasks = catalogue(ROOT / "src/sentifox")
    if not 6 <= args.agents <= len(tasks) or not 1 <= args.parallel <= 8 or args.interval < 0:
        parser.error("Invalid participant count, concurrency, or interval")
    if len(args.source) != 40 or any(c not in "0123456789abcdef" for c in args.source):
        parser.error("Expected a full source commit")
    if args.output.exists():
        parser.error("Refusing to overwrite an existing trace")
    ledger = Ledger(Path.home() / ".sentifox" / "deepseek-budget.sqlite3")
    if ledger.report()["stages"][STAGE][0] + args.agents * 2 > STAGES[STAGE][0]:
        parser.error("Insufficient remaining stage requests")
    token = os.environ.get("DEEPSEEK_API_KEY") or getpass.getpass("DeepSeek credential: ")
    if not token or not token.startswith("sk-"):
        parser.error("Missing DeepSeek key")

    async def launch():
        async with httpx.AsyncClient(timeout=40, follow_redirects=False) as client:
            return await run(Session(tasks[:args.agents], args.source), ledger, token, args.output,
                             args.parallel, args.interval, client)

    raise SystemExit(0 if asyncio.run(launch()) else 1)


if __name__ == "__main__":
    main()
