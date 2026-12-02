"""A leg of a version-3 cell: rsi_ladder_v2_20261110's runner, unchanged, reading this package's protocol (see __init__).

What differs from v2: the list of committed packages names v2's package too, whose code runs here; and the three fixes
of the xhigh trial run from the first request of every cell, not from a leg:
  a Luna reply the provider cuts short is sent again, at most twice (luna_incomplete_resend_v1_20261112); when the last
      one is cut short too, the original's part ends at its phase as a known interruption (original_incomplete_reply_v1_20261112)
  Luna may end a reply without a tool call, as the official Codex harness lets it (luna_auto_reply_v1_20261113)
  an unknown Haiku request inside one of the original's phases ends only the original's part (haiku_unknown_ending_v1_20261113)
And one fix of v3 itself, from leg 2 of v3-low-sched and from the first leg of every later cell (the user, 2026-11-13):
  a Haiku request the server answers with HTTP 500, 502, 503 or 529 is booked as failed and sent again, at most three
      times (haiku_error_resend_v1_20261113)
  the original's Verifier Agent reaching its wall ceiling inside a phase ends only the original's part
      (original_verifier_ceiling_v1_20261113)
And from leg 3 of v3-low-sched and the first leg of every later cell:
  the original's practice loop stopping at a failure of its container boundary (the memory push, the fresh VM, the
      snapshot replay, the candidate's integrity check) ends only the original's part (original_vm_boundary_v1_20261115)
Each is in every leg's LEG.json, among v2's fixes.

A cell on a task beside the scheduler (added 2026-11-15; protocol.py, tasks.py): its lock is LOCK.<cell>.json, and its
preflight is preflight.py (the B line's image and reverse checks, then the practice check with the task's own target
inputs). A scheduler cell is unchanged: LOCK.json and rsi_ladder_v1's preflight.
"""
import argparse
import json
from pathlib import Path
import subprocess

from . import protocol as c
from rsi_ladder_v2_20261110 import fixes, runner as v2
from rsi_ladder_v1_20261109 import protocol as p, runner as base
from rsi_ladder_v1_20261109 import preflight as pilot_preflight, runtime as pilot_runtime
import luna_incomplete_resend_v1_20261112 as cut_short
import original_incomplete_reply_v1_20261112 as incomplete
import luna_auto_reply_v1_20261113 as auto
import haiku_unknown_ending_v1_20261113 as haiku_unknown
import haiku_error_resend_v1_20261113 as haiku_resend
import original_verifier_ceiling_v1_20261113 as verifier_ceiling
import original_vm_boundary_v1_20261115 as vm_boundary
import pressure_stale_wait_v1_20261115 as stale_wait
import haiku_unknown_settle_v1_20261116 as haiku_settle
import original_role_budget_v1_20261116 as role_budget
import original_own_stops_v1_20261116 as own_stops
import original_own_stops_v2_20261116 as own_stops_v2

INCOMPLETE = dict(
    date='2026-11-12', package=cut_short.__name__ + ' and ' + incomplete.__name__, cells={c.CELL_ID: 1},
    what='A Luna reply the provider cut short (status incomplete, usage known) is sent again as the identical request, '
         'at most twice, in every role (the original\'s, exams, our attempts, the writer); the cut reply stays booked '
         'and is never decoded. When the last one is cut short too: in exams and our attempts the position ends as '
         'before; in the original\'s roles the original\'s part ends at its phase as a known interruption '
         '(position_incomplete), as the lock says, instead of stopping the leg. A reply unusable for another reason '
         'still stops the leg.',
    why='From the xhigh trial (rsi_ladder_xhigh_trial_v1_20261112, from its leg 2): rsi-ladder-xhigh-sched1 stopped in block 1 on 2026-11-12 at 16:59, in Phase 1: the memory role\'s '
        'reply ended incomplete (max_messages) and the shared client raises a known incomplete reply as a known ending '
        'only in exams and our attempts. Block 1 is not whole and stays as it is. No score of the trial had been read.')
