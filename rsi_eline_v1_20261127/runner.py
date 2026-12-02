"""Run or check one leg using the ladder's owner path and the screen's sending fixes."""
import argparse
import json
from pathlib import Path
import subprocess
import traceback

from . import bind, budget, judgment, plan

c = bind()
from rsi_bline_v2_20261118 import haiku_unknown
from . import cleanup
from rsi_ladder_v2_20261110 import cell, fixes, runner as ladder
from rsi_ladder_v1_20261109 import campaign, preflight as pilot_preflight, runner as base, runtime
from rsi_bline_v1_20261114 import preflight
import luna_incomplete_resend_v1_20261112 as cut_short
import luna_auto_reply_v1_20261113 as auto
import haiku_error_resend_v1_20261113 as haiku_resend
import pressure_stale_wait_v1_20261115 as stale_wait
import ledger_read_wait_v1_20261124 as ledger_wait
import task_limit_stall_v1_20261126 as limit_stall
import unoffered_item_ending_v1_20261127 as unoffered
from opus_transfer_hybrid_20261102 import transport as hybrid

PACKAGES = tuple(dict.fromkeys((*ladder.PACKAGES, ladder.__package__, cut_short.__name__, auto.__name__,
                                haiku_resend.__name__, stale_wait.__name__, 'rsi_bline_v1_20261114',
                                'writer_concrete_v2_20261115', 'writer_concrete_v3_20261124',
                                'task_screen_bline_v2_20261118',
                                'task_screen_bline_v2b_20261119', 'rsi_bline_v2_20261118', 'haiku_unknown_ending_v1_20261113',
                                ledger_wait.__name__, limit_stall.__name__, unoffered.__name__, c.HERE.name)))


def create_clients(output, **kwargs):
    # The leg's Haiku client registers with what the cell's earlier legs left of its Haiku guard; the combined budget
    # (both providers) keeps the leg's whole budget_usd.
    cap = budget.haiku_left(c.CELL_ID, c.LEG, (kwargs.get('ledger_paths') or {}).get('haiku'))
    if cap <= 0:
        raise RuntimeError('The cell\'s Haiku guard is used up')
    real = hybrid.ClaudeClient

    def capped(**fields):
        client = real(**dict(fields, config=budget.HAIKU_CONFIG, budget_usd=min(fields['budget_usd'], cap)))
        # Keep the frozen profile/hash and the original atomic reservation transaction.
        client.ledger.budget = dict(client.ledger.budget, ceiling_usd=min(
            client.ledger.budget['ceiling_usd'], c.HAIKU_CEILING_USD))
        return client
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
    check_room()
    return git('rev-parse', 'HEAD')


def check_room():
    state = cell.check(ladder.state())
    # Earlier legs are already charged to the round. Only reserve what this leg may still use.
    hours = (state['work_seconds'] + base.p.CLEANUP_SECONDS) / 3600
    short = budget.room(budget.round_use(), state['limits'], hours, budget.haiku_left(c.CELL_ID, c.LEG))
    if short:
        raise RuntimeError('Insufficient round budget: ' + ', '.join(short))
    haiku_room()


locked_haiku_room = ladder.haiku_room


def haiku_room(limits=None, path=None):
    """The ladder's check that the Haiku ledger as a whole stays under HAIKU_CEILING_USD, with what this leg may
    still spend on Haiku (the cell's Haiku guard less its earlier legs), not the leg's whole budget_usd. The ladder's
    --check calls it with the leg's limits; they are not used."""
    return locked_haiku_room(dict(budget_usd=budget.haiku_left(c.CELL_ID, c.LEG, path)), path)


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
    ladder.validate_approval(auth, ledger)
    # The owner calls this again under the shared machine lock. A different E-line
    # leg may have used round-wide capacity after the earlier read-only check.
    check_room()


pilot_sha = base.p.sha


def run_sha(path):
    # WORK_START in the shared owner always asks for the pilot lock's digest.
    return pilot_sha(lock_path() if path == base.p.HERE / 'LOCK.json' else path)


stale_wait.adopt()
ledger_wait.adopt()
limit_stall.adopt()
unoffered.adopt()
haiku_unknown.adopt()
cleanup.adopt()
ladder.haiku_room = haiku_room
pilot_preflight.run = preflight.run
runtime.create_clients = create_clients
base.verify_package, base.p.sha = verify_package, run_sha
base.validate_approval = validate_approval
ladder.complete = base.complete = complete
ladder.run = campaign.run = run
ladder.PACKAGES = base.PACKAGES = PACKAGES
fixes.FIXES += c.CELL_FIXES
# Added after the round began (the locks are unchanged); e1-low-sched and e1-low-eig had ended, each in one leg,
# without it, and no reply of theirs carried such an item.
fixes.FIXES += (dict(date='2026-11-27', cells=dict.fromkeys(plan.DRIVE_ORDER, 2), package=unoffered.__name__,
                     what='A completed Luna reply that carries an output item of a type the run never offered (the '
                          'upstream attaches a hosted image_generation tool to every request, beside program, done and '
                          'stop) ends only the attempt that got it: a known ending (position_unoffered_item, '
                          'INTERRUPTED_KNOWN.json), graded as is like a known incomplete Luna reply, and its group and '
                          'block go on. The reply is not decoded, executed, carried into the next request or resent. '
                          'No request body, decoder, tool list, delivery, score or condition of any other attempt '
                          'changes.',
                     why='rsi-eline1-e1-low-chess-1 (leg 1 of e1-low-chess) stopped in block 5 on 2026-11-27: at '
                         '17:53:22Z the Actor of b05-sp-a1, 47 seconds into its attempt, got a reply (HTTP 200, '
                         'completed, usage booked) with an image_generation_call item and one program call. The strict '
                         'decoder raised ToolProtocolError (unexpected response output item type), which was not a '
                         'known ending, so the group started one more attempt (b05-sp-a5) and then none, the four in flight '
                         'ran to their ends and the leg ended at 18:19:21Z. Of the 6,997 Luna replies on record in the round until then it '
                         'was the only one with such an item. Block 5 is not whole and stays as it is: five attempts started, '
                         'four graded, b05-sp-a1 ended without a score, three not started, no note. No score of the round '
                         'had been read.'),)
ladder_claim = ladder.claim


def claim_leg(path, value):
    if path.name == 'LEG.json':
        value = dict(value, schedule=c.SCHEDULE, drive_order=plan.DRIVE_ORDER,
                     predictions=plan.PREDICTIONS, judgment=judgment.RULE, block_worst_seconds=c.BLOCK_WORST_SECONDS)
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
