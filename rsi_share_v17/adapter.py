"""The pilot's entry under the sole shared manager (Opus route): shared_nrp_v1_20's opus_adapter dispatches here.

The manager alone owns the VM, the global lock, the registration, the stop control and the container leases (4
containers of 2 GiB). This process checks real containers with zero model requests (live_preflight.py), then runs
one block of pilot.py on them through the v7 transport (transport.py: the provider profile's 8 request lanes,
directly to the provider) and Codex's frozen Docker guest and native grader (rsiagent_return_v3).

v5: the approval names the block (protocol.BLOCKS) and, for a continuation, every earlier run of that block
(resume_from, the whole chain). Each arm attempt and each exam sends through its own lane of the one transport
(lanes.py), so an unknown request ends that lane only; a coordinator stop ends the run, and what it cut is
started again when the block continues.

v7 (SPEC.zh-CN.md F): the coordinator owns the VM lock, the registration, the stop control and the container leases;
model requests go directly to the provider profile's address through transport.py, not through the NRP broker, so no
SharedSender is opened. Since coordinator v1.20 (user: "在v1.20改呗……我们现在既然不用nrp就不要这个限制，但是你也保留一下")
the run is registered as model_route 'direct_provider' with the bound profile: its caps are checked against the
profile's limits, not NRP's 367,001 rule, and it holds no NRP slot or token. The private key is read from the profile's environment variable or
0600 file (model_providers_v2.load_key), never printed or recorded: once in preflight(), which the manager runs
before registration, so a missing key costs no run number; again when the run starts.
Round 3: the stop control's on_stop drains the transport at once, and every exit (a stop, an exception, the end)
drains it again before the containers close: each request in flight is cancelled by its response id, never sent
again, and booked (transport.Backend.drain; at most 120 s, inside the coordinator's 2,700 s grace).

v13: the formal runs are campaign runs (mode 'campaign', campaign.py): no block in the approval, the blocks run in
their pre-registered order; a continuation names every earlier run of the campaign (resume_from). The single-block
mode ('pilot') and the screening ('screen') stay as they were.
"""
import asyncio
import fcntl
import importlib
import json
import os
import re
import stat
from pathlib import Path

from model_providers_v2 import ProfileError, load_key
from rsiagent_return_v3.prepare import verify_files
from rsiagent_return_v3.records import claim, sha, utc
from . import protocol
from .protocol import INPUT_CAP, OUTPUT_CAP, PROFILE

HERE = Path(__file__).resolve().parent
CORE = 'shared_nrp_v1_20'
RUNNER = 'rsi_share_v17'
MODEL_ROUTE = 'direct_provider'      # coordinator v1.20: requests go from this process to the provider
RUN_ID = re.compile(r'opus-(?:rsi|scr|cpa)[0-9]{1,3}')   # v9: opus-scrN, a screening run; v16: opus-cpaN, a CPA run
BUDGET = dict(requests=None, input_tokens=None, output_tokens=None, wall_seconds=None)
CONTAINER_MEMORY_MB = 2048


