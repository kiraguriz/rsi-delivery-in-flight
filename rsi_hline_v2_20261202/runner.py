"""Run or check one leg using the ladder's owner path and the screen's sending fixes."""
import argparse
import json
import errno
import shutil
import sqlite3
from pathlib import Path
import subprocess
import traceback
import time

from . import bind, budget, judgment, plan, records, screen, screen_clock, writer

c = bind()
from rsi_bline_v2_20261118 import haiku_unknown
from . import cleanup, muse_actor
from rsi_ladder_v2_20261110 import cell, fixes, runner as ladder
from rsi_ladder_v1_20261109 import technical, campaign, preflight as pilot_preflight, runner as base, runtime
from rsi_bline_v1_20261114 import preflight
import haiku_error_resend_v1_20261113 as haiku_resend
import pressure_stale_wait_v1_20261115 as stale_wait
import ledger_read_wait_v1_20261124 as ledger_wait
import task_limit_stall_v1_20261126 as limit_stall

PACKAGES = tuple(dict.fromkeys((*ladder.PACKAGES, ladder.__package__, 'muse_platform_v1_20261118', 'rsi_cline_v3_20261124',
                                'opus_transfer_hybrid_20261102', 'claude_platform_v1', 'claude_platform_v2',
                                'luna_auto_reply_v1_20261113',
                                haiku_resend.__name__, stale_wait.__name__, 'rsi_bline_v1_20261114',
                                'writer_concrete_v2_20261115', 'writer_concrete_v3_20261124',
                                'task_screen_bline_v2_20261118',
                                'task_screen_bline_v2b_20261119', 'rsi_bline_v2_20261118', 'haiku_unknown_ending_v1_20261113',
                                ledger_wait.__name__, limit_stall.__name__, c.HERE.name)))


def create_clients(output, **kwargs):
    paths = kwargs.get('ledger_paths') or budget.LEDGERS
    allowances = {provider: budget.provider_allowance(c.CELL_ID, c.LEG, provider, paths[provider])
            for provider in ('muse', 'haiku')}
    caps = {p: v for p, (_, v) in allowances.items()}
    for provider, cap in caps.items():
        if cap <= 0:
            budget.refusal(output, allowances[provider][0], provider, 'usd', 'Provider guard is used up')
            raise RuntimeError('Provider guard is used up')
    return muse_actor.clients(output, caps=caps, cash_levels={p: level for p, (level, _) in allowances.items()},
                              combined_cash_level=getattr(base.p, 'HLINE_CASH_LEVEL', 'process'), **kwargs)


def lock_path():
    return c.HERE / f'LOCK.{c.CELL_ID}.json'


def verify_package():
    budget.configured(c.CELL_ID)
    if base.p.read(lock_path()) != json.loads(json.dumps(c.lock())):
        raise RuntimeError('Cell lock differs from the protocol')
    def git(*args):
        return subprocess.check_output(['/usr/bin/git', '-C', str(base.p.ROOT), *args], text=True).strip()
    if c.CELL_ID in plan.TRIALS:
        records.committed(lock_path())
    else:
        stage = records.committed(plan.STAGE0)
        if stage.get('schema') != 'rsi-hline/2-screen-lock':
            raise ValueError('Expected the H-line screening protocol')
        from . import fetch
        row = next(r for r in stage['tasks'] if r['task'] == c.CELL['task'])
        fetch.verify_folder(c.SPEC['dir'], row['files'])
        key = 'screen' if c.CELL_ID.startswith('hs-') else c.CELL_ID
        check_binding(records.committed(c.HERE/f'AUTHORIZATION.{key}.json'))
        if c.CELL_ID.startswith('hs-'):
            step = screen.replay(screen.stage0.snapshot(stage), screen.history())
            if plan.SELECTION.exists() or not isinstance(step, screen.Step) or step.cell != c.CELL_ID:
                raise RuntimeError('Not the next screening group')
        else:
            records.committed(plan.SELECTION)
            records.committed(lock_path())
    # The driver publishes these between runs. Formal ending decisions must be committed before grading.
    transient = [f':(exclude){c.HERE.name}/{p}' for p in
                 ('results/hs-*/**', 'results/environment/**', 'LOCK.hs-*.json', 'results/h1-*/NOT_STARTED.json', 'results/h1-*/UNIT_END.json')]
    if git('status', '--porcelain', '--', *PACKAGES, *transient):
        raise RuntimeError('The run packages must be committed')
    check_room()
    return git('rev-parse', 'HEAD')


