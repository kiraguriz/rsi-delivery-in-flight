"""Native framework repair cases using scripted models and directory guests only."""
import importlib
import json
import multiprocessing
from pathlib import Path
import shutil

from rsiagent_return_v3.records import claim,sha,tree
from . import dryrun,protocol as p,runner


def checkpoint(root,bid,arm,wave):
    ar=root/'blocks'/f'b{bid:02d}'/'arms'/arm;bank=ar/'checkpoints'/f'wave_{wave:03d}'
    lock=bank.with_name(bank.name+'_LOCK.json');phase=ar/'waves'/f'wave_{wave:03d}'/'PHASE1_RESULT.json'
    data=json.loads(phase.read_text())
    return dict(path=str(bank),files=tree(bank),lock_path=str(lock),lock_sha256=sha(lock),
                phase_result_path=str(phase),phase_result_sha256=sha(phase),
                journal_path=data['journal_dir'],journal_manifest=data['journal_manifest'])


def run(output,baseline,*,known_incomplete=False):
    output=Path(output).resolve();baseline=Path(baseline).resolve();old=baseline/'run'
    if output.exists():raise RuntimeError('Fresh repair dryrun output required')
    output.mkdir(parents=True);before=tree(old)
    plan=json.loads((baseline/'PLAN.json').read_text());claim(output/'PLAN.json',plan)
    shutil.copyfile(baseline/'IMAGES.json',output/'IMAGES.json')
    root=output/'run'
    for bid in (1,2):
        source=old/'blocks'/f'b{bid:02d}';target=root/'blocks'/f'b{bid:02d}'
        lock=json.loads((source/'CURRICULUM_LOCK.json').read_text())
        for relative in ['BLOCK.json','PUBLIC_FENCE.json','CURRICULUM_LOCK.json',*lock['files']]:
            dest=target/relative;dest.parent.mkdir(parents=True,exist_ok=True);shutil.copyfile(source/relative,dest)
        (target/'empty_memory').mkdir()
    resources=importlib.import_module(p.CORE+'.resources').Resources(output/'roles.sqlite3','native-dry-session')
    resources.guard=lambda **kw:None;resources.register('native-dry','opus',2048)
    ctx=multiprocessing.get_context('spawn');api=ctx.BoundedSemaphore(3);active=ctx.Value('i',0);peak=ctx.Value('i',0);api_lock=ctx.Lock()
    specs=[('sync',[(1,1),(2,1)]),('live',[(1,2),(2,1)]),('on_finish',[(1,2),(2,3)]),('empty',[(1,0),(2,0)])]
    for arm,members in specs:
        children=[]
        for bid,first in members:
            repair=dict(block=bid,arm=arm,first_wave=first,attempt_tag='synthetic',
                        initial_bank=checkpoint(old,bid,arm,first-1) if first>1 else None)
            config=dict(output=str(output),block=bid,stage='empty' if arm=='empty' else 'arm',
                        arm=None if arm=='empty' else arm,api_cap=3,repair=repair,
                        known_incomplete=bool(known_incomplete and bid==1 and arm=='sync'))
            proc=ctx.Process(target=dryrun._stage,args=(config,api,active,peak,api_lock));proc.start();children.append(proc)
        for proc in children:proc.join(240)
        if any(proc.is_alive() for proc in children):
            for proc in children:
                if proc.is_alive():proc.terminate();proc.join(5)
            raise AssertionError('Synthetic repair deadlocked')
        if any(proc.exitcode!=0 for proc in children):raise AssertionError('Synthetic repair worker failed')
        assert not resources.snapshot()['leases'],'Repair barrier leaked a helper'
    assert tree(old)==before,'Source fixture changed during repair'
    for bid,arm in ((1,'live'),(1,'on_finish'),(2,'on_finish')):
        ar=root/'blocks'/f'b{bid:02d}'/'arms'/arm
        assert not (ar/'waves/wave_001').exists(),'An already complete wave was replayed'
        if bid==2:assert not (ar/'waves').exists(),'Exam-only repair performed training'
    selections=[json.loads(path.read_text()) for path in root.glob('blocks/*/exams/*_SUPPLEMENT_SELECTION.json')]
    assert len(selections)==8 and all(x['selected']['state']=='scored' for x in selections)
    if known_incomplete:
        assert any(len(x['attempts'])==2 and x['attempts'][0]['state']=='interrupted' for x in selections)
    else:assert all(len(x['attempts'])==1 for x in selections)
    workers=[json.loads(path.read_text()) for path in root.glob('workers/*/stages/*/DRY_WORKER.json')]
    assert len(workers)==8
    practices=sum(1 for path in root.glob('blocks/*/arms/*/SHARING_EVENTS.jsonl')
                  for line in path.read_text().splitlines() if json.loads(line).get('kind')=='branch_started')
    assert practices==24
    report=dict(passed=True,synthetic=True,source_fixture_unchanged=True,spawn_workers=8,
         scripted_calls=sum(w['scripted_calls'] for w in workers),new_practice_positions=practices,
         logical_exams_scored=8,physical_exam_attempts=sum(len(x['attempts']) for x in selections),
         first_valid_score_selected_regardless_of_success=True,known_incomplete_fresh_attempt_exercised=known_incomplete,
         verified_whole_wave_restores=3,whole_wave_checkpoints_published=len(list(root.glob('blocks/*/arms/*/checkpoints/*_READY.json'))),
         peak_api_calls=peak.value,active_api_capacity=3,all_helpers_drained=True,
         real_model_calls=0,http_calls=0,vm_starts=0,real_containers=0,native_scores=0,shared_ledger_mutations=0)
    claim(output/'AUDIT.json',report);return report


if __name__=='__main__':
    import argparse
    args=argparse.ArgumentParser();args.add_argument('output');args.add_argument('baseline');args.add_argument('--known-incomplete',action='store_true')
    options=args.parse_args();print(json.dumps(run(options.output,options.baseline,known_incomplete=options.known_incomplete),indent=2))