def manifest():
    """What the freeze records and each run's preflight compares."""
    return dict(schema='rsi-share-run/3', runner=RUNNER, task=protocol.TASK, image=protocol.IMAGE,
                arms=list(protocol.ARMS), visible=protocol.VISIBLE,
                blocks={str(k): [list(order), seed] for k, (order, seed) in protocol.BLOCKS.items()},
                primary_blocks=protocol.PRIMARY_BLOCKS, min_blocks=protocol.MIN_BLOCKS,
                interim_block=protocol.INTERIM_BLOCK, max_wave_projects=protocol.MAX_WAVE_PROJECTS,
                max_parallel=protocol.MAX_PARALLEL, max_arm_attempts=protocol.MAX_ARM_ATTEMPTS,
                rerun_pause_seconds=list(protocol.RERUN_PAUSE_SECONDS), push_attempts=protocol.PUSH_ATTEMPTS,
                exams_per_arm=protocol.EXAMS_PER_ARM,
                empty_exams=protocol.EMPTY_EXAMS, exam_parallel=protocol.EXAM_PARALLEL,
                exam_attempts=protocol.EXAM_ATTEMPTS, target_inputs=list(protocol.TARGET_INPUTS),
                note_text_cap=protocol.NOTE_TEXT_CAP, notes_cap=protocol.NOTES_CAP,
                memory_block_cap=protocol.MEMORY_BLOCK_CAP, note_dir=protocol.NOTE_DIR,
                budget_mode='unbounded', budget=BUDGET, input_cap=INPUT_CAP, output_cap=OUTPUT_CAP,
                request_seconds=PROFILE.request_deadline_seconds, request_lanes=PROFILE.concurrency, container_limit=4,
                memory_mb_per_container=CONTAINER_MEMORY_MB, model=PROFILE.model,
                reasoning_effort=PROFILE.reasoning.get('reasoning', {}).get('effort'), provider=PROFILE.summary(),
                role_alias=protocol.ROLE_ALIAS, same_agent=protocol.SAME_AGENT,
                verifier_boundary='retained-actor-readonly-files-fixed-service-probes-v1',
                verifier_profile=protocol.VERIFIER_PROFILE.name,
                framework_folding=protocol.FRAMEWORK_FOLDING, model_route=MODEL_ROUTE,
                cap_seconds=protocol.CAP_SECONDS, campaign_new_block_seconds=protocol.CAMPAIGN_NEW_BLOCK_SECONDS,
                notes_visible=protocol.NOTES_VISIBLE, delivers=protocol.DELIVERS,
                questions=[list(q) for q in protocol.QUESTIONS], practice_turns=protocol.PRACTICE_TURNS,
                practice_wall_seconds=protocol.PRACTICE_WALL_SECONDS, runners=list(protocol.RUNNERS),
                cpa_block=protocol.CPA_BLOCK, cpa_budget=protocol.CPA_BUDGET, cpa_limits=protocol.CPA_LIMITS,
                cpa_reservation=list(protocol.cpa_reservation()),
                send_safety_identifier=protocol.SEND_SAFETY_IDENTIFIER,
                screen=dict(tasks={name: str(path) for name, path in protocol.SCREEN_TASKS.items()},
                            caps={name: protocol.screen_task(name)['cap'] for name in protocol.SCREEN_TASKS},
                            runs=protocol.SCREEN_RUNS, parallel=protocol.SCREEN_PARALLEL, seed=protocol.SCREEN_SEED,
                            attempts=protocol.SCREEN_ATTEMPTS))


def verify_inherited_lock():
    """The manager's global VM lock, inherited as SKILL_SHARING_LOCK_FD (the same check as Codex's entry)."""
    fd = int(os.environ['SKILL_SHARING_LOCK_FD'])
    lock = protocol.BASE / 'DUAL_APPROACH.lock'
    actual, expected = os.fstat(fd), os.stat(lock, follow_symlinks=False)
    if (not stat.S_ISREG(actual.st_mode) or not stat.S_ISREG(expected.st_mode)
            or (actual.st_dev, actual.st_ino) != (expected.st_dev, expected.st_ino)):
        raise RuntimeError('Wrong inherited global lock descriptor')
    with lock.open('a') as probe:
        try:
            fcntl.flock(probe, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            pass
        else:
            fcntl.flock(probe, fcntl.LOCK_UN)
            raise RuntimeError('Global lock was not already held')
    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)