HOST_MIN_FREE = 100 * 2**30   # one mteb-retrieve screening group wrote about 59 GB of container snapshots


def host_disk_room(path=None, minimum=HOST_MIN_FREE):
    """The VM's disk image and every snapshot live on the host volume; its own free space is checked here,
    because the VM's Docker disk reports free space the host may no longer have."""
    path = Path(path or budget.OUT_ROOT)
    while not path.exists():
        path = path.parent
    free = shutil.disk_usage(path).free
    if free < minimum:
        raise RuntimeError(f'Host disk below {minimum / 2**30:.0f} GiB at {path}: {free / 2**30:.1f} GiB free')
    return free


def limit_screen_work(work, available):
    base.p.WORK_SECONDS = min(work, int(available))
    if base.p.WORK_SECONDS < work:
        base.p.HLINE_CLOCK_LEVEL = screen_clock.deadline_level()


def check_room():
    host_disk_room()
    start = time.time()
    state = ladder.state()
    # The ladder adds 1,800 s of admission allowance to every check. A resumed
    # one-group screen has already spent part of that allowance on preflight.
    if c.CELL_ID.startswith('h1-') or c.CELL_ID.startswith('hs-') and c.LEG > 1:
        if (state['next_block'] > c.BLOCKS_MAX or state['work_seconds'] < c.BLOCK_WORST_SECONDS
                or min(state['limits'].values()) <= 0):
            raise RuntimeError('Next block no longer fits the remaining cell limits')
    else:
        cell.check(state)
    # Earlier legs are already charged to the round. Only reserve what this leg may still use.
    hours = (state['work_seconds'] + base.p.CLEANUP_SECONDS) / 3600
    limits = state['limits']
    if c.CELL_ID in plan.TRIALS:
        base.p.LIMITS = budget.trial_limits(limits, hours, budget.round_use(trial=True), budget.round_use())
    elif c.CELL_ID.startswith('hs-'):
        usage = budget.round_use(screening=True)
        round_usage = budget.round_use()
        required = hours if c.LEG > 1 else None
        short = screen.shortfalls(c.CELL_ID, usage, hours=required)
        short += ['round.' + k for k in screen.shortfalls(c.CELL_ID, round_usage, budget.ROUND_CAPS, hours=required)]
        if short:
            raise RuntimeError('Screen limit: ' + ', '.join(short))
        remaining_hours, level = budget.screen_hours_left(usage, round_usage)
        deadline = screen_clock.bind_deadline(start + remaining_hours*3600, level)
        if deadline - start < hours*3600 - 1e-6:
            raise RuntimeError('Screen limit: hours')
        base.p.HLINE_CLOCK_LEVEL = 'group'
        limit_screen_work(state['work_seconds'], deadline - start - base.p.CLEANUP_SECONDS)
        cash = [('process', limits['budget_usd'])]
        for level, caps, used in (('screen', budget.SCREEN_CAPS, usage), ('round', budget.ROUND_CAPS, round_usage)):
            cash.append((level, sum(caps[k] - used[k] for k in ('muse_usd', 'haiku_usd'))))
        base.p.HLINE_CASH_LEVEL, available = min(cash, key=lambda pair: pair[1])
        base.p.LIMITS = dict(limits, budget_usd=available)
    else:
        short = budget.room(budget.round_use(), limits, hours, budget.haiku_left(c.CELL_ID, c.LEG),
                            budget.provider_left(c.CELL_ID, c.LEG, 'muse'))
        if short:
            raise RuntimeError('Insufficient round budget: ' + ', '.join(short))
    for provider, check_provider in (('haiku', haiku_room), ('muse', muse_room)):
        try:
            check_provider()
        except RuntimeError as exc:
            if c.CELL_ID.startswith('hs-'):
                raise RuntimeError(f'Screen limit: ledger_hard_cap.{provider}.usd') from exc
            raise


owner_admit_host = base.admit_host
owner_shell = base.shell


def save_admission_limit(reason):
    path = base.p.ADMISSION_ROOT/'SCREEN_LIMIT.json'
    if not path.exists():
        records.once(path, dict(reason=reason, epoch=time.time()))


def admit_host(root):
    if not c.CELL_ID.startswith('hs-'):
        return owner_admit_host(root)
    try:
        with screen_clock.measure(budget.OUT_ROOT, 'host admission ' + c.CELL_ID):
            result = owner_admit_host(root)
        room = screen_clock.timeout(base.p.WORK_SECONDS + base.p.CLEANUP_SECONDS) - base.p.CLEANUP_SECONDS
        if room < c.BLOCK_WORST_SECONDS + base.p.FINAL_MARGIN_SECONDS:
            raise screen_clock.Expired('hours after host admission')
        limit_screen_work(base.p.WORK_SECONDS, room)
        return result
    except screen_clock.Expired:
        save_admission_limit('Screen limit: hours during host admission')
        raise


