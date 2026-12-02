"""The trial's leg: rsi_ladder_v2_20261110's runner, unchanged, reading this package's protocol (see __init__).

What differs: the list of committed packages names v2's package too, whose code runs here; and from leg 2 on (leg 1
stopped at a Luna reply the provider cut short) such a reply is sent again, at most twice
(luna_incomplete_resend_v1_20261112), and only when the last one is cut short too does it end the original's part at its
phase as a known interruption instead of stopping the leg (original_incomplete_reply_v1_20261112). From leg 3 on
(block 2's original stopped in Phase 1 the same way) Luna may end a reply without a tool call, as the official Codex
harness lets it, and such a reply reaches the framework as a turn without an action (luna_auto_reply_v1_20261113). Each
is in every later leg's LEG.json, among v2's fixes.
"""
import argparse
import json
from pathlib import Path

from . import protocol as c
from rsi_ladder_v2_20261110 import fixes, runner as v2
from rsi_ladder_v1_20261109 import protocol as p, runner as base
from rsi_ladder_v1_20261109 import runtime as pilot_runtime
import luna_incomplete_resend_v1_20261112 as cut_short
import original_incomplete_reply_v1_20261112 as incomplete
import luna_auto_reply_v1_20261113 as auto
import haiku_unknown_ending_v1_20261113 as haiku_unknown

INCOMPLETE = dict(
    date='2026-11-12', package=cut_short.__name__ + ' and ' + incomplete.__name__, cells={c.CELL_ID: 2},
    what='A Luna reply the provider cut short (status incomplete, usage known) is sent again as the identical request, '
         'at most twice, in every role (the original\'s, exams, our attempts, the writer); the cut reply stays booked '
         'and is never decoded. When the last one is cut short too: in exams and our attempts the position ends as '
         'before; in the original\'s roles the original\'s part ends at its phase as a known interruption '
         '(position_incomplete), as the lock says, instead of stopping the leg. A reply unusable for another reason '
         'still stops the leg.',
    why='rsi-ladder-xhigh-sched1 (leg 1) stopped in block 1 on 2026-11-12 at 16:59, in Phase 1: the memory role\'s '
        'reply ended incomplete (max_messages) and the shared client raises a known incomplete reply as a known ending '
        'only in exams and our attempts. Block 1 is not whole and stays as it is. No score of the trial had been read.')
FROM_LEG = INCOMPLETE['cells'][c.CELL_ID]
AUTO = dict(
    date='2026-11-13', package=auto.__name__, cells={c.CELL_ID: 3},
    what='Every Luna request that offers tools carries tool_choice "auto" instead of "required", in every role and '
         'every group, as the official Codex harness sends it. A completed reply that calls no tool reaches the '
         'framework as a turn without an action (its visible text, or a fixed marker when the text is empty or holds '
         'an action, which is never run); the framework counts the turn and sends its own nudge for one action, and '
         'three such turns in a row are its own stall. A reply with a tool call goes through as before; a reply cut '
         'short is still sent again at most twice.',
    why='rsi-ladder-xhigh-sched2 (leg 2) ran block 2 to its end on 2026-11-12, but its original part ended in Phase 1: '
        'the memory step\'s reply was cut at 101 items five times (all reasoning, no tool call), three times in a row '
        'at ep007. Replaying the cut requests with tool_choice auto (luna_auto_tool_choice_probe_v1_20261113), 9 of 9 '
        'ended normally with the model\'s summary that the step was done; 16 of 16 ordinary turns still called a '
        'tool. The user, 2026-11-13: 好，改吧，改完跑第 3 块. The scores of blocks 1 and 2 were read on 2026-11-12, '
        'before this change; the change is to how requests are sent, the same for every part.')
AUTO_FROM_LEG = AUTO['cells'][c.CELL_ID]
HAIKU_UNKNOWN = dict(
    date='2026-11-13', package=haiku_unknown.__name__, cells={c.CELL_ID: 4},
    what='An unknown Haiku request inside one of the original\'s phases ends the original\'s part there, as the lock '
         'says, instead of stopping the leg. Nothing is resent; Haiku requests are never resent.',
    why='rsi-ladder-xhigh-sched3 (leg 3) stopped on 2026-11-13 at 03:53 in block 3\'s Phase 1: a count_tokens request of '
        'the Verifier got HTTP 503 and was booked unknown; the phase-ending rule recognised only unknown Luna requests. '
        'Block 3 stays as it is; on the user\'s word (重跑第三块) it is run again as block 4.')
V2_CLIENTS = v2.create_clients


def create_clients(output, **kwargs):
    """v2's clients; from leg FROM_LEG on the Luna one also sends a reply cut short again, and from leg AUTO_FROM_LEG
    on it no longer requires a tool call (a reply without one goes to the framework as a turn)."""
    luna, haiku, combined = V2_CLIENTS(output, **kwargs)
    if c.LEG >= FROM_LEG:
        cut_short.adopt(luna, Path(output) / 'LUNA_INCOMPLETE_RESENDS.jsonl')
    if c.LEG >= AUTO_FROM_LEG:
        auto.adopt_client(luna)
        auto.adopt_backend(Path(output) / 'LUNA_WITHOUT_TOOL_CALL.jsonl')
    return luna, haiku, combined


if c.LEG >= FROM_LEG:
    incomplete.adopt(p.LEDGERS['luna'])
if c.LEG >= HAIKU_UNKNOWN['cells'][c.CELL_ID]:
    haiku_unknown.adopt()
pilot_runtime.create_clients = create_clients                 # the pilot's runner imports it when it starts
fixes.FIXES = fixes.FIXES + (INCOMPLETE, AUTO, HAIKU_UNKNOWN)
PACKAGES = tuple(x for x in v2.PACKAGES if x != c.HERE.name) + (
    v2.__package__, cut_short.__name__, incomplete.__name__, auto.__name__, haiku_unknown.__name__, c.HERE.name)
v2.PACKAGES = base.PACKAGES = PACKAGES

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