def preflight(a):
    """Offline: the frozen pilot, no cumulative budget, the service envelope and the run identity."""
    frozen = json.loads((HERE / 'FREEZE.json').read_text())
    verify_files(frozen['files'])
    if any(a.get('files', {}).get(name) != digest for name, digest in frozen['files'].items()):
        raise RuntimeError('Approval omits a frozen pilot dependency')
    if frozen['protocol'] != manifest() or a.get('opus_runner') != RUNNER:
        raise RuntimeError('Pilot protocol changed after its freeze')
    if a.get('budget_mode') != 'unbounded' or a.get('budget') != BUDGET:
        raise RuntimeError('The pilot runs without cumulative budgets (PREREGISTRATION.zh-CN.md)')
    if (a.get('container_memory_mb'), a.get('input_cap'), a.get('output_cap')) != (CONTAINER_MEMORY_MB, INPUT_CAP,
                                                                                    OUTPUT_CAP):
        raise RuntimeError('Changed service/resource envelope')
    if not RUN_ID.fullmatch(a.get('run_id', '')) or Path(a.get('output', '')) != protocol.BASE / a['run_id']:
        raise RuntimeError('Run identity is not a pilot run of this freeze')
    if a.get('provider_profile') != dict(path=PROFILE.path, sha256=PROFILE.sha256) or \
            frozen['files'].get(PROFILE.path) != PROFILE.sha256:
        raise RuntimeError('The provider profile is not the frozen one')
    if a.get('model_route') != MODEL_ROUTE or a.get('direct_model_provider_allowed') is not True:
        raise RuntimeError('A v7 run is a direct_provider run with direct_model_provider_allowed (coordinator v1.20)')
    mode = a.get('mode', 'pilot')
    if mode == 'screen':                     # v9: the difficulty screening (screen.py), no block
        if a.get('screen_tasks') != list(protocol.SCREEN_TASKS) or 'block' in a or a.get('resume_from'):
            raise RuntimeError('A screening run names exactly the frozen screening tasks, no block, no resume')
    elif mode == 'campaign':                 # v13: the blocks in order (campaign.py)
        if 'block' in a or 'screen_tasks' in a:
            raise RuntimeError('A campaign run names no block: its blocks run in their pre-registered order')
    elif mode != 'pilot' or a.get('block') not in protocol.BLOCKS:
        raise RuntimeError('The approval names no pre-registered block')
    # v16: a CPA run is the one pre-registered CPA block, from its start, under its own limits in the shared ledger
    if mode != 'pilot' or a.get('block') != protocol.CPA_BLOCK or a.get('resume_from') or \
            a.get('cpa_limits') != protocol.CPA_LIMITS['block']:
        raise RuntimeError('A v16 run is the CPA block (protocol.CPA_BLOCK) from its start, with the block limits')
    room = cpa_room()
    if room < protocol.CPA_LIMITS['block']['usd']:
        raise RuntimeError(f'The shared CPA ledger has ${room:.4f} left, less than this run\'s limit')
    try:
        load_key(PROFILE)                       # availability only; the value is discarded, never printed
    except ProfileError as exc:
        raise RuntimeError('The provider key is not available; registration would waste a run number') from exc
    if mode == 'screen':
        return dict(passed=True, runner=RUNNER, mode=mode, tasks=list(protocol.SCREEN_TASKS),
                    frozen_files=len(frozen['files']), provider=PROFILE.name, model_calls=0, container_calls=0)
    if mode == 'campaign':
        return dict(passed=True, runner=RUNNER, mode=mode, resume_from=campaign_chain(a),
                    frozen_files=len(frozen['files']), provider=PROFILE.name, model_calls=0, container_calls=0)
    return dict(passed=True, runner=RUNNER, block=a['block'], resume_from=resume_chain(a),
                frozen_files=len(frozen['files']), provider=PROFILE.name, model_calls=0, container_calls=0)


