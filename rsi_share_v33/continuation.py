"""Fourth-source continuation after a known incomplete assessment reply."""
import json,hashlib,shutil,sqlite3,time
from pathlib import Path
from rsiagent_return_v3.records import claim,sha,utc
from . import protocol as p
MANIFEST=p.ROOT/'opus_six_unknown_recovery_20261102/CONTINUATION.json'
PRIOR_MANIFEST=p.ROOT/'opus_six_evidence_recovery_20261102/CONTINUATION.json'

def read(path):return json.loads(Path(path).read_text())
def plan_hash(plan):return hashlib.sha256(json.dumps(plan,sort_keys=True,separators=(',',':')).encode()).hexdigest()
def expected_skips(plan):
    out=[]
    for co in plan['cohorts'][:3]:
        for sid in ['curriculum']+['arm-'+a for a in co['arm_order']]+['empty']:
            bad=(co['cohort_id']=='c01' and sid=='empty') or (co['cohort_id']=='c02' and sid=='arm-sync')
            out.append(dict(cohort_id=co['cohort_id'],stage_id=sid,state='interrupted' if bad else 'complete'))
    return out+[dict(cohort_id='c04',stage_id=sid,state='interrupted' if sid in ('arm-live','arm-sync','empty') else 'complete') for sid in ('curriculum','arm-on_finish','arm-live','arm-sync','empty')]+[dict(cohort_id='c05',stage_id=sid,state='complete' if sid in ('curriculum','arm-sync') else 'interrupted') for sid in ('curriculum','arm-live','arm-sync','arm-on_finish')]

def verify_source(source):
    root=Path(source['output']).resolve()
    for name,digest in source['files'].items():
        f=Path(name)
        if f.is_symlink() or not f.resolve().is_relative_to(root) or sha(f)!=digest:raise RuntimeError('Retained public evidence changed: '+name)
    for name in source['absent']:
        f=Path(name)
        if not f.resolve().is_relative_to(root) or f.exists() or f.is_symlink():raise RuntimeError('Old unstarted/partial result appeared: '+name)

def expected_block_sources():
    return {str(b):('opus-six1' if b in (1,2) else 'opus-six3') for b in range(1,7)} | {'7':'opus-six5','8':'opus-six5'}
def expected_arm_sources():
    return {**{f'{b}/sync':'opus-six2' for b in (3,4)},**{f'{b}/{arm}':'opus-six3' for b in (7,8) for arm in ('on_finish','live')},**{f'{b}/sync':'opus-six4' for b in (7,8)},**{f'{b}/live':'opus-six6' for b in (9,10)},**{f'{b}/{arm}':'opus-six7' for b in (9,10) for arm in ('sync','on_finish')}}
def expected_retained_states():return {f'{b}/{arm}':('interrupted' if arm=='live' or (b==10 and arm=='on_finish') else 'complete') for b in (9,10) for arm in ('live','sync','on_finish')}
def retained_c04(plan):
    co=plan['cohorts'][3]
    return dict(cohort_id='c04',block_ids=[f'b{bid:02d}' for bid in co['block_ids']],arm_order=co['arm_order'],status='interrupted',barrier_ok=False,helpers_drained=True,elapsed_wall_seconds=None,interrupted_arm='live,sync,empty',remaining_stages_completed=False)

