"""Exactly three pairs; original live candidates are scored once before closing."""
from concurrent.futures import ThreadPoolExecutor,as_completed
import hashlib
import time
from pathlib import Path
from types import SimpleNamespace
from . import protocol as p
from opus_static_value_20261102.position import Positions
from opus_static_value_20261102.lifecycle import position_finished,settle,unresolved
from rsiagent_return_v3.records import claim,sha,utc
from rsi_share_v33 import tb2

def lock_pair(runtime,rows,positions):
    material=p.read(p.HERE/'MATERIAL.json');proof={}
    for row in rows:
        root=runtime.root/'positions'/row['id']
        public=p.read(root/'PUBLIC_LOCK.json')
        if public.get('scores_read') is not False:raise RuntimeError('Public lock must precede native score')
        entries=[__import__('json').loads(x) for x in (root/'DELIVERY.jsonl').read_text().splitlines()]
        wanted=[material['sha256']] if row['arm']=='M' else []
        if not entries or any(x['visible_note_hashes']!=wanted for x in entries):
            raise RuntimeError('Static assignment not delivered consistently')
        for name,h in public['public_artifacts'].items():
            if sha(root/'actor'/name)!=h:raise RuntimeError('Public file changed before score')
        proof[row['id']]=dict(public_lock_sha256=sha(root/'PUBLIC_LOCK.json'),
            delivery_sha256=sha(root/'DELIVERY.jsonl'),decisions_sha256=sha(root/'DECISIONS.jsonl'),
            candidate_archive_sha256=sha(root/'candidate/BEFORE_GRADING.json'),
            note_hashes=wanted,semantic_adoption_not_inferred=True)
    value=dict(utc=utc(),scores_read=False,positions=proof,unresolved=unresolved(runtime))
    claim(runtime.root/'pairs'/str(rows[0]['pair'])/'PUBLIC_LOCK.json',value)
    return value

def native_grade(runtime,row,positions):
    root=runtime.root/'positions'/row['id']
    pair=runtime.root/'pairs'/str(row['pair'])/'PUBLIC_LOCK.json'
    if p.read(pair)['scores_read'] is not False:raise RuntimeError('Score before pair lock')
    score=tb2.grade(positions.vms[row['id']],root/'grading',root/'PUBLIC_LOCK.json',p.task())
    reward=(score.get('rewards') or {}).get('reward')
    if type(reward) not in (int,float) or reward not in (0,1):raise RuntimeError('Missing original binary reward')
    claim(root/'RESULT.json',dict(row=row,utc=utc(),reward=reward,native_original_candidate=True,
        pair_public_lock_sha256=sha(pair),candidate_public_lock_sha256=sha(root/'PUBLIC_LOCK.json')))
    return reward

def run(runtime,*,actor=None,lock=lock_pair,grade=native_grade):
    actor=actor or Positions(runtime,{p.TASK:p.task()},{p.TASK:p.IMAGE},material=p.read(p.HERE/'MATERIAL.json'))
    completed=[]
    try:
        for number in (1,2,3):
            rows=[r for r in p.positions() if r['pair']==number]
            before=len(runtime.factories)
            try:
                with ThreadPoolExecutor(max_workers=2) as pool:
                    pending={pool.submit(actor,row):row for row in rows}
                    for future in as_completed(pending):
                        try:future.result();position_finished(runtime)
                        except BaseException:
                            runtime.stop.set()  # Stop admission before joining the sibling.
                            raise
                # A fresh append-only settlement receipt for each pair. Keep
                # the shared original run identity, budget and deadline.
                pair_scope=SimpleNamespace(root=runtime.root/'pairs'/str(number),run_id=runtime.run_id,
                    combined=runtime.combined,deadline=runtime.deadline,backends=runtime.backends)
                settle(pair_scope)
                if lock(runtime,rows,actor).get('scores_read') is not False:
                    raise RuntimeError('Pair audit already read scores')
                for row in rows:
                    runtime.guard();grade(runtime,row,actor);completed.append(row['id'])
            finally:
                for factory in reversed(runtime.factories[before:]):
                    live=list(getattr(factory,'active',{}).values()) or getattr(factory,'vms',[])
                    candidate=factory.output/'candidate/BEFORE_GRADING.json' if hasattr(factory,'output') else runtime.root/'positions'/factory.position/'candidate/BEFORE_GRADING.json'
                    if any(not vm.closed for vm in live) and not candidate.exists():
                        factory.preserve_scene=True
                        claim(runtime.root/'PRESERVED_SCENES'/candidate.parent.parent.name/'REASON.json',
                              dict(reason='Candidate archive failed; original VM/lease retained',native_score_not_replayed=True))
                    else:factory.close()
        return completed
    except BaseException:
        runtime.stop.set()
        raise