def cpa_room():
    """What the shared CPA ledger has left under its ceiling (read only): every call's estimate, or its reservation
    while it is pending, unknown or without usage."""
    import sqlite3
    path = Path(protocol.CPA_BUDGET['ledger_file'])
    if not path.is_file():
        return protocol.CPA_BUDGET['ceiling_usd']
    db = sqlite3.connect(f'file:{path}?mode=ro', uri=True)
    try:
        used = db.execute('SELECT COALESCE(SUM(COALESCE(estimated_usd,reserved_usd)),0) FROM calls').fetchone()[0]
    finally:
        db.close()
    return protocol.CPA_BUDGET['ceiling_usd'] - used


def cpa_ledger(run_id, limits):
    """The shared CPA ledger with this run registered under its limits (a restart keeps the first deadline)."""
    from claude_platform_v1.accounting import Ledger
    ledger = Ledger(protocol.CPA_BUDGET['ledger_file'], protocol.CPA_BUDGET)
    ledger.register(run_id, protocol.CPA_LINE, limits['usd'], limits['requests'], limits['tokens'],
                    limits['seconds'], PROFILE.sha256)
    return ledger


def resume_runs(a):
    runs = a.get('resume_from') or []
    if not isinstance(runs, list) or not all(isinstance(r, str) and RUN_ID.fullmatch(r) for r in runs):
        raise RuntimeError('resume_from must list earlier pilot run ids')
    return runs


def resume_chain(a):
    """The earlier runs a continuation names: each an earlier v5 run of the same block, none twice, and the list
    closed under their own resume_from, so attempt numbers and ended exams are read from the whole chain."""
    runs = resume_runs(a)
    if len(set(runs)) != len(runs):
        raise RuntimeError('resume_from names a run twice')
    for run_id in runs:
        record = protocol.BASE / run_id / 'PILOT.json'
        pilot = json.loads(record.read_text()) if run_id != a['run_id'] and record.is_file() else {}
        if pilot.get('runner') not in protocol.RUNNERS or pilot.get('block') != a['block']:
            raise RuntimeError('resume_from names a run that is not an earlier run of this block')
        missing = sorted(set(pilot.get('resume_from_ids', [])) - set(runs))
        if missing:
            raise RuntimeError(f'resume_from must name the whole chain of this block; missing {missing}')
    return runs


def campaign_chain(a):
    """v13: the earlier runs a campaign continuation names: each an earlier campaign run of this runner, none twice,
    the list closed under their own resume_from (campaign.earlier reads every one of them)."""
    runs = resume_runs(a)
    if len(set(runs)) != len(runs):
        raise RuntimeError('resume_from names a run twice')
    for run_id in runs:
        record = protocol.BASE / run_id / 'CAMPAIGN.json'
        campaign = json.loads(record.read_text()) if run_id != a['run_id'] and record.is_file() else {}
        if campaign.get('runner') not in protocol.RUNNERS:
            raise RuntimeError('resume_from names a run that is not an earlier campaign run')
        missing = sorted(set(campaign.get('resume_from_ids', [])) - set(runs))
        if missing:
            raise RuntimeError(f'resume_from must name the whole campaign; missing {missing}')
    return runs