def make_manifest():
    plan=p.load_plan();prior=read(PRIOR_MANIFEST);latest=p.BASE/'opus-six7'
    if prior['plan_sha256']!=plan_hash(plan) or prior['profile_sha256']!=p.PROFILE.sha256 or prior['limits']!=plan['limits']:raise RuntimeError('Scientific/accounting identity changed')
    for source in prior['sources']:verify_source(source)
    status=read(p.BASE/'shared-nrp-v1_46/STATUS.json');close=read(latest/'CLOSEOUT.json')
    if (status.get('stage')!='closed' or not status.get('finished_utc') or status.get('cleanup_error') or status['containers']['leases'] or status['containers']['runs'] or close.get('tb2_stopped') is not True or close.get('manager_still_running') is not False):raise RuntimeError('Latest source not locally drained and stopped')
    if read(latest/'EXPERIMENT.json')['plan']!=plan or read(latest/'PUBLIC_LOCK.json').get('locked') is not True:raise RuntimeError('Source plan/finalization changed')
    paths=[latest/n for n in ('CAMPAIGN_CLAIM.json','MODEL_BUDGET_BOUND.json','CONTINUATION_BOUND.json','EXPERIMENT.json','PUBLIC_LOCK.json','REPORT.json','CLOSEOUT.json')]
    absent=[latest/'cohorts/c05/COHORT_RESULT.json',latest/'cohorts/c06',latest/'cohorts/c05/stages/empty']
    ack=latest/'COOPERATIVE_STOP_ACK.json';(paths if ack.exists() else absent).append(ack)
    for sid in ('arm-sync','arm-on_finish'):
        stage=latest/'cohorts/c05/stages'/sid;ok=sid=='arm-sync';marker=stage/('RESULT.json' if ok else 'INTERRUPTION.json');row=read(marker)
        if not row.get('helpers_drained') or (ok and not row.get('barrier_ok')) or row.get('pending_workers'):raise RuntimeError('Stage helpers not settled')
        paths.extend([stage/'START.json',marker])
        if not ok:absent.append(stage/'RESULT.json')
        for bid in (9,10):
            worker=latest/'workers'/f'b{bid:02d}'/'stages'/sid;exit=read(worker/'WORKER_EXIT.json');complete=ok or bid==9
            if not exit.get('transport_drained') or exit.get('status')!=('complete' if complete else 'failed'):raise RuntimeError('Source worker not locally settled')
            paths.extend(worker/n for n in ('START.json','PUBLIC_LOCK.json','WORKER_EXIT.json'));paths.append(worker/('RESULT.json' if complete else 'INTERRUPTION.json'))
    missing=[]
    for bid in (9,10):
        block=latest/'blocks'/f'b{bid:02d}';course=read(block/'CURRICULUM_LOCK.json')
        if course.get('training_started') is not False or not course.get('all_arms_same_courses'):raise RuntimeError('Curriculum not locked first')
        for rel,digest in course['files'].items():
            f=block/rel
            if not f.resolve().is_relative_to(block.resolve()) or sha(f)!=digest:raise RuntimeError('Retained curriculum changed')
            paths.append(f)
        for pattern in ('BLOCK.json','CURRICULUM_LOCK.json','PUBLIC_FENCE.json','SHARED_COST.json','arms/*/RETAINED_TERMINAL.json','arms/*/START.json','arms/*/RESULT.json','arms/*/SHARING_EVENTS.jsonl','arms/*/checkpoints/*_LOCK.json','arms/*/waves/*/PHASE1_RESULT.json','arms/*/waves/*/episodes/*/outcome.json','exams/*/START.json','exams/*/RESULT.json','exams/*/PUBLIC_LOCK.json','exams/*/INTERRUPTION.json'):paths.extend(block.glob(pattern))
        for lock in block.glob('arms/*/checkpoints/*_LOCK.json'):
            bank=lock.parent/lock.name.removesuffix('_LOCK.json')
            for rel,digest in read(lock)['files'].items():
                f=bank/rel
                if not f.resolve().is_relative_to(bank.resolve()) or sha(f)!=digest:raise RuntimeError('Retained terminal bank changed')
                paths.append(f)
        ar=block/'arms/on_finish';starts=[r for r in map(json.loads,(ar/'SHARING_EVENTS.jsonl').read_text().splitlines()) if r.get('kind')=='branch_started']
        for row in starts:
            f=ar/'waves'/f"wave_{row['wave_index']:03d}"/'episodes'/row['branch']/'outcome.json'
            if not f.exists():missing.append(dict(block=bid,arm='on_finish',wave=row['wave_index'],branch=row['branch']));absent.append(f)
        if bid==10:absent.extend([ar/'RESULT.json',block/'exams/b10-on_finish-w2-e1/START.json'])
        absent.append(block/'exams'/f'b{bid:02d}-empty-w2-e1/START.json')
    expected=[dict(block=10,arm='on_finish',wave=2,branch='ep001')]
    if missing!=expected:raise RuntimeError('Unexpected unresolved practice; no implicit replay')
    for pattern in ('transport/requests/*/CLIENT_RECEIPT.json','transport/requests/*/ROUTE.json','transport/lanes/*/requests/*/OUTCOME.json','transport/lanes/*/FAILURES.jsonl'):paths.extend(latest.glob(pattern))
    source=dict(run_id='opus-six7',output=str(latest),files={str(f):sha(f) for f in sorted(set(paths))},absent=list(map(str,absent)));verify_source(source)
    with sqlite3.connect(Path(p.PROFILE.raw['budget']['ledger_file']).as_uri()+'?mode=ro',uri=True) as db:
        db.row_factory=sqlite3.Row;unknown=[dict(r) for r in db.execute("SELECT * FROM calls WHERE state IN ('pending','unknown')")]
    if len(unknown)!=1 or unknown[0]['id']!='c795b8215e1f4662b19160de4fae62c7':raise RuntimeError('Unexpected unresolved request inventory')
    value=dict(schema='opus-stage-continuation/7',utc=utc(),sources=prior['sources']+[source],original_source_manifest=dict(path=str(PRIOR_MANIFEST),sha256=sha(PRIOR_MANIFEST)),
        successor_run_id='opus-six8',predecessor_run_id='opus-six7',model_budget_run_id='opus-six1',profile_sha256=p.PROFILE.sha256,limits=plan['limits'],plan_sha256=plan_hash(plan),
        original_clock=prior['original_clock'],original_model_deadline=prior['original_model_deadline'],skipped_stages=expected_skips(plan),materialize_blocks=[9,10],materialize_source='opus-six7',
        block_sources=expected_block_sources(),arm_sources=expected_arm_sources(),retained_arm_states=expected_retained_states(),cohort_sources=prior['cohort_sources'],retained_cohort_records=prior['retained_cohort_records'],
        incomplete_cohorts={'c01':'empty','c02':'sync','c04':'live,sync,empty','c05':'live,on_finish'},incomplete_blocks=[1,2,3,4,7,8,9,10],partial_arms=prior['partial_arms']+[dict(block=10,arm='on_finish',source_run_id='opus-six7')],
        shared_interruption_overheads=prior['shared_interruption_overheads'],permanent_interrupted_positions=prior['permanent_interrupted_positions'],permanent_interrupted_practice=prior['permanent_interrupted_practice'],
        permanent_unknown_practice=[dict(expected[0],request_id=unknown[0]['id'])],unknown_requests=unknown,retained_unknown_api_slots=1,api_active_capacity=3,remote_end_proven=False,
        score_values_read=False,new_samples=0,pressure_policy_changed=False,response_validation_relaxed=False)
    check_budget(value);claim(MANIFEST,value);return value