def shell(root, name, args, timeout=180):
    return owner_shell(root, name, args, screen_clock.timeout(timeout))


base.admit_host, base.shell = admit_host, shell


locked_haiku_room = ladder.haiku_room


def haiku_room(limits=None, path=None):
    """The ladder's check that the Haiku ledger as a whole stays under HAIKU_CEILING_USD, with what this leg may
    still spend on Haiku (the cell's Haiku guard less its earlier legs), not the leg's whole budget_usd. The ladder's
    --check calls it with the leg's limits; they are not used."""
    return locked_haiku_room(dict(budget_usd=budget.haiku_left(c.CELL_ID, c.LEG, path)), path)


def muse_room(path=None):
    path = Path(path or budget.LEDGERS['muse'])
    with sqlite3.connect(path.as_uri() + '?mode=ro', uri=True) as db:
        held, = db.execute('SELECT COALESCE(SUM(COALESCE(estimated_usd,reserved_usd)),0) FROM calls').fetchone()
    if held + budget.provider_left(c.CELL_ID, c.LEG, 'muse', path) > budget.MUSE_CEILING_USD + 1e-9:
        raise RuntimeError('Insufficient room under the Muse $140 ledger ceiling')
    return held


def check():
    commit = verify_package()
    return dict(commit=commit, run_id=c.run_id(), cell_id=c.CELL_ID, leg=c.LEG, before=ladder.state(),
                run_output_exists=c.output().exists(), ledger=base.ledger_state(), leg_limits=base.p.LIMITS,
                leg_work_seconds=base.p.WORK_SECONDS, haiku_held_usd=haiku_room(), muse_held_usd=muse_room())


def complete(result):
    return result.get('next_block') == c.BLOCKS_MAX + 1 and not result.get('not_started')


ladder_run = ladder.run


def run(*args, **kwargs):
    """The ladder's block loop. When it raises, where it raised is kept beside FAILURE.json (FAILURE_TRACE.txt), which
    holds only the error's text: on 2026-11-19 a screen leg stopped on sqlite's 'database is locked' and the statement
    could not be told from its records. Nothing else changes; the error goes on to the owner path as before."""
    try:
        ctx = args[0]
        for leg in range(1, c.LEG):
            ctx.unknown.extend(p.parent.name for p in c.output(leg).glob('positions/*/INTERRUPTED_UNKNOWN.json'))
        if len(ctx.unknown) > c.pilot.UNKNOWN_POSITIONS_MAX:
            raise RuntimeError('Too many positions ended with an unknown request')
        result = ladder_run(*args, **kwargs)
        if result.get('not_started'):
            budget.refusal(ctx.runtime.root/'transport', ctx.runtime.deadline_level, 'combined', 'clock',
                           'next block did not fit remaining clock')
        return result
    except BaseException as exc:
        if isinstance(exc, OSError) and exc.errno == errno.ENOSPC:
            from . import images
            images.record_host_enospc(base.p.OUTPUT, exc, 'run')
        try:
            (base.p.OUTPUT / 'FAILURE_TRACE.txt').write_text(traceback.format_exc())
        except OSError:
            pass
        raise


def check_binding(auth):
    if c.CELL_ID.startswith('hs-'):
        records.check_binding(auth, 'screen', plan.STAGE0)
    elif c.CELL_ID not in plan.TRIALS:
        records.check_binding(auth, c.CELL_ID, lock_path(), dict(c.CELL_LIMITS, work_seconds=c.CELL_WORK_SECONDS))


def validate_approval(auth, ledger):
    screening = c.CELL_ID.startswith('hs-')
    key = 'screen' if screening else c.CELL_ID
    if auth != records.committed(c.HERE / f'AUTHORIZATION.{key}.json'):
        raise ValueError('Approval differs from the committed authorization')
    check_binding(auth)
    if screening:
        if auth.get('cell_id') != 'screen' or auth.get('screen_caps') != budget.SCREEN_CAPS:
            raise ValueError('Screen approval does not cover these limits')
        auth = dict(auth, cell_id=c.CELL_ID, cell_limits=dict(c.CELL_LIMITS, work_seconds=c.CELL_WORK_SECONDS))
    from .drive import check_leg
    check_leg(c.CELL_ID, c.LEG)
    ladder.validate_approval(auth, ledger)
    # The owner calls this again under the shared machine lock. A different H-line
    # leg may have used round-wide capacity after the earlier read-only check.
    check_room()


