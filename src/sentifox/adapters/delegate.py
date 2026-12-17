"""Restricted DeepSeek transport. The ledger records counts, never prompts or keys."""

from __future__ import annotations

import json
import os
import sqlite3
import time
from pathlib import Path
import httpx

LIMITS = (200, 600000, 100000)
STAGES = {
    "peer_review": (136, 581638, 99645),
    "probe": (5, 10000, 2000),
    "delegates": (35, 90000, 15000),
    "cooperation": (60, 180000, 30000),
    "paired": (70, 230000, 38000),
    "report": (20, 60000, 10000),
    "retry": (10, 30000, 5000),
}
URL = "https://api.deepseek.com/chat/completions"
MODEL = "deepseek-flash"


class BudgetError(RuntimeError):
    pass


class Ledger:
    def __init__(self, path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.connect() as db:
            db.execute(
                "CREATE TABLE IF NOT EXISTS calls (id INTEGER PRIMARY KEY, stage TEXT, ts INTEGER, inp INTEGER, out INTEGER, status TEXT, decision TEXT)"
            )

    def connect(self):
        return sqlite3.connect(self.path, timeout=10)

    @staticmethod
    def _totals(db, stage=None):
        sql = "SELECT COUNT(*),COALESCE(SUM(inp),0),COALESCE(SUM(out),0) FROM calls"
        return db.execute(sql + (" WHERE stage=?" if stage else ""), (stage,) if stage else ()).fetchone()

    def reserve(self, stage, inp, out):
        if stage not in STAGES or min(inp, out) <= 0:
            raise BudgetError("invalid reservation")
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            for key, cap in [(None, LIMITS), (stage, STAGES[stage])]:
                if any(a + b > c for a, b, c in zip(self._totals(db, key), (1, inp, out), cap)):
                    raise BudgetError("request or token limit reached")
            return db.execute(
                "INSERT INTO calls(stage,ts,inp,out,status) VALUES(?,?,?,?,?)",
                (stage, int(time.time()), inp, out, "reserved"),
            ).lastrowid

    def settle(self, ticket, status, usage=None, policy=None):
        with self.connect() as db:
            if usage is not None:
                db.execute(
                    "UPDATE calls SET inp=?,out=? WHERE id=? AND status='reserved'", (usage[0], usage[1], ticket)
                )
            db.execute(
                "UPDATE calls SET status=?,decision=? WHERE id=? AND status='reserved'", (status, policy, ticket)
            )

    def report(self):
        with self.connect() as db:
            return dict(
                model=MODEL,
                totals=self._totals(db),
                stages={k: self._totals(db, k) for k in STAGES},
                statuses=dict(db.execute("SELECT status,count(*) FROM calls GROUP BY status")),
            )


class Delegate:
    def __init__(self, ledger, key=None, stage="paired", transport=None):
        self.key = key or os.environ.get("DEEPSEEK_API_KEY")
        if not self.key:
            raise ValueError("DEEPSEEK_API_KEY is required for DeepSeek")
        self.ledger = ledger
        self.stage = stage
        self.transport = transport

    def __call__(self, context):
        system = (
            "Represent the elected delegates of a closed synthetic task market. "
            "Select one bidding rule for the next rounds to maximize completed four-stage jobs. "
            "specialize favors skill, trust favors reliable volunteers, balance preserves energy, "
            'retain favors existing teams. Return JSON only: {"policy":"specialize"}. '
            "Choose any of the four rule names. No explanation."
        )
        user = json.dumps(context, separators=(",", ":"), allow_nan=False)
        max_out = 96
        # Byte length upper bounds content tokens. Reserve extra for the two message envelopes.
        cap = len(system.encode()) + len(user.encode()) + 512
        ticket = self.ledger.reserve(self.stage, cap, max_out)
        status, used, policy = "transport_error", None, None
        try:
            body = dict(
                model=MODEL,
                messages=[dict(role="system", content=system), dict(role="user", content=user)],
                max_tokens=max_out,
                temperature=0,
                thinking={"type": "disabled"},
                response_format={"type": "json_object"},
                stream=False,
            )
            with httpx.Client(transport=self.transport, timeout=35, follow_redirects=False) as client:
                reply = client.post(URL, headers={"Authorization": "Bearer " + self.key}, json=body)
            status = "http_" + str(reply.status_code)
            if reply.status_code != 200:
                raise RuntimeError(status)
            status = "invalid_response"
            payload = reply.json()
            metrics = payload["usage"]
            used = (int(metrics["prompt_tokens"]), int(metrics["completion_tokens"]))
            if used[0] < 1 or used[1] < 0:
                used = None
                raise ValueError
            if used[0] > cap or used[1] > max_out:
                status = "reservation_exceeded"
                raise ValueError
            item = json.loads(payload["choices"][0]["message"]["content"])
            choice = item["policy"]
            if choice not in ("specialize", "balance", "trust", "retain"):
                raise ValueError
            policy, status = choice, "ok"
            return policy
        except Exception:
            raise RuntimeError("DeepSeek request failed: " + status) from None
        finally:
            self.ledger.settle(ticket, status, used, policy)