def load(binding=None,*,plan=None,now=None):
    path=Path((binding or {}).get('path',MANIFEST))
    if binding is not None and (path.resolve()!=MANIFEST.resolve() or sha(path)!=binding.get('sha256')):raise RuntimeError('Continuation binding changed')
    v=read(path);plan=plan or p.load_plan()
    if (v.get('schema')!='opus-stage-continuation/7' or v['plan_sha256']!=plan_hash(plan) or v['limits']!=plan['limits'] or v['profile_sha256']!=p.PROFILE.sha256 or v['model_budget_run_id']!='opus-six1'
        or v['successor_run_id']!='opus-six8' or v['skipped_stages']!=expected_skips(plan) or v['block_sources']!=expected_block_sources() or v['arm_sources']!=expected_arm_sources() or v['materialize_blocks']!=[9,10]
        or v['retained_arm_states']!=expected_retained_states() or v.get('materialize_source')!='opus-six7' or v.get('retained_cohort_records')!={'c04':retained_c04(plan)}
        or v['incomplete_blocks']!=[1,2,3,4,7,8,9,10] or v['incomplete_cohorts']!={'c01':'empty','c02':'sync','c04':'live,sync,empty','c05':'live,on_finish'}):raise RuntimeError('Changed continuation plan, identities or source selection')
    if len(v['sources'])!=7 or [s['output'] for s in v['sources']]!=[str(p.BASE/r) for r in ('opus-six1','opus-six2','opus-six3','opus-six4','opus-six5','opus-six6','opus-six7')]:raise RuntimeError('Wrong source lineage')
    if v.get('retained_unknown_api_slots')!=1 or v.get('api_active_capacity')!=3 or len(v.get('unknown_requests',[]))!=1:raise RuntimeError('Unknown request API reservation changed')
    prior=v['original_source_manifest']
    if Path(prior['path'])!=PRIOR_MANIFEST or sha(PRIOR_MANIFEST)!=prior['sha256']:raise RuntimeError('Prior manifest changed')
    for source in v['sources']:verify_source(source)
    old=read(PRIOR_MANIFEST)
    if v['original_clock']!=old['original_clock'] or v['original_model_deadline']!=old['original_model_deadline']:raise RuntimeError('Original clock refreshed')
    if (time.time() if now is None else now)>=v['original_clock']['work_deadline']:raise RuntimeError('Original work deadline reached')
    return v