pilot_sha = base.p.sha


def run_sha(path):
    # WORK_START in the shared owner always asks for the pilot lock's digest.
    return pilot_sha(lock_path() if path == base.p.HERE / 'LOCK.json' else path)


stale_wait.adopt()
ledger_wait.adopt()
limit_stall.adopt()
haiku_unknown.adopt()
from . import endings
endings.adopt()
runtime.Runtime = muse_actor.Runtime
technical.effort_gate = muse_actor.technical_gate
ladder.check = check
cleanup.adopt()
ladder.haiku_room = haiku_room
def preflight_run(runtime):
    from .stage0 import ContainerStartError, observe_container_start
    checking_pin = False
    try:
        if c.CELL_ID not in plan.TRIALS:
            from . import images
            checking_pin = True
            images.disk()
            pinned = records.read(images.directory(c.CELL['short'])/'IMAGE.json')
            images.pin(dict(c.CELL, image=pinned['ref']))
            checking_pin = False
        with observe_container_start(runtime):
            ids = preflight.run(runtime)
        if c.CELL_ID in plan.TRIALS:
            return ids
        from . import images
        checking_pin = True
        pinned = records.read(images.directory(c.CELL['short']) / 'IMAGE.json')
        images.check_pin(pinned)
        expected = pinned['id']
        if ids[c.CELL['task']] != expected:
            raise ValueError('Task image differs from the stage 0 receipt')
        return ids
    except Exception as exc:
        check = runtime.root / 'REVERSE_CHECK.json'
        kind = 'retryable' if isinstance(exc, ContainerStartError) else 'unknown'
        from .images import InfrastructureError
        storage_fault = isinstance(exc, OSError) and exc.errno == errno.ENOSPC
        if storage_fault:
            from . import images
            if images.record_host_enospc(runtime.root, exc, 'preflight'):
                kind = 'image_infrastructure'
        elif isinstance(exc, InfrastructureError) or (checking_pin and 'no space left on device' not in str(exc).lower()):
            kind = 'image_infrastructure'
        elif check.is_file():
            rewards = [v for row in records.read(check)['rows'] for v in row['rewards']]
            if 1 in rewards:
                kind = 'false_positive'
            elif any(isinstance(x, str) and x.startswith('failed:') for x in rewards):
                kind = 'retryable'
        records.once(runtime.root / 'PREFLIGHT_FAULT.json', dict(kind=kind, error=type(exc).__name__,
                     detail=str(exc)[:1000], steps=getattr(exc, '__notes__', [])))
        raise


pilot_preflight.run = preflight_run
runtime.create_clients = create_clients
base.verify_package, base.p.sha = verify_package, run_sha
base.validate_approval = validate_approval
ladder.complete = base.complete = complete
ladder.run = campaign.run = run
ladder.PACKAGES = base.PACKAGES = PACKAGES
fixes.FIXES = tuple(f for f in fixes.FIXES if f['package'] not in (fixes.UNSENT_RETRY, fixes.RESEND)) + c.CELL_FIXES
ladder_claim = ladder.claim


def claim_leg(path, value):
    if path.name == 'LEG.json':
        trial = c.CELL_ID in plan.TRIALS
        value = dict(value, schedule=c.SCHEDULE, drive_order=list(plan.TRIALS) if trial else plan.DRIVE_ORDER,
                     predictions=[] if trial else plan.PREDICTIONS, judgment='开发数据，只作描述' if trial else judgment.RULE,
                     block_worst_seconds=c.BLOCK_WORST_SECONDS)
    return ladder_claim(path, value)


ladder.claim = claim_leg

if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    command = parser.add_mutually_exclusive_group(required=True)
    command.add_argument('--check', action='store_true')
    command.add_argument('--authorization', type=Path)
    args = parser.parse_args()
    if args.check:
        print(json.dumps(ladder.check(), ensure_ascii=False, indent=2))
    else:
        try:
            status = base.main(args.authorization)
        except RuntimeError as exc:
            if c.CELL_ID.startswith('hs-') and str(exc).startswith('Screen limit:'):
                save_admission_limit(str(exc))
            raise
        root = budget.OUT_ROOT / c.run_id()
        from . import drive, releases
        if (root/'WORK_START.json').exists() and drive.ended(root, c.CELL_ID)['secured']:
            releases.after_leg(budget.LEDGERS['muse'], c.CELL_ID, c.LEG, root)
        raise SystemExit(status)
