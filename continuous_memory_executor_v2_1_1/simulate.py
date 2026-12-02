"""Discrete-event estimate of learning/evaluation wall time under admission policies.

Offline only. The policy is the same `AdmissionCore` the live scheduler would
use; time is simulated. Task traces come from campaign01 (tools/extract_traces.py):
for each simulated task, one real trace of the same task id is replayed:
container setup, every actor call (latency, prompt, completion) and the command
or harness time after it, then grading; memory arms also replay that source's
reflection and verification calls.

Assumptions (estimates, not measurements):
* request latency and command times do not change with our own concurrency;
* development (evaluation) tasks take `eval_scale` times the non-API time of a
  practice trace (calibrated to campaign01's observed evaluation throughput);
* the fixed-prompt arm F times like N, and the barrier arm W runs synchronous
  rounds of K tasks whose maintenance must finish before the next round.
"""
from __future__ import annotations

import heapq
import itertools
import json
import random
import statistics
from collections import defaultdict, deque
from dataclasses import asdict, dataclass

from .scheduler import AdmissionConfig, AdmissionCore

MEMORY_ARMS = {"S", "A-new", "A-live", "W"}


@dataclass(frozen=True)
class Scenario:
    name: str
    lanes: int = 1
    min_gap_s: float = 3.0
    reservation: str = "prompt_plus_cap"
    context_budget: int = 45_875
    external_reserved: int = 21_850
    workers_per_stream: int = 2
    concurrent_streams: int = 1
    env_slots: int = 0                  # 0: workers_per_stream * concurrent_streams
    eval_workers: int = 0               # 0: env slots
    arms: tuple = ("N", "S", "A-new", "A-live")
    barrier_arms: tuple = ()
    replicates: int = 3
    practice_per_stream: int = 12
    eval_per_stream: int = 12
    zero_evals: int = 18
    eval_scale: float = 1.0
    actor_cap: int = 8192
    maintenance_cap: int = 8192


class Engine:
    def __init__(self, sc: Scenario, traces: list[dict], seed: int):
        self.sc, self.t, self.queue, self.ids = sc, 0.0, [], itertools.count()
        self.rng = random.Random(seed)
        self.core = AdmissionCore(AdmissionConfig(
            lanes=sc.lanes, context_budget=sc.context_budget, reservation=sc.reservation,
            external_reserved=sc.external_reserved, min_gap_s=sc.min_gap_s))
        self.pending: dict = {}
        self.wake_at = None
        self.slots = sc.env_slots or sc.workers_per_stream * sc.concurrent_streams
        self.env_waiters: deque = deque()
        self.busy = 0.0
        self.waits: list = []
        self.by_task = defaultdict(list)
        for t in traces:
            self.by_task[t["task_id"]].append(t)
        self.all_traces = traces
        self.maint = [t["maintenance"] for t in traces if "maintenance" in t]

    # ---- event loop ----
    def at(self, when, fn):
        heapq.heappush(self.queue, (when, next(self.ids), fn))

    def run(self):
        while self.queue:
            self.t, _, fn = heapq.heappop(self.queue)
            fn()

    def spawn(self, gen, done=None):
        self.at(self.t, lambda: self._step(gen, done))

    def _step(self, gen, done):
        try:
            cmd = next(gen)
        except StopIteration:
            if done:
                done()
            return
        kind = cmd[0]
        if kind == "sleep":
            self.at(self.t + max(0.0, cmd[1]), lambda: self._step(gen, done))
        elif kind == "request":
            _, stream, role, prompt, cap, latency, completion = cmd
            wid = f"w{next(self.ids)}"
            self.core.submit(wid, stream, role, prompt, cap, self.t)
            self.pending[wid] = (gen, done, latency, completion, self.t)
            self._pump()
        elif kind == "call":
            cmd[1]()
            self.at(self.t, lambda: self._step(gen, done))
        elif kind == "env":
            if self.slots > 0:
                self.slots -= 1
                self.at(self.t, lambda: self._step(gen, done))
            else:
                self.env_waiters.append((gen, done))
        elif kind == "env_release":
            if self.env_waiters:
                g, d = self.env_waiters.popleft()
                self.at(self.t, lambda: self._step(g, d))
            else:
                self.slots += 1
            self.at(self.t, lambda: self._step(gen, done))

    def _pump(self):
        for wid in self.core.grant(self.t):
            gen, done, latency, completion, submitted = self.pending.pop(wid)
            self.waits.append(self.t - submitted)
            self.busy += latency

            def finish(wid=wid, gen=gen, done=done, completion=completion):
                self.core.release(wid, self.t, completion)
                self._pump()
                self._step(gen, done)
            self.at(self.t + latency, finish)
        wake = self.core.next_wakeup(self.t)
        if wake is not None and (self.wake_at is None or self.wake_at <= self.t or wake < self.wake_at):
            self.wake_at = wake
            self.at(wake, self._pump)

    # ---- processes ----
    def task(self, stream, trace, role, cap, scale, on_agent_end=None):
        yield ("env",)
        yield ("sleep", trace["setup"] * scale)
        yield ("sleep", trace["first_gap"] * scale)
        for call in trace["calls"]:
            yield ("request", stream, role, call["prompt"], cap, call["latency"], call["completion"])
            yield ("sleep", call["gap_after"] * scale)
        if on_agent_end:
            # As in the executor: maintenance starts at agent end, grading continues.
            yield ("call", on_agent_end)
        yield ("sleep", trace["after_agent"] * scale)
        yield ("env_release",)

    def maintenance(self, stream, m):
        cap = self.sc.maintenance_cap
        yield ("sleep", m["before_reflection"])
        r = m["reflection"]
        yield ("request", stream, "reflection", r["prompt"], cap, r["latency"], r["completion"])
        if "verification" in m:
            yield ("sleep", m["between"])
            v = m["verification"]
            yield ("request", stream, "verification", v["prompt"], cap, v["latency"], v["completion"])

    def pick(self, task_id):
        pool = self.by_task.get(task_id) or self.all_traces
        return self.rng.choice(pool)

    def maintenance_for(self, trace):
        return trace.get("maintenance") or self.rng.choice(self.maint)

    def stream(self, name, arm, task_ids, on_done):
        start = self.t
        K = self.sc.workers_per_stream
        traces = [self.pick(t) for t in task_ids]
        state = {"tasks": len(traces), "maint": 0}

        def finish_check():
            if state["tasks"] == 0 and state["maint"] == 0:
                on_done(name, arm, self.t - start)

        if arm in self.sc.barrier_arms:
            rounds = [traces[i:i + K] for i in range(0, len(traces), K)]

            def next_round():
                if not rounds:
                    on_done(name, arm, self.t - start)
                    return
                batch = rounds.pop(0)
                left = {"n": 2 * len(batch)}   # each task and its maintenance

                def one_done():
                    left["n"] -= 1
                    if left["n"] == 0:
                        next_round()
                for trace in batch:
                    def agent_end(trace=trace):
                        self.spawn(self.maintenance(name, self.maintenance_for(trace)), one_done)
                    self.spawn(self.task(name, trace, "actor", self.sc.actor_cap, 1.0, agent_end), one_done)
            next_round()
            return

        queue = deque(traces)

        def worker():
            if not queue:
                return
            trace = queue.popleft()

            def agent_end():
                if arm in MEMORY_ARMS:
                    state["maint"] += 1

                    def maint_done():
                        state["maint"] -= 1
                        finish_check()
                    self.spawn(self.maintenance(name, self.maintenance_for(trace)), maint_done)

            def task_done():
                state["tasks"] -= 1
                worker()
                finish_check()
            self.spawn(self.task(name, trace, "actor", self.sc.actor_cap, 1.0, agent_end), task_done)
        for _ in range(K):
            worker()


