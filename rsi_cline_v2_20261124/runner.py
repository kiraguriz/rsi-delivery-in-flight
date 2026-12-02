"""Run or check one leg using the ladder's owner path and the screen's sending fixes."""
import argparse
import json
from pathlib import Path
import subprocess
import traceback

from . import bind, budget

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
from opus_transfer_hybrid_20261102 import transport as hybrid

PACKAGES = tuple(dict.fromkeys((*ladder.PACKAGES, ladder.__package__, cut_short.__name__, auto.__name__,
                                haiku_resend.__name__, stale_wait.__name__, 'rsi_bline_v1_20261114',
                                'writer_concrete_v2_20261115', 'task_screen_bline_v2_20261118',
                                'task_screen_bline_v2b_20261119', 'rsi_bline_v2_20261118', 'haiku_unknown_ending_v1_20261113',
                                ledger_wait.__name__, c.HERE.name)))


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
    return locked_haiku_room(dict(budget_usd=budget.haiku_left(c.CELL_ID, c.LEG)), path)


previous_before = cell.before


def before(leg=c.LEG, *, roots=None, ledgers=None):
    state = previous_before(leg, roots=roots, ledgers=ledgers)
    for earlier in state['earlier']:
        number = earlier['leg']
        root = c.output(number) if roots is None else Path(roots[number])
        for block in earlier['blocks']:
            if (root / 'blocks' / f'b{block:02d}' / 'BLOCK.json').is_file():
                continue
            record, groups = c.partial(root, block)
            for pair in c.pairs_of(record, groups):
                state['pairs'][pair].append(block)
    for blocks in state['pairs'].values():
        blocks.sort()
    return state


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
    # The owner calls this again under the shared machine lock. A different C-line
    # leg may have used round-wide capacity after the earlier read-only check.
    check_room()


pilot_sha = base.p.sha


def run_sha(path):
    # WORK_START in the shared owner always asks for the pilot lock's digest.
    return pilot_sha(lock_path() if path == base.p.HERE / 'LOCK.json' else path)


stale_wait.adopt()
ledger_wait.adopt()
haiku_unknown.adopt()
cleanup.adopt()
cell.before = before
ladder.haiku_room = haiku_room
pilot_preflight.run = preflight.run
runtime.create_clients = create_clients
base.verify_package, base.p.sha = verify_package, run_sha
base.validate_approval = validate_approval
ladder.complete = base.complete = complete
ladder.run = campaign.run = run
ladder.PACKAGES = base.PACKAGES = PACKAGES
fixes.FIXES += (dict(date='2026-11-23', cells={c.CELL_ID: 1}, package=c.HERE.name,
                     what='C-line stop-tool arms, schedule and verifier cleanup diagnostics.'),)
fixes.FIXES += (dict(date='2026-11-24', cells={c.CELL_ID: 1}, package=ledger_wait.__name__,
                     what='A sqlite connection opened without a wait of its own waits 60 seconds for a busy database '
                          'instead of five. Nothing is retried; no statement, ledger or attempt condition changes.',
                     why="rsi-cline1-c1-low-eig-1 (leg 1 of c1-low-eig) stopped in block 1 on 2026-11-24 at 02:13: the "
                         "read of the run's unsettled requests at the end of position b01-nw-a1 gave up on a busy "
                         "ledger after sqlite's default five seconds ('database is locked'); the ledger's writers wait "
                         "30. The position ended ungraded and the block's last two groups did not start. Block 1 "
                         "stays as it is. No score of the cell had been read."),)
EFFORT_NONE = dict(
    date='2026-11-24', package=c.HERE.name, cells={c.CELL_ID: 1},
    what='The Actor runs at reasoning effort none: in this cell\'s process "none" joins '
         'rsi_original_v1_20261109.protocol.EFFORTS (low to max), which the Luna client and the leg\'s effort gate '
         'check against. The writer stays at high and the Checker at Haiku high.',
    why='Batch 2 probes the tasks that were at the ceiling at low one effort lower (rsi_cline_design_v2_20261124). '
        'luna_effort_none_probe_v1_20261119 and the cell s3-none-ptcli of task_screen_bline_v2b_20261119 showed that '
        'the provider takes the effort, echoes it and calls tools.')
if c.CELL['effort'] == c.NEW_EFFORT:
    fixes.FIXES += (EFFORT_NONE,)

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