def check_budget(value):
    ledger=Path(p.PROFILE.raw['budget']['ledger_file'])
    with sqlite3.connect(ledger.as_uri()+'?mode=ro',uri=True) as db:
        db.row_factory=sqlite3.Row;old=db.execute('SELECT * FROM runs WHERE id=?',('opus-six1',)).fetchone()
        if (not old or tuple(old)[1:5]!=('opus',*map(value['limits'].get,('budget_usd','max_requests','max_tokens'))) or old['deadline']!=value['original_model_deadline'] or old['profile_sha256']!=value['profile_sha256']):raise RuntimeError('Original CPA budget/deadline changed')
        current=[dict(r) for r in db.execute("SELECT * FROM calls WHERE state IN ('pending','unknown') ORDER BY id")]
    expected=sorted(value.get('unknown_requests',[]),key=lambda r:r['id'])
    if current!=expected or not 0<len(current)<4 or value.get('retained_unknown_api_slots')!=len(current) or value.get('api_active_capacity')!=4-len(current):raise RuntimeError('Unbound pending/unknown calls or missing API reservation')
    rates=p.PROFILE.prices['long']
    full_risk=(p.PROFILE.context_window*max(rates['input'],rates['cached_input'],rates['cache_write'] or 0)+p.PROFILE.output_cap*rates['output'])/p.PROFILE.prices['per_tokens']
    for row in current:
        receipt=json.loads(row['receipt'])
        if (row['state']!='unknown' or row['run_id']!='opus-six1' or row['actual_tokens'] is not None or row['estimated_usd'] is not None
            or row['reserved_tokens']!=p.PROFILE.context_window+p.PROFILE.output_cap or row['reserved_usd']!=receipt.get('reservation_usd') or abs(row['reserved_usd']-full_risk)>1e-12
            or receipt.get('provably_not_sent') is not False or receipt.get('retry_allowed') is not False or time.time()-row['created']<p.PROFILE.request_deadline_seconds):raise RuntimeError('Unknown request risk or local deadline evidence changed')
    return True

def bound(output):
    path=Path(output)/'CONTINUATION_BOUND.json';return load(read(path),now=0) if path.is_file() else None
def sources(output):
    v=bound(output);return [Path(output)]+[Path(s['output']) for s in v['sources']] if v else [Path(output)]
def named_source(value,run):return Path(next(s['output'] for s in value['sources'] if s['run_id']==run))
def block_root(output,bid,value=None):
    v=value;return (named_source(v,v['block_sources'][str(bid)]) if v and str(bid) in v['block_sources'] else Path(output))/'blocks'/f'b{bid:02d}'
def arm_root(output,bid,arm,value=None):
    key=f'{bid}/{arm}';return named_source(value,value['arm_sources'][key])/'blocks'/f'b{bid:02d}' if value and key in value['arm_sources'] else block_root(output,bid,value)
def retained_cohort(value,cid):return value['retained_cohort_records'][cid] if cid in value.get('retained_cohort_records',{}) else read(named_source(value,value['cohort_sources'][cid])/'cohorts'/cid/'COHORT_RESULT.json')

def install_retained(output,value):
    output=Path(output);source=named_source(value,value['materialize_source'])
    for bid in value['materialize_blocks']:
        old=source/'blocks'/f'b{bid:02d}';new=output/'blocks'/f'b{bid:02d}';new.mkdir(parents=True,exist_ok=False);course=read(old/'CURRICULUM_LOCK.json')
        for rel in ['BLOCK.json','PUBLIC_FENCE.json','CURRICULUM_LOCK.json','SHARED_COST.json',*course['files']]:
            src=old/rel;dst=new/rel
            if src.is_symlink() or not src.resolve().is_relative_to(old.resolve()):raise RuntimeError('Unsafe retained path')
            dst.parent.mkdir(parents=True,exist_ok=True);shutil.copyfile(src,dst)
            if sha(dst)!=next(s for s in value['sources'] if s['run_id']==value['materialize_source'])['files'][str(src)]:raise RuntimeError('Retained course copy mismatch')
        (new/'empty_memory').mkdir()
        for arm in p.ARMS:
            if f'{bid}/{arm}' not in value['retained_arm_states']:continue
            claim(new/'arms'/arm/'RETAINED_TERMINAL.json',dict(block=bid,arm=arm,state=value['retained_arm_states'][f'{bid}/{arm}'],source_output=str(named_source(value,value['arm_sources'][f'{bid}/{arm}'])),manifest_sha256=sha(MANIFEST),no_replay=True))
def retained_arm(block_root,arm):
    block_root=Path(block_root);marker=block_root/'arms'/arm/'RETAINED_TERMINAL.json'
    if not marker.is_file():return False
    v=bound(block_root.parent.parent)
    if not v:raise RuntimeError('Retained arm lacks bound manifest')
    row=read(marker);bid=int(block_root.name[1:]);key=f'{bid}/{arm}'
    if row.get('manifest_sha256')!=sha(MANIFEST) or row.get('state')!=v['retained_arm_states'].get(key) or bid not in v['materialize_blocks']:raise RuntimeError('Retained terminal marker changed')
    return True
