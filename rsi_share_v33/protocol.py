"""Finite-wave, text-only RSIAgent protocol; PLAN is frozen before admission."""
import copy
import hashlib
import json
import math
from pathlib import Path
import re
import tomllib
from rsi_share_v17 import protocol as inherited
from model_providers_v2.profile import load_profile

HERE=Path(__file__).resolve().parent
ROOT=HERE.parent
BASE=Path('/Volumes/Apple/ResearchRuntime/terminal-bench-v1')
CORE='shared_nrp_v1_49'
RUNNER='rsi_share_v33'
PROFILE_PATH=ROOT/'model_providers_v1/providers/gpt-6-luna-cpa-textual-v24.toml'
PROFILE=load_profile(PROFILE_PATH)
ARMS=('sync','on_finish','live')
VISIBLE=dict(sync=False,on_finish=True,live=True)
NOTES_VISIBLE=dict(sync=False,on_finish=False,live=True)
DELIVERS=dict(sync=None,on_finish='commit',live='every')
MAX_PARALLEL=2
MAX_WAVE_PROJECTS=3
PRACTICE_TURNS=30
PRACTICE_WALL_SECONDS=2700
PUSH_ATTEMPTS=3
NOTE_TEXT_CAP=600
NOTES_CAP=1200
MEMORY_BLOCK_CAP=1200
NOTE_DIR='team_notes'
INPUT_CAP=PROFILE.input_hard_cap
OUTPUT_CAP=PROFILE.output_cap
VERIFIER_PROFILE=HERE/'profiles/verifier.yaml'
ROLE_KIND=dict(inherited.ROLE_KIND)
ROLE_ALIAS='rsi/'
FRAMEWORK_FOLDING=False
TARGET_INPUTS=()
TASK=None
TASK_DIR=None
IMAGE=None
TASK_AGENT_LIMIT=CAP_SECONDS=900
SHARE_INSTRUCTION=('TEXTUAL EXPERIENCE ONLY. You may write short incremental notes using a leading shell line: '
 'share fact|tried|idea "condition: ...; observation: ...; next: ...". '
 'fact means a directly observed tool result; tried means an attempted action and its observed outcome; '
 'idea is explicitly unverified. Write only new information useful for another project, at most 600 characters. '
 'Do not repeat earlier notes, narrate routine progress, or write without a new observation. '
 'Do not create reusable tools, packages, or callable skills for sharing. Ordinary task implementation is allowed. '
 'Notes may be unverified; distinguish evidence from guesses. Never include hidden grading material. '
 'Memory is at /home/user/.memory; choose whether and what to read based on relevance.')
SHARE_REMINDER=('[SHARE] Only if you have a NEW useful observation, optionally write one short '
 'share fact|tried|idea line using condition/observation/next. Otherwise continue your work; no note is required.')
MEMORY_INSTRUCTION=('Maintain the original textual memory tree. Preserve only incremental, transferable findings '
 'and necessary qualifications. Separate observations, failed attempts and unverified guesses. '
 'Avoid duplicate entries and routine narration. Do not generate a tool, skill, package, or callable artifact. '
 'Keep each new or updated experience file concise; preserve necessary evidence and applicability limits.')


def _int(value,name,low=1,high=None):
    if type(value) is not int or value<low or (high is not None and value>high):
        raise ValueError('Invalid '+name)
    return value


