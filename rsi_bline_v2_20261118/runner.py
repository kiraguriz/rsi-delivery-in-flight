"""Run or check one leg using the ladder's owner path and the screen's sending fixes."""
import argparse
import json
from pathlib import Path
import subprocess
import traceback

from . import bind, budget

c = bind()
from . import haiku_unknown
from rsi_ladder_v2_20261110 import cell, fixes, runner as ladder
from rsi_ladder_v1_20261109 import campaign, preflight as pilot_preflight, runner as base, runtime
from rsi_bline_v1_20261114 import preflight
import luna_incomplete_resend_v1_20261112 as cut_short
import luna_auto_reply_v1_20261113 as auto
import haiku_error_resend_v1_20261113 as haiku_resend
import pressure_stale_wait_v1_20261115 as stale_wait
from opus_transfer_hybrid_20261102 import transport as hybrid

PACKAGES = tuple(dict.fromkeys((*ladder.PACKAGES, ladder.__package__, cut_short.__name__, auto.__name__,
                                haiku_resend.__name__, stale_wait.__name__, 'rsi_bline_v1_20261114',
                                'writer_concrete_v2_20261115', 'task_screen_bline_v2_20261118',
                                'task_screen_bline_v2b_20261119', 'haiku_unknown_ending_v1_20261113', c.HERE.name)))


def create_clients(output, **kwargs):
    # The leg's Haiku client registers with what the cell's earlier legs left of its Haiku guard; the combined budget
    # (both providers) keeps the leg's whole budget_usd.
    cap = budget.haiku_left(c.CELL_ID, c.LEG)
    if cap <= 0:
        raise RuntimeError('The cell\'s Haiku guard is used up')
    real = hybrid.ClaudeClient

    def capped(**fields):
        return real(**dict(fields, budget_usd=min(fields['budget_usd'], cap)))
    hybrid.ClaudeClient = capped
    try:
        luna, haiku, combined = ladder.create_clients(output, **kwargs)
    finally:
        hybrid.ClaudeClient = real
    haiku_resend.adopt(haiku, Path(output) / 'HAIKU_ERROR_RESENDS.jsonl')
    cut_short.adopt(luna, Path(output) / 'LUNA_INCOMPLETE_RESENDS.jsonl')
    auto.adopt_client(luna)
    auto.adopt_backend(Path(output) / 'LUNA_WITHOUT_TOOL_CALL.jsonl')
    return luna, haiku, combined


def lock_path():
    return c.HERE / f'LOCK.{c.CELL_ID}.json'


def verify_package():
    budget.configured(c.CELL_ID)
    if base.p.read(lock_path()) != json.loads(json.dumps(c.lock())):
        raise RuntimeError('Cell lock differs from the protocol')
    def git(*args):
        return subprocess.check_output(['/usr/bin/git', '-C', str(base.p.ROOT), *args], text=True).strip()
    if git('status', '--porcelain', '--', *PACKAGES):
        raise RuntimeError('The run packages must be committed')
    state = cell.check(ladder.state())
    # Earlier legs are already charged to the round. Only reserve what this leg may still use.
    hours = (state['work_seconds'] + base.p.CLEANUP_SECONDS) / 3600
    short = budget.room(budget.round_use(), state['limits'], hours, budget.haiku_left(c.CELL_ID, c.LEG))
    if short:
        raise RuntimeError('Insufficient round budget: ' + ', '.join(short))
    haiku_room()
    return git('rev-parse', 'HEAD')


locked_haiku_room = ladder.haiku_room


def haiku_room(limits=None, path=None):
    """The ladder's check that the Haiku ledger as a whole stays under HAIKU_CEILING_USD, with what this leg may
    still spend on Haiku (the cell's Haiku guard less its earlier legs), not the leg's whole budget_usd. The ladder's
    --check calls it with the leg's limits; they are not used."""
    return locked_haiku_room(dict(budget_usd=budget.haiku_left(c.CELL_ID, c.LEG)), path)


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


pilot_sha = base.p.sha


def run_sha(path):
    # WORK_START in the shared owner always asks for the pilot lock's digest.
    return pilot_sha(lock_path() if path == base.p.HERE / 'LOCK.json' else path)


stale_wait.adopt()
haiku_unknown.adopt()
ladder.haiku_room = haiku_room
pilot_preflight.run = preflight.run
runtime.create_clients = create_clients
base.verify_package, base.p.sha = verify_package, run_sha
ladder.complete = base.complete = complete
ladder.run = campaign.run = run
ladder.PACKAGES = base.PACKAGES = PACKAGES
fixes.FIXES += (dict(date='2026-11-18', cells={c.CELL_ID: 1}, package=', '.join(
    (cut_short.__name__, auto.__name__, haiku_resend.__name__, stale_wait.__name__, c.HERE.name)),
    what='Screen sending and memory-pressure fixes, concrete writer, frozen formal arms and orders.'),
    dict(date='2026-11-19', cells={c.CELL_ID: 1}, package=c.HERE.name,
         what='Before the first request, after the external review: an unknown Haiku request ends only its attempt '
              '(haiku_unknown.py); the leg\'s Haiku client registers at the cell\'s own Haiku guard.'),
    dict(date='2026-11-19', cells={c.CELL_ID: 1}, package=c.HERE.name,
         what='Before the first request, after the second screen batch: when the block loop raises, the leg keeps '
              'where it raised (FAILURE_TRACE.txt). Records only; nothing is retried.'),)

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