AUTO = dict(
    date='2026-11-13', package=auto.__name__, cells={c.CELL_ID: 1},
    what='Every Luna request that offers tools carries tool_choice "auto" instead of "required", in every role and '
         'every group, as the official Codex harness sends it. A completed reply that calls no tool reaches the '
         'framework as a turn without an action (its visible text, or a fixed marker when the text is empty or holds '
         'an action, which is never run); the framework counts the turn and sends its own nudge for one action, and '
         'three such turns in a row are its own stall. A reply with a tool call goes through as before; a reply cut '
         'short is still sent again at most twice.',
    why='From the xhigh trial (from its leg 3): rsi-ladder-xhigh-sched2 ran block 2 to its end on 2026-11-12, but its original part ended in Phase 1: '
        'the memory step\'s reply was cut at 101 items five times (all reasoning, no tool call), three times in a row '
        'at ep007. Replaying the cut requests with tool_choice auto (luna_auto_tool_choice_probe_v1_20261113), 9 of 9 '
        'ended normally with the model\'s summary that the step was done; 16 of 16 ordinary turns still called a '
        'tool. The user, 2026-11-13: 好，改吧，改完跑第 3 块. The scores of blocks 1 and 2 were read on 2026-11-12, '
        'before this change; the change is to how requests are sent, the same for every part.')
HAIKU_UNKNOWN = dict(
    date='2026-11-13', package=haiku_unknown.__name__, cells={c.CELL_ID: 1},
    what='An unknown Haiku request inside one of the original\'s phases ends the original\'s part there, as the lock '
         'says, instead of stopping the leg. Nothing is resent; Haiku requests are never resent.',
    why='From the xhigh trial (from its leg 4): rsi-ladder-xhigh-sched3 stopped on 2026-11-13 at 03:53 in block 3\'s Phase 1: a count_tokens request of '
        'the Verifier got HTTP 503 and was booked unknown; the phase-ending rule recognised only unknown Luna requests. '
        'Block 3 stays as it is; on the user\'s word (重跑第三块) it is run again as block 4.')
HAIKU_RESEND = dict(
    date='2026-11-13', package=haiku_resend.__name__, cells={'v3-low-sched': 2},
    what='A Haiku request the server answers with HTTP 500, 502, 503 or 529 (an explicit error, no output of the model) '
         'is booked as failed at its reservation, its slot freed at once, and sent again after 10, 30 and 60 seconds, '
         'at most three times; every one is a line of transport/HAIKU_ERROR_RESENDS.jsonl. A request without an answer, '
         'a 504 or any other status stays unknown as before; a request whose last resend fails the same way ends unknown.',
    why='Haiku requests were never resent (AGENTS.md, 研究底线). In the xhigh trial a count_tokens request of the Verifier '
        'got HTTP 503 and stopped leg 3; under v3 such a loss ends the original\'s part, and two of them in eight blocks '
        'leave the primary comparison short of seven pairs. Claude asked the user: Haiku 的请求收到服务器明确回的 503、529 '
        '这类错误时，能不能重发？ The user, 2026-11-13: 能. v3-low-sched\'s leg 1 was paused at the end of block 1 for it; '
        'no score of the cell had been read.')
VERIFIER_CEILING = dict(
    date='2026-11-13', package=verifier_ceiling.__name__, cells={'v3-low-sched': 2},
    what='When the original\'s Verifier Agent reaches its wall ceiling inside a phase (the original reports '
         'PracticeInfrastructureError: Verifier Agent ended at emergency/infrastructure status safety_ceiling), the '
         'original\'s part ends there as a known interruption (verifier_wall_ceiling) and the block goes on. The '
         'original and its Verifier are not changed; nothing is retried.',
    why='rsi-ladder-low-sched11 (leg 1) stopped on 2026-11-13 at 18:24 in block 1\'s Phase 1: the Verifier Agent of '
        'practice project 9 reached its 900-second ceiling after 16 turns without a verdict, and the locked phase-ending '
        'rule did not count it, so the leg stopped and block 1\'s other parts never ran. First time in fourteen '
        'blocks with the original. No score of the cell had been read.')