async def run(approval_path):
    a = json.loads(Path(approval_path).read_text())
    preflight(a)
    if (os.environ.get('SHARED_NRP_RUN_ID'), os.environ.get('SHARED_NRP_SESSION')) != (a['run_id'], a['session_id']):
        raise RuntimeError('Sole shared manager admission required')
    verify_inherited_lock()
    from .transport import Backend, estimator
    from . import campaign, lanes, live_preflight, pilot, screen, tb2
    resources = importlib.import_module(CORE + '.resources').Resources(a['resources_db'], a['session_id'])
    if any(r['route'] == 'codex' for r in resources.snapshot()['runs']):
        raise RuntimeError('A Codex run is registered; the pilot runs in its own window')
    output = Path(a['output'])
    Control = importlib.import_module(CORE + '.shutdown').StopControl
    control = Control(output, session_id=a['session_id'], run_id=a['run_id'])
    est = estimator()
    backend = Backend(PROFILE, est, output, key=load_key(PROFILE), guard=control.guard,
                      ledger=cpa_ledger(a['run_id'], a['cpa_limits']), ledger_run=a['run_id'])   # v16
    control.on_stop = backend.request_drain     # a stop cancels what is in flight at once (transport.drain)

    def stopping():
        """A coordinator stop, or v8's invalid_prompt breaker (transport.Breaker): either one stops the run the same
        way, so its stopped attempts and exams are not counted."""
        return control.poll() or backend.breaker.tripped.is_set()

    factory = tb2.PilotFactory(resources, a['run_id'], output, guard=control.guard)
    await control.start()
    control.ready(route='opus')
    claim(output / 'CAMPAIGN_CLAIM.json', dict(utc=utc(), run_id=a['run_id'], session=a['session_id'], runner=RUNNER))
    failed = False
    try:
        # Real containers are checked before any model request; a failure here costs no request.
        if a.get('mode') == 'screen':         # v9: the difficulty screening
            result = await asyncio.to_thread(screen.preflight, factory, output / 'environment_preflight')
            claim(output / 'ENVIRONMENT_PREFLIGHT.json', result)
            await asyncio.to_thread(screen.run, factory, output, grader=tb2.grade,
                                    make_lane=lanes.transport_lanes(backend), estimator=est, stopping=stopping)
        elif a.get('mode') == 'campaign':     # v13: the formal experiment, the blocks in order
            result = await asyncio.to_thread(live_preflight.validate, factory, output / 'environment_preflight')
            claim(output / 'ENVIRONMENT_PREFLIGHT.json', result)
            await asyncio.to_thread(campaign.run, output, run_id=a['run_id'], factory=factory,
                                    make_lane=lanes.transport_lanes(backend), estimator=est,
                                    resume=[protocol.BASE / r for r in campaign_chain(a)], stopping=stopping)
        else:
            result = await asyncio.to_thread(live_preflight.validate, factory, output / 'environment_preflight')
            claim(output / 'ENVIRONMENT_PREFLIGHT.json', result)
            await asyncio.to_thread(pilot.run, output, block=a['block'], factory=factory,
                                    make_lane=lanes.transport_lanes(backend), estimator=est,
                                    resume=[protocol.BASE / r for r in resume_runs(a)], stopping=stopping)
    except Exception as exc:
        failed = True
        record = dict(utc=utc(), stage='stopped_requires_review', error=type(exc).__name__, detail=str(exc))
        claim(output / 'STOP_RECORD.json', record)
        if not (output / 'REPORT.json').exists():
            claim(output / 'REPORT.json', record)
    finally:
        try:
            try:
                # On every exit (a stop, an exception, the end): cancel by id whatever is still in flight and wait
                # for its OUTCOME, at most transport.STOP_DRAIN_SECONDS, before the containers go.
                await asyncio.to_thread(backend.drain, 'coordinator stop' if control.poll() else
                                        'invalid_prompt breaker' if backend.breaker.tripped.is_set() else
                                        'adapter exit')
            finally:
                if not (output / 'PUBLIC_LOCK.json').exists():
                    claim(output / 'PUBLIC_LOCK.json', dict(utc=utc(), run_id=a['run_id'], test_locks={
                        str(p.relative_to(output)): sha(p)
                        for p in sorted([*output.glob('phase3/*/PUBLIC_LOCK.json'),
                                         *output.glob('screen/*/PUBLIC_LOCK.json'),
                                         *output.glob('blocks/*/phase3/*/PUBLIC_LOCK.json')])}))
                await asyncio.to_thread(factory.close)
        finally:
            if control.poll():
                control.ack(public_locks=[output / 'PUBLIC_LOCK.json'], reports=[output / 'REPORT.json'],
                            drained=backend.capacity.count == 0, positions={},
                            score_policy='Native score only after each exam public lock; unknowns separate')
            await control.close()
    return 1 if failed else 0
