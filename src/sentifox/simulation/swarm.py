"""Deterministic sparse cooperation simulator. No network, database or UI imports."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
import numpy as np
from scipy.sparse import csr_matrix

STRATEGIES = ("independent", "fixed", "local", "hybrid")
SCENARIOS = ("allocation", "skills", "information", "outage")
RULES = {
    "specialize": (0.68, 0.12, 0.10, 0.10),
    "trust": (0.42, 0.36, 0.12, 0.10),
    "balance": (0.42, 0.12, 0.36, 0.10),
    "retain": (0.43, 0.15, 0.10, 0.32),
}


@dataclass(frozen=True)
class Config:
    agents: int = 1000
    steps: int = 100
    seed: int = 42
    strategy: str = "local"
    scenario: str = "skills"

    def __post_init__(self):
        if not 10 <= self.agents <= 1_000_000 or not 1 <= self.steps <= 10000:
            raise ValueError("agents must be 10..1000000 and steps 1..10000")
        if self.strategy not in STRATEGIES or self.scenario not in SCENARIOS or self.seed < 0:
            raise ValueError("Invalid strategy, scenario or seed")


class Society:
    """All agents live in arrays. Each skill is a dimension of a local task market."""

    def __init__(self, cfg):
        self.cfg = cfg
        n = cfg.agents
        self.n = n
        self.jobs = max(1, n // 16)
        rng = np.random.default_rng(cfg.seed)
        self.ids = np.arange(n, dtype=np.int32)
        self.community = self.ids // 64
        self.ability = rng.uniform(0.12, 0.65, (n, 4)).astype("f")
        self.goal = rng.integers(0, 4, n)
        self.ability[self.ids, self.goal] = rng.uniform(0.76, 1.0, n)
        self.belief = rng.uniform(-1, 1, n).astype("f")
        self.mood = np.zeros(n, "f")
        self.trust = np.full(n, 0.5, "f")
        self.energy = rng.integers(8, 19, n, dtype=np.int32)
        self.initial = int(self.energy.sum())
        self.recharged = self.spent = 0
        self.team = self.ids.copy()
        self.last = np.full(n, -1, np.int32)
        self.memory = np.full((n, 4), -1, np.int32)
        self.contribution = np.zeros(n, np.int32)
        self.active = np.ones(n, bool)
        self.tick = self.completed = self.created = self.handoffs = 0
        self.joins = self.splits = self.links = self.rejections = 0
        self.stable = self.work = 0
        # Eight distinct outgoing links. Six near the agent, two long range.
        shift = np.array([-3, -2, -1, 1, 2, 3, 4, -4], np.int32)
        near = (self.ids[:, None] + shift) % n
        if n >= 16:
            far = rng.integers(4, n - 4, n, dtype=np.int32)
            near[:, 6] = (self.ids + far) % n
            near[:, 7] = (self.ids + far + 1) % n
        self.contacts = near
        perm = rng.permutation(self.ids)
        inverse = np.argsort(perm)
        self.fixed = perm[((inverse[:, None] // 9) * 9 + np.arange(9)) % n]
        self._graph()
        self.tasks = np.arange(self.jobs)
        self.policy = "specialize"
        self.events = []
        self.leaders = self.ids[:0]

    def _graph(self):
        self.graph = csr_matrix(
            (np.ones(self.n * 8, "f") / 8, self.contacts.ravel(), np.arange(0, self.n * 8 + 1, 8)),
            shape=(self.n, self.n),
        )

    def _new_tasks(self, rng):
        self.origin = rng.choice(self.n, self.jobs, replace=False).astype(np.int32)
        self.owner = self.origin.copy()
        self.demand = rng.integers(0, 4, (self.jobs, 4))
        if self.cfg.scenario == "skills":
            self.demand = (self.demand[:, :1] + np.arange(4)) % 4
        self.stage = np.zeros(self.jobs, np.int32)
        self.created += self.jobs
        self.evidence = np.zeros(self.jobs, "f")
        self.members = np.full((self.jobs, 4), -1, np.int32)
        self.active[:] = True
        self.events = []

    def context(self):
        # Only synthetic aggregate state and elected, high-contribution representatives.
        order = np.lexsort((self.ids, -self.trust, -self.contribution, self.community))
        reps = order[np.r_[True, np.diff(self.community[order]) != 0]]
        self.leaders = reps
        return dict(
            scenario=self.cfg.scenario,
            step=self.tick,
            agents=self.n,
            completions=self.completed,
            attempts=self.work,
            handoffs=self.handoffs,
            available=float(self.active.mean()),
            mean_energy=round(float(self.energy.mean()), 3),
            delegates=[
                dict(
                    id=int(i),
                    skill=int(self.goal[i]),
                    completed=int(self.contribution[i]),
                    trust=round(float(self.trust[i]), 3),
                )
                for i in reps[:8]
            ],
        )

    def _bids(self, tasks, required):
        owners = self.owner[tasks]
        if self.cfg.strategy == "independent":
            pool = owners[:, None]
        elif self.cfg.strategy == "fixed":
            pool = self.fixed[self.origin[tasks]]
        else:
            pool = np.column_stack((owners, self.contacts[owners]))
        skill = self.ability[pool, required[:, None]]
        a, b, c, d = RULES[self.policy]
        affinity = 1 - abs(self.belief[pool] - self.belief[owners, None]) / 2
        bid = (
            a * skill
            + b * self.trust[pool]
            + c * self.energy[pool] / 18
            + d * (self.team[pool] == self.team[owners, None])
            + 0.04 * affinity
            + 0.03 * (self.goal[pool] == required[:, None])
            + 0.02 * self.mood[pool]
        )
        price = 4 if self.cfg.scenario == "allocation" else 2
        willing = self.active[pool] & (self.energy[pool] >= price) & (bid >= 0.24)
        bid[~willing] = -np.inf
        choice = np.argmax(bid, axis=1)
        row = np.arange(len(tasks))
        candidate = pool[row, choice]
        best = bid[row, choice]
        # A volunteer can accept at most one invitation per round.
        idx = np.lexsort((tasks, -best, candidate))
        sel = idx[np.r_[True, np.diff(candidate[idx]) != 0]]
        sel = sel[np.isfinite(best[sel])]
        self.rejections += len(tasks) - len(sel)
        return tasks[sel], candidate[sel], required[sel], price

    def step(self):
        return self._advance(allow_introductions=True)

    def step_on_contacts(self, neighbors):
        """Run one local auction on an externally observed directed contact snapshot.

        Supply an (agents, 8) integer matrix. Pad missing slots with the row's own
        ID. A snapshot constrains this round only, including opinion updates.
        Successful handoffs may change teams but cannot invent external edges.
        """
        if self.cfg.strategy != "local":
            raise ValueError("contact snapshots require the local strategy")
        snapshot = np.asarray(neighbors)
        if snapshot.shape != (self.n, 8) or snapshot.dtype.kind not in "iu":
            raise ValueError("expected an integer contact matrix of shape (agents, 8)")
        if np.any(snapshot < 0) or np.any(snapshot >= self.n):
            raise ValueError("contact index outside the agent roster")
        contacts, graph = self.contacts, self.graph
        try:
            self.contacts = snapshot.astype(np.int32, copy=True)
            self._graph()
            return self._advance(allow_introductions=False)
        finally:
            self.contacts, self.graph = contacts, graph

    def _advance(self, *, allow_introductions):
        if self.tick >= self.cfg.steps:
            raise StopIteration
        rng = np.random.default_rng([self.cfg.seed, self.tick, 3721])
        if self.tick % 10 == 0:
            self._new_tasks(rng)
        if self.cfg.scenario == "outage" and self.tick % 10 == 2:
            self.active[rng.choice(self.n, self.n // 4, replace=False)] = False
        # Opinion updates read from a common snapshot.
        self.belief = 0.92 * self.belief + 0.08 * (self.graph @ self.belief)
        self.mood *= 0.93
        if self.tick % 3 == 0:
            replenish = self.energy < 18
            self.recharged += int(replenish.sum())
            self.energy += replenish
        stale = (self.last >= 0) & (self.last < self.tick - 6) & (self.team != self.ids)
        self.splits += int(stale.sum())
        self.team[stale] = self.ids[stale]
        pending = self.tasks[self.stage < 4]
        records = np.empty((0, 6), np.int64)
        if len(pending):
            req = self.demand[pending, self.stage[pending]]
            tasks, worker, skill, cost = self._bids(pending, req)
            old = self.owner[tasks].copy()
            prev = self.stage[tasks].copy()
            move = old != worker
            self.handoffs += int(move.sum())
            self.owner[tasks] = worker
            # Exogenous shocks are indexed by task, independent of policy.
            draw = rng.random(self.jobs)[tasks]
            quality = self.ability[worker, skill] * (0.85 + 0.15 * self.trust[worker])
            if self.cfg.scenario == "information":
                quality *= 0.8 + 0.2 * (1 - abs(self.belief[worker]))
            ok = draw < quality
            done = tasks[ok]
            self.members[done, prev[ok]] = worker[ok]
            self.evidence[done] += self.belief[worker[ok]]
            self.stage[done] += 1
            self.completed += int(np.count_nonzero(self.stage[done] == 4))
            self.energy[worker] -= cost
            self.spent += cost * len(worker)
            self.work += len(worker)
            self.contribution[worker] += ok.astype(np.int32)
            self.trust[worker] = 0.84 * self.trust[worker] + 0.16 * ok
            self.mood[worker] = 0.6 * self.mood[worker] + 0.4 * (2 * ok.astype(float) - 1)
            self.ability[worker, skill] += 0.015 * (1 - self.ability[worker, skill]) * ok
            self.memory[worker, self.contribution[worker] % 4] = self.tick // 10 * self.jobs + tasks
            self.last[worker] = self.tick
            if self.cfg.strategy in ("local", "hybrid"):
                accepted = move & ok
                src, dst = old[accepted], worker[accepted]
                # The higher-contributing partner leads. Membership can migrate.
                lead = np.where(self.contribution[src] >= self.contribution[dst], self.team[src], self.team[dst])
                self.stable += int(np.count_nonzero(self.team[src] == self.team[dst]))
                self.joins += int(np.count_nonzero(self.team[dst] != lead) + np.count_nonzero(self.team[src] != lead))
                self.team[src] = lead
                self.team[dst] = lead
                # Introductions from successful partners create new long-range edges.
                if allow_introductions:
                    friend = self.contacts[src, 6]
                    valid = (friend != dst) & ~(self.contacts[dst] == friend[:, None]).any(axis=1)
                    self.contacts[dst[valid], 7] = friend[valid]
                    self.links += int(valid.sum())
                    if valid.any():
                        self._graph()
            elif self.cfg.strategy == "fixed":
                self.team = self.fixed[:, 0].copy()
            records = np.column_stack(
                (self.tick // 10 * self.jobs + tasks, old, worker, skill, self.stage[tasks], ok.astype(int))
            )
        self.tick += 1
        if int(self.energy.sum()) + self.spent != self.initial + self.recharged or np.any(self.energy < 0):
            raise RuntimeError("resource accounting failed")
        if self.completed > self.created:
            raise RuntimeError("duplicate completion")
        sizes = np.bincount(self.team, minlength=self.n)
        frame = dict(
            step=self.tick,
            created=self.created,
            completed=self.completed,
            spent=self.spent,
            handoffs=self.handoffs,
            rejections=self.rejections,
            teams=int((sizes > 1).sum()),
            largest=int(sizes.max()),
            joins=self.joins,
            splits=self.splits,
            new_links=self.links,
            active=int(self.active.sum()),
            attempts=self.work,
            policy=self.policy,
            pending=int((self.stage < 4).sum()),
            stability=round(self.stable / max(1, self.handoffs), 5),
            groups=np.bincount(self.community, weights=self.active).astype(int)[:64].tolist(),
            sample=records[:12].tolist(),
            opinion=round(float(self.belief.mean()), 6),
        )
        return frame, records

    def fingerprint(self):
        h = hashlib.sha256()
        for name, value in sorted(vars(self).items()):
            if isinstance(value, np.ndarray):
                h.update(name.encode())
                h.update(value.tobytes())
        h.update(str((self.tick, self.work, self.spent, self.completed, self.handoffs)).encode())
        return h.hexdigest()