VM_BOUNDARY = dict(
    date='2026-11-15', package=vm_boundary.__name__, cells={'v3-low-sched': 3},
    what='When the original\'s practice loop stops at a failure of its container boundary (it raises its own '
         'PracticeInfrastructureError for the memory push, the fresh VM, the snapshot replay or the candidate\'s '
         'integrity check, and reports status infra), the original\'s part ends there as a known interruption '
         '(vm_boundary) and the block goes on. The original is not changed; nothing is retried. An infra status for any '
         'other reason still stops the leg.',
    why='rsi-ladder-low-sched12 (leg 2) stopped on 2026-11-15 at 09:43 in block 8\'s Phase 2: the original could not '
        'push its memory into the practice container (canonical memory push failed), and the locked phase-ending rule '
        'did not count it, so the leg stopped and block 8\'s on_finish and live groups never ran. Memory on the machine '
        'was normal. Block 8 stays as it is; leg 3 runs block 9. No score of the cell had been read.')
V2_CLIENTS = v2.create_clients
V2_VERIFY = v2.verify_package

PRESSURE_STALE = dict(
    date='2026-11-15', package=stale_wait.__name__, cells={'v3-low-sched': 4, 'v3-max-sparql': 5},
    what='A container lease that finds the memory reading stale (older than 35 seconds) and still this session\'s waits '
         'a second and reads again, for at most 30 seconds; a fresh reading lets it go on. A reading that stays stale, a '
         'missing one, another session\'s, a hard stop or a long pause stop as before. Each wait is counted.',
    why='rsi-ladder-max-sparql4 (v3-max-sparql, leg 4) stopped on 2026-11-15 at 20:33: one memory frame came 35.1 seconds '
        'after the one before while the host was swapping after the morning\'s restart, a lease read it as stale, and '
        'the campaign started nothing new; block 2\'s on_finish group ended with six of its eight attempts. Block 2 '
        'stays as it is; leg 5 runs block 3. No score of the cell had been read. (v3-low-sched ended at leg 3 and never '
        'ran with it.)')

HAIKU_SETTLE = dict(
    date='2026-11-16', package=haiku_settle.__name__, cells={'v3-low-sched': 4, 'v3-max-sparql': 6},
    what='The unknown Haiku request that the phase-ending rule named when it ended one of the original\'s phases is '
         'settled with that phase, as an unknown Luna request of an ending position already is, and the block goes on. '
         'Any other unknown or unsettled request still stops the leg. Nothing is resent; the request stays unknown at '
         'its reservation.',
    why='rsi-ladder-max-sparql5 (v3-max-sparql, leg 5) stopped on 2026-11-16 at 03:06 in block 3\'s Phase 2: a request '
        'of the original\'s Curriculum Agent got HTTP 200 and the start of the stream, then nothing for fifteen minutes, '
        'and was booked unknown. haiku_unknown_ending_v1_20261113 ended the original\'s part there as the lock says, but '
        'the settle step after it lets only unknown Luna requests pass, so the leg stopped (Unknown or missing usage '
        'retained). Block 3 had run its other four groups; it stays as it is and leg 6 runs block 4. No score of the cell '
        'had been read. (v3-low-sched ended at leg 3 and never ran with it.)')
ROLE_BUDGET = dict(
    date='2026-11-16', package=role_budget.__name__, cells={'v3-low-sched': 4, 'v3-max-sparql': 7},
    what='When the original refuses to resume a practice role whose iterations or wall clock are spent (its own '
         'PracticeInfrastructureError "Phase-2 resume refused: practice Actor/Verifier remaining budget exhausted", '
         'reported as status infra), the original\'s part ends there as a known interruption (role_budget) and the '
         'block goes on. The original is not changed, no budget is raised, nothing is retried.',
    why='rsi-ladder-max-sparql6 (v3-max-sparql, leg 6) stopped on 2026-11-16 at 10:22 in block 4\'s Phase 2: the '
        'Verifier asked the Actor of practice project 2 for evidence a second time after the Actor had used its 900 '
        'seconds, the original refused to resume it, and the locked phase-ending rule did not count that, so block 4\'s '
        'live and on_finish groups never ran. Block 4 stays as it is; leg 7 runs block 5. No score of the cell had been '
        'read. (v3-low-sched ended at leg 3 and never ran with it.)')
