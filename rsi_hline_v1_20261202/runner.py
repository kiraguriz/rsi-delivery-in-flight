"""Run or check one leg using the ladder's owner path and the screen's sending fixes."""
import argparse
import json
import shutil
import sqlite3
from pathlib import Path
import subprocess
import traceback

from . import bind, budget, judgment, plan, records, screen, writer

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
    caps = {provider: budget.provider_left(c.CELL_ID, c.LEG, provider, paths[provider])
            for provider in ('muse', 'haiku')}
    if min(caps.values()) <= 0:
        raise RuntimeError('Provider guard is used up')
    return muse_actor.clients(output, caps=caps, **kwargs)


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
        if stage.get('schema') != 'rsi-hline/1-stage0':
            raise ValueError('Not a G-line stage 0 record')
        if c.CELL_ID.startswith('gs-'):
            step = screen.replay(stage, screen.history(), late=screen.late_environment())
            if plan.SELECTION.exists() or not isinstance(step, screen.Step) or step.cell != c.CELL_ID:
                raise RuntimeError('Not the next screening group')
        else:
            records.committed(plan.SELECTION)
            records.committed(lock_path())
    # The driver publishes these between runs. Formal ending decisions must be committed before grading.
    transient = [f':(exclude){c.HERE.name}/{p}' for p in
                 ('results/gs-*/**', 'LOCK.gs-*.json', 'results/g1-*/NOT_STARTED.json', 'results/g1-*/UNIT_END.json')]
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


def check_room():
    host_disk_room()
    state = ladder.state()
    # The ladder adds 1,800 s of admission allowance to every check. A resumed
    # one-group screen has already spent part of that allowance on preflight.
    if c.CELL_ID.startswith('gs-') and c.LEG > 1:
        if (state['started'] or state['work_seconds'] < c.BLOCK_WORST_SECONDS + base.p.FINAL_MARGIN_SECONDS
                or min(state['limits'].values()) <= 0):
            raise RuntimeError('Screen retry no longer fits the remaining cell limits')
    else:
        cell.check(state)
    # Earlier legs are already charged to the round. Only reserve what this leg may still use.
    hours = (state['work_seconds'] + base.p.CLEANUP_SECONDS) / 3600
    limits = state['limits']
    if c.CELL_ID in plan.TRIALS:
        base.p.LIMITS = budget.trial_limits(limits, hours, budget.round_use(trial=True), budget.round_use())
    elif c.CELL_ID.startswith('gs-'):
        usage = budget.round_use(screening=True)
        round_usage = budget.round_use()
        short = screen.shortfalls(c.CELL_ID, usage)
        short += ['round.' + k for k in screen.shortfalls(c.CELL_ID, round_usage, budget.ROUND_CAPS)]
        if short:
            raise RuntimeError('Screen limit: ' + ', '.join(short))
        remaining_hours = min(budget.SCREEN_CAPS['hours'] - usage['hours'],
                              budget.ROUND_CAPS['hours'] - round_usage['hours'])
        base.p.WORK_SECONDS = min(state['work_seconds'], int(remaining_hours * 3600) - base.p.CLEANUP_SECONDS)
        base.p.LIMITS = dict(limits, budget_usd=min(limits['budget_usd'], sum(
            budget.SCREEN_CAPS[k] - usage[k] for k in ('muse_usd', 'haiku_usd'))))
    else:
        short = budget.room(budget.round_use(), limits, hours, budget.haiku_left(c.CELL_ID, c.LEG),
                            budget.provider_left(c.CELL_ID, c.LEG, 'muse'))
        if short:
            raise RuntimeError('Insufficient round budget: ' + ', '.join(short))
    haiku_room()
    muse_room()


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
        return ladder_run(*args, **kwargs)
    except BaseException:
        try:
            (base.p.OUTPUT / 'FAILURE_TRACE.txt').write_text(traceback.format_exc())
        except OSError:
            pass
        raise


def validate_approval(auth, ledger):
    screening = c.CELL_ID.startswith('gs-')
    key = 'screen' if screening else c.CELL_ID
    if auth != records.committed(c.HERE / f'AUTHORIZATION.{key}.json'):
        raise ValueError('Approval differs from the committed authorization')
    if screening:
        if auth.get('cell_id') != 'screen' or auth.get('screen_caps') != budget.SCREEN_CAPS:
            raise ValueError('Screen approval does not cover these limits')
        auth = dict(auth, cell_id=c.CELL_ID, cell_limits=dict(c.CELL_LIMITS, work_seconds=c.CELL_WORK_SECONDS))
    from .drive import check_leg
    check_leg(c.CELL_ID, c.LEG)
    ladder.validate_approval(auth, ledger)
    # The owner calls this again under the shared machine lock. A different G-line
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
    try:
        with observe_container_start(runtime):
            ids = preflight.run(runtime)
        if c.CELL_ID in plan.TRIALS:
            return ids
        pulled = records.read(c.HERE / 'IMAGE_PULL.json')['images']
        expected = next(row['id'] for row in pulled if row['task'] == c.CELL['task'])
        if ids[c.CELL['task']] != expected:
            raise ValueError('Task image differs from the stage 0 receipt')
        return ids
    except Exception as exc:
        check = runtime.root / 'REVERSE_CHECK.json'
        kind = 'retryable' if isinstance(exc, ContainerStartError) else 'unknown'
        if check.is_file():
            rewards = [v for row in records.read(check)['rows'] for v in row['rewards']]
            if 1 in rewards:
                kind = 'false_positive'
            elif any(isinstance(x, str) and x.startswith('failed:') for x in rewards):
                kind = 'retryable'
        records.once(runtime.root / 'PREFLIGHT_FAULT.json', dict(kind=kind, error=type(exc).__name__))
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
        raise SystemExit(base.main(args.authorization))