def validate_plan(plan, *, public_files=True):
    if plan.get('schema')!='rsi-textual-continuous-six/1' or plan.get('status')!='ready':
        raise ValueError('A ready frozen v24 plan is required')
    if plan.get('arms')!=list(ARMS) or plan.get('waves')!=2 or plan.get('projects_per_wave')!=3:
        raise ValueError('Exactly two finite waves and sync/on_finish/live are required')
    if plan.get('actor_parallel')!=2 or plan.get('exam_parallel') not in (1,2):
        raise ValueError('Two actors plus one memory worker, at most four containers')
    _int(plan.get('exams_per_checkpoint'),'exams_per_checkpoint',1,1)
    _int(plan.get('empty_exams'),'empty_exams',1,1)
    if plan.get('empty_checkpoints')!=[2] or plan.get('empty_exams')!=1:
        raise ValueError('One empty-memory exam at terminal wave two only')
    if plan.get('checkpoints')!=[2] or plan.get('replay_unknown') is not False:
        raise ValueError('Terminal-only checkpoint and no unknown replay are required')
    limits=plan.get('limits',{})
    if set(limits)!={'budget_usd','max_requests','max_tokens','max_seconds'}:
        raise ValueError('Explicit complete cumulative limits required')
    if (type(limits['budget_usd']) not in (int,float) or not math.isfinite(limits['budget_usd'])
            or limits['budget_usd']<=0):raise ValueError('Invalid budget_usd')
    for name in ('max_requests','max_tokens','max_seconds'):_int(limits[name],name)
    _int(plan.get('admission_seconds'),'admission_seconds',1,limits['max_seconds'])
    _int(plan.get('cleanup_seconds'),'cleanup_seconds',1)
    for role in ('author','memory','practice'):
        if (plan.get(role+'_turns'),plan.get(role+'_seconds'))!=(30,2700):
            raise ValueError('Changed role safety ceiling')
    tasks=plan.get('tasks',[]);blocks=plan.get('blocks',[])
    if not tasks or not blocks:raise ValueError('Tasks and independent blocks must be locked')
    names=[]
    for task in tasks:
        name=task.get('task','')
        if not re.fullmatch(r'[a-z0-9][a-z0-9-]+',name) or name in names:raise ValueError('Bad or duplicate task')
        names.append(name)
        directory=Path(task['dir'])
        if not directory.is_absolute() or directory.is_symlink():raise ValueError('Absolute public task directory required')
        _int(task.get('agent_seconds'),'agent_seconds',1,1200)
        paths=task.get('target_inputs')
        if not isinstance(paths,list) or len(set(paths))!=len(paths):raise ValueError('Explicit null-task input paths required')
        for path in paths:
            from pathlib import PurePosixPath
            q=PurePosixPath(path)
            if not q.is_absolute() or '..' in q.parts or str(q) in ('/','/app','/home','/home/user'):
                raise ValueError('Unsafe target-input removal path')
        for key in ('instruction_sha256','metadata_sha256'):
            if not re.fullmatch(r'[0-9a-f]{64}',task.get(key,'')):raise ValueError('Public task hash required')
        if public_files:
            for filename,key in [('instruction.md','instruction_sha256'),('task.toml','metadata_sha256')]:
                f=directory/filename
                if f.is_symlink() or hashlib.sha256(f.read_bytes()).hexdigest()!=task[key]:
                    raise ValueError('Public task file changed')
            meta=tomllib.loads((directory/'task.toml').read_text())
            env=meta['environment']
            if (env['docker_image']!=task['image'] or env.get('memory')!='2G' or env.get('cpus',1)!=1
                    or meta['agent']['timeout_sec']!=task['agent_seconds']):raise ValueError('Task resource contract changed')
    ids=[]
    for block in blocks:
        _int(block.get('id'),'block.id')
        if block['id'] in ids:raise ValueError('Duplicate independent block')
        if block.get('task') not in names:raise ValueError('Each block must name its one task')
        ids.append(block['id']);_int(block.get('seed'),'block.seed')
        if sorted(block.get('arm_order',[]))!=sorted(ARMS):raise ValueError('Arm order must be a permutation')
    if plan.get('task_order')!=names:raise ValueError('Task order must match the frozen task list')
    if (plan.get('container_cap'),plan.get('total_actor_parallel'),plan.get('flows_parallel'),
            plan.get('memory_parallel'),plan.get('verifier_parallel'),plan.get('api_parallel'))!=(6,4,2,1,1,4):
        raise ValueError('Six guest role caps and four API calls are required')
    cohorts=plan.get('cohorts')
    if not isinstance(cohorts,list) or len(cohorts)!=6 or len(blocks)!=12:
        raise ValueError('Exactly six two-block cohorts are required')
    by_id={b['id']:b for b in blocks};seen=[]
    for index,cohort in enumerate(cohorts,1):
        pair=cohort.get('block_ids');cid=cohort.get('cohort_id')
        if pair!=[2*index-1,2*index] or cid!=f'c{index:02d}':
            raise ValueError('Fixed consecutive block pairs are required')
        order=cohort.get('arm_order')
        if sorted(order or [])!=sorted(ARMS):raise ValueError('Cohort arm order is invalid')
        if {by_id[b]['task'] for b in pair}!=set(names):raise ValueError('Each cohort must contain both tasks')
        for bid in pair:
            if by_id[bid].get('cohort_id')!=cid or by_id[bid]['arm_order']!=order:
                raise ValueError('Both blocks must use the same cohort arm order')
        seen.extend(pair)
    if seen!=ids:raise ValueError('Block plan and cohort order differ')

    return copy.deepcopy(plan)


def load_plan():return validate_plan(json.loads((HERE/'PLAN.json').read_text()))


def bind_task(spec):
    global TASK,TASK_DIR,IMAGE,TARGET_INPUTS,TASK_AGENT_LIMIT,CAP_SECONDS
    TASK=spec['task'];TASK_DIR=Path(spec['dir']);IMAGE=spec['image']
    TARGET_INPUTS=tuple(spec['target_inputs']);TASK_AGENT_LIMIT=CAP_SECONDS=spec['agent_seconds']


def public_task():
    if TASK is None:raise RuntimeError('Task must be bound before starting a stream')
    meta=tomllib.loads((TASK_DIR/'task.toml').read_text())
    if meta['environment']['docker_image']!=IMAGE or meta['agent']['timeout_sec']!=CAP_SECONDS:
        raise RuntimeError('Bound public task changed')
    return dict(task=TASK,instruction=(TASK_DIR/'instruction.md').read_text(),image=IMAGE,metadata=meta,dir=TASK_DIR)


def role_config(role, *, memory_dir=''):
    cfg=inherited.role_config(role,memory_dir=memory_dir)
    cfg.history_keep_pairs=0;cfg.max_tokens=OUTPUT_CAP
    cfg.agentic_verifier_config=str(VERIFIER_PROFILE)
    cfg.system_extra=cfg.system_extra.replace('Model turn counts and cumulative cost/time do not terminate your work.',
                                             'The harness enforces finite per-project and total experimental limits.')
    if role=='memory':
        cfg.system_extra+='\n'+MEMORY_INSTRUCTION
        cfg.max_iters=30;cfg.wall_clock_secs=2700
    if role=='curriculum':
        cfg.max_iters=30;cfg.wall_clock_secs=2700
        cfg.system_extra+=('\nAuthor at most three substantive practice projects for this wave. '
          'Use ONLY the supplied public target instruction and the empty application environment. '
          'Do not inspect original target inputs, tests, answers, scores, prior target attempts or experiment results. '
          'Do not fabricate extra projects to fill a quota.')
    if role=='target':
        cfg.wall_clock_secs=CAP_SECONDS;cfg.verifier_evolve_route=False;cfg.verifier_failure_starts_evolution=False
    return cfg