OWN_STOPS = dict(
    date='2026-11-16', package=own_stops.__name__, cells={'v3-low-sched': 4, 'v3-max-sparql': 8},
    what='When the original stops its own practice by one of its own rules, the original\'s part ends there as a known '
         'interruption (original_stop) and the block goes on: a role\'s emergency ceiling (wall clock or iterations '
         'before the Agent\'s done, no handoff published), a bounded handoff\'s cumulative budget, the evidence '
         'step\'s budget check after setup and its refusal when the Verifier ended at its ceiling, three segments in a '
         'row without a Program or Look action, and a quarantine by its boundary audit. The original is not changed, no '
         'limit is raised, nothing is retried. Status infra for any other reason still stops the leg.',
    why='After leg 6 stopped on the original refusing to resume a spent Actor, the user asked for two more blocks and '
        'for the cell not to break again (2026-11-16: 再加两块吧，检查问题，别再坏了). A read of the original\'s '
        'practice code found these stops of the same kind that the phase-ending rule did not count; in block 4 the '
        'Actor of practice project 1 already reached its ceiling once (282 s, status safety_ceiling) and went on only '
        'because its handoff was published. None of them had stopped a leg yet. No score of the cell had been read. '
        '(v3-low-sched ended at leg 3 and never ran with it.)')
OWN_STOPS_V2 = dict(
    date='2026-11-16', package=own_stops_v2.__name__, cells={'v3-low-sched': 4, 'v3-max-sparql': 8},
    what='Three more stops the original makes by its own rules end the original\'s part as a known interruption '
         '(original_stop): its shape check on a practice project before capture (a nonempty ordinary tree, no symlinks '
         'or special files), a practice Verifier that ended without PASS or FAIL where the original takes no other '
         'ending, and an emergency status other than infra that the rules before do not count. Status infra, the '
         'container and transport steps and integrity checks still stop the leg.',
    why='Leg 7 stopped in block 5\'s Phase 2 at "owned project root is absent, empty, or unsafe": the practice Actor '
        'had unpacked Debian packages with dpkg-deb -x inside its project, which brings symlinks, and the original\'s '
        'evidence step raised on its shape check without the retry its other callers give. The first read for '
        'original_own_stops_v1 missed it; a second read of all 87 places where the original\'s practice code raises '
        'such an error found the other two. No score of the cell had been read.')


def create_clients(output, **kwargs):
    """v2's clients; the Luna one also sends a reply cut short again and no longer requires a tool call (a reply without
    one goes to the framework as a turn); the Haiku one sends a request again after an explicit error status, from the
    leg HAIKU_RESEND names for this cell (leg 1 for a cell it does not name)."""
    luna, haiku, combined = V2_CLIENTS(output, **kwargs)
    if c.LEG >= HAIKU_RESEND['cells'].get(c.CELL_ID, 1):
        haiku_resend.adopt(haiku, Path(output) / 'HAIKU_ERROR_RESENDS.jsonl')
    cut_short.adopt(luna, Path(output) / 'LUNA_INCOMPLETE_RESENDS.jsonl')
    auto.adopt_client(luna)
    auto.adopt_backend(Path(output) / 'LUNA_WITHOUT_TOOL_CALL.jsonl')
    return luna, haiku, combined


incomplete.adopt(p.LEDGERS['luna'])
haiku_unknown.adopt()
if c.LEG >= VERIFIER_CEILING['cells'].get(c.CELL_ID, 1):
    verifier_ceiling.adopt()