def simulate(sc: Scenario, traces: list[dict], practice_tasks: list[str], dev_tasks: list[str],
             seed: int = 0) -> dict:
    eng = Engine(sc, traces, seed)
    streams = [(f"r{r:02d}_{arm}", arm) for r in range(1, sc.replicates + 1) for arm in sc.arms]
    todo = deque(streams)
    walls = defaultdict(list)
    done = {"learning_end": None}

    def start_next():
        if todo:
            name, arm = todo.popleft()
            eng.stream(name, arm, practice_tasks[:sc.practice_per_stream], stream_done)

    def stream_done(name, arm, wall):
        walls[arm].append(wall)
        if not todo and sum(len(v) for v in walls.values()) == len(streams):
            done["learning_end"] = eng.t
            start_evaluation()
        else:
            start_next()

    def start_evaluation():
        jobs = deque()
        n_dev = len(dev_tasks)
        for i in range(len(streams) * sc.eval_per_stream + sc.zero_evals):
            jobs.append(dev_tasks[i % n_dev])
        workers = sc.eval_workers or sc.env_slots or sc.workers_per_stream * sc.concurrent_streams

        def eval_worker():
            if not jobs:
                return
            task_id = jobs.popleft()
            trace = eng.rng.choice(eng.all_traces)  # no dev traces in the log copy
            eng.spawn(eng.task("evaluation", trace, "evaluation", sc.actor_cap, sc.eval_scale), eval_worker)
        for _ in range(workers):
            eval_worker()

    for _ in range(sc.concurrent_streams):
        start_next()
    eng.run()
    learning = done["learning_end"]
    return {"learning_h": learning / 3600, "evaluation_h": (eng.t - learning) / 3600,
            "total_h": eng.t / 3600,
            "stream_min": {a: statistics.mean(v) / 60 for a, v in walls.items()},
            "mean_queue_wait_s": statistics.mean(eng.waits),
            "lane_busy_share": eng.busy / (eng.t * sc.lanes)}


def run(sc: Scenario, traces, practice_tasks, dev_tasks, seeds=range(5)) -> dict:
    results = [simulate(sc, traces, practice_tasks, dev_tasks, seed=s) for s in seeds]

    def agg(key):
        values = [r[key] for r in results]
        return {"mean": statistics.mean(values), "min": min(values), "max": max(values)}
    arms = sorted(results[0]["stream_min"])
    return {"scenario": asdict(sc), "seeds": len(results),
            "learning_h": agg("learning_h"), "evaluation_h": agg("evaluation_h"), "total_h": agg("total_h"),
            "stream_min": {a: statistics.mean(r["stream_min"][a] for r in results) for a in arms},
            "mean_queue_wait_s": statistics.mean(r["mean_queue_wait_s"] for r in results),
            "lane_busy_share": statistics.mean(r["lane_busy_share"] for r in results)}


def load_traces(path) -> list[dict]:
    return json.loads(open(path).read())["traces"]
