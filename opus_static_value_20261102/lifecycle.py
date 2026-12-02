"""One finite parallel phase: candidate completion is not a global drain barrier.

This successor does not modify the failed calibration or its frozen sources.
An ordinary sibling pending request may finish. Unknown/missing-usage outcomes
still stop the phase, and no score can be read until the final drain is proven.
"""
from concurrent.futures import ThreadPoolExecutor, as_completed
import sqlite3
import time

from rsiagent_return_v3.records import claim, event, utc

UNRESOLVED=('pending','unknown','known_missing_usage')


def unresolved(runtime):
    rows=[]
    if runtime.combined:
        for provider,path in runtime.combined.paths.items():
            with sqlite3.connect(path.resolve().as_uri()+'?mode=ro',uri=True) as db:
                rows.extend(dict(provider=provider,id=row[0],state=row[1]) for row in db.execute(
                    "SELECT id,state FROM calls WHERE run_id=? AND state IN ('pending','unknown','known_missing_usage')",
                    (runtime.run_id,)))
    return rows


def position_finished(runtime):
    rows=unresolved(runtime)
    failed=[row for row in rows if row['state']!='pending']
    event(runtime.root/'LIFECYCLE.jsonl','position_return_check',unresolved=rows,
          sibling_pending_allowed=not failed)
    if failed:raise RuntimeError('Unknown or missing usage retained; no replay')


def settle(runtime):
    """Join backend settlement, then independently check the durable ledgers."""
    event(runtime.root/'LIFECYCLE.jsonl','drain_started',unresolved=unresolved(runtime))
    until=min(runtime.deadline,time.time()+120)
    for backend in runtime.backends:
        remaining=max(0,until-time.time())
        if not backend.drain(budget=remaining):raise RuntimeError('Backend did not settle; no grading')
    rows=unresolved(runtime)
    claim(runtime.root/'DRAIN.json',dict(utc=utc(),passed=not rows,unresolved=rows))
    if rows:raise RuntimeError('Durable requests remain unresolved; no grading')


def run_phase(runtime,rows,actor,lock_public,grade,*,workers=3):
    """Callbacks bind actual Actor, public audit, and native grader boundaries.

    Caller owns VM/global locks. This function always closes its runtime. The
    final owner wrapper must separately stop the VM and verify released locks.
    """
    if not 1<=workers<=5:raise ValueError('Reserve the sixth container for a Verifier')
    outcomes={};error=None;cleanup_error=None;result=None
    def one(row):
        runtime.guard()
        outcome=actor(row)
        position_finished(runtime)
        return outcome
    try:
        with ThreadPoolExecutor(max_workers=workers) as pool:
            futures={pool.submit(one,row):row for row in rows}
            for future in as_completed(futures):
                row=futures[future]
                try:outcomes[row['id']]=future.result()
                except BaseException:
                    runtime.stop.set()
                    raise
        settle(runtime)
        lock=lock_public(outcomes)
        if lock.get('scores_read') is not False:raise RuntimeError('Public lock must precede scoring')
        event(runtime.root/'LIFECYCLE.jsonl','public_locked',positions=sorted(outcomes))
        scores={}
        for row in rows:
            if row.get('arm')=='source':continue
            runtime.guard()
            scores[row['id']]=grade(row,outcomes[row['id']])
            event(runtime.root/'LIFECYCLE.jsonl','graded',position=row['id'])
        result=dict(outcomes=outcomes,scores=scores)
    except BaseException as exc:
        error=exc
        claim(runtime.root/'FAILURE.json',dict(utc=utc(),type=type(exc).__name__,detail=str(exc),
            unresolved=unresolved(runtime),no_replay=True))
    finally:
        try:runtime.close()
        except BaseException as exc:cleanup_error=exc
        resources=runtime.resources.snapshot()
        claim(runtime.root/'CLEANUP.json',dict(utc=utc(),resources=resources,
            resource_cleanup_passed=not resources['leases'] and not resources['runs'],
            error=None if cleanup_error is None else str(cleanup_error)))
    if error:raise error
    if cleanup_error:raise cleanup_error
    return result