if c.LEG >= VM_BOUNDARY['cells'].get(c.CELL_ID, 1):
    vm_boundary.adopt()
STALE_WAIT = c.LEG >= PRESSURE_STALE['cells'].get(c.CELL_ID, 1)
if STALE_WAIT:
    stale_wait.adopt()
HAIKU_SETTLED = c.LEG >= HAIKU_SETTLE['cells'].get(c.CELL_ID, 1)
if HAIKU_SETTLED:
    haiku_settle.adopt()
ROLE_BUDGETED = c.LEG >= ROLE_BUDGET['cells'].get(c.CELL_ID, 1)
if ROLE_BUDGETED:
    role_budget.adopt()
OWN_STOPPED = c.LEG >= OWN_STOPS['cells'].get(c.CELL_ID, 1)
if OWN_STOPPED:
    own_stops.adopt()
OWN_STOPPED_V2 = c.LEG >= OWN_STOPS_V2['cells'].get(c.CELL_ID, 1)
if OWN_STOPPED_V2:
    own_stops_v2.adopt()
pilot_runtime.create_clients = create_clients                 # the pilot's runner imports it when it starts
fixes.FIXES = fixes.FIXES + (INCOMPLETE, AUTO, HAIKU_UNKNOWN, HAIKU_RESEND, VERIFIER_CEILING, VM_BOUNDARY, PRESSURE_STALE,
                              HAIKU_SETTLE, ROLE_BUDGET, OWN_STOPS, OWN_STOPS_V2)
PACKAGES = tuple(x for x in v2.PACKAGES if x != c.HERE.name) + (
    v2.__package__, cut_short.__name__, incomplete.__name__, auto.__name__, haiku_unknown.__name__, haiku_resend.__name__,
    verifier_ceiling.__name__, vm_boundary.__name__, c.HERE.name)
if c.NEW_TASK:
    import rsi_bline_v1_20261114 as bline_package
    PACKAGES = PACKAGES + (bline_package.__name__, 'writer_concrete_v2_20261115')  # task table, preflight; writer check
if STALE_WAIT:
    PACKAGES = PACKAGES + (stale_wait.__name__,)
if HAIKU_SETTLED:
    PACKAGES = PACKAGES + (haiku_settle.__name__,)
if ROLE_BUDGETED:
    PACKAGES = PACKAGES + (role_budget.__name__,)
if OWN_STOPPED:
    PACKAGES = PACKAGES + (own_stops.__name__,)
if OWN_STOPPED_V2:
    PACKAGES = PACKAGES + (own_stops_v2.__name__,)
v2.PACKAGES = base.PACKAGES = PACKAGES


def verify_package():
    """v2's freeze check; a cell on another task has its own lock file (LOCK.<cell>.json)."""
    if c.LOCK_FILE.name == 'LOCK.json':
        return V2_VERIFY()
    if p.read(c.LOCK_FILE) != json.loads(json.dumps(c.lock())):
        raise RuntimeError(c.LOCK_FILE.name + ' differs from the protocol')

    def git(*args):
        return subprocess.run(['/usr/bin/git', '-C', str(p.ROOT), *args], capture_output=True, text=True,
                              check=True).stdout
    if git('status', '--porcelain', '--', *PACKAGES).strip():
        raise RuntimeError('Packages not committed; the rule must be committed before the first request')
    v2.haiku_room(v2.cell.check(v2.state())['limits'])
    return git('rev-parse', 'HEAD').strip()


if c.NEW_TASK:
    from . import preflight
    pilot_preflight.run = preflight.run
    base.verify_package = verify_package

if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--check', action='store_true')
    parser.add_argument('--authorization', type=Path)
    args = parser.parse_args()
    if args.check:
        print(json.dumps(v2.check(), ensure_ascii=False, indent=2))
    elif args.authorization:
        raise SystemExit(base.main(args.authorization))
    else:
        parser.error('Use --check or --authorization')
