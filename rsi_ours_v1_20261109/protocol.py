"""Our version of parallel self-improvement on one Terminal-Bench 2 task: settings.

A group is eight attempts at the target task itself, at most four at once. The first attempt whose Actor ends done (its
Verifier passed and it declared done) is the group's source; a fixed writer turns the source's public record into one
concrete note. Three sharing timings run on this one code path and differ only in the fields of Mode (the design's B
table, effort_ladder_design_20261109/DESIGN.zh-CN.md):

  round       the ablation. Attempts run as rounds of four; the note is written when a round has ended and goes to the
              next round's attempts at their start.
  on_finish   a slot is refilled as soon as an attempt ends; the note is written as soon as there is a source and goes
              to the attempts still running (with their next request) and to those started later.
  live        on_finish, and before there is a note the attempts are also told what their peers were told: the closing
              part of a Verifier's rejection of a peer, and a peer's own reason for giving up. Verbatim, no writer.

Everything else is the same in all three (the design's A table) and is opus-live-round1's, unchanged; test_ours.py
pins both statements. The Actor's effort is a parameter of a block; the writer stays at Luna high at every effort.
The group's note is also what its exams carry, as a one-file memory read the way the original's memory is.
"""
from dataclasses import dataclass
import hashlib
import re

from opus_live_round_v1_20261109 import protocol as live
from rsi_original_v1_20261109 import protocol as original

# ---- B table: sharing timing ------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Mode:
    name: str
    short: str
    refill: str        # 'round': a round of ROUND attempts ends before the next starts | 'on_end': refill a free slot
    write: str         # 'round_end': after a round, from its first source | 'on_source': at once, in the background
    early: bool        # before there is a note, pass on peers' Verifier rejections and reasons for giving up


MODES = {m.name: m for m in (Mode('round', 'rd', 'round', 'round_end', False),
                             Mode('on_finish', 'of', 'on_end', 'on_source', False),
                             Mode('live', 'lv', 'on_end', 'on_source', True))}
B_FIELDS = ('refill', 'write', 'early')

# ---- A table: the same in every mode, opus-live-round1's values -------------------------------------------------------
GROUP_ATTEMPTS = live.GROUP_ATTEMPTS            # 8
GROUP_SLOTS = live.GROUP_SLOTS                  # 4 at once
ROUND = live.ROUND                              # 4: a round fills every slot, so nothing queues inside a round
STAGGER_SECONDS = live.STAGGER_SECONDS          # 40 s between two starts in a group
TRIGGER_STATUS = live.TRIGGER_STATUS            # the source: the first attempt whose Actor ends 'done'
WRITER_EFFORT = live.WRITER_EFFORT              # high, at every Actor effort
WRITER_SYSTEM = live.WRITER_SYSTEM
WRITER_ATTEMPTS = live.WRITER_ATTEMPTS
WRITER_SOURCE_CHARS = live.WRITER_SOURCE_CHARS
NOTE_CAP = live.NOTE_CAP
CONCRETE_NUMBERS_MIN = live.CONCRETE_NUMBERS_MIN
DELIVERY_HEADER = live.DELIVERY_HEADER
STOP_REFUSAL_FRACTION = live.STOP_REFUSAL_FRACTION
STOP_REFUSALS_MAX = live.STOP_REFUSALS_MAX
STOP_REFUSAL_NOTE = live.STOP_REFUSAL_NOTE
EFFORTS = original.EFFORTS                      # the Actor's; one block runs at one of them
NOTE_FILE = 'peer_note.md'                      # the group's note as an exam's one-file memory

# ---- live's extra row --------------------------------------------------------------------------------------------------
# The design proposed 300 characters an item. The 49 Verifier rejections of opus-live-round1 run 2,500-6,000 characters
# (median 3,800); they open with a header and the inspection's scope, and what was wrong and what to change stands in
# their closing paragraphs. A 300-character closing excerpt named a failure in 18 of the 49, an 800-character one in 37
# (1,000: 38; 1,200: 39). Two items of at most 800 characters are at most a note's 2,000.
EARLY_KINDS = ('verifier_rejection', 'peer_stop')
EARLY_ITEMS_MAX = 2                             # an attempt receives at most this many, in the order they were posted
EARLY_CHARS = 800
EARLY_HEADERS = {
    'verifier_rejection': ('PEER REJECTION (another agent attempting this same task in parallel declared done and the '
                           'independent inspection rejected its work; the closing part of that inspection\'s findings, '
                           'verbatim; your own work may differ):'),
    'peer_stop': ('PEER STOP (another agent attempting this same task in parallel gave up; its own stated reason, '
                  'verbatim; it may be wrong):'),
}
LABEL_LINE = re.compile(r'(?m)^[ \t]*(?:(?:VERDICT|ROUTE|STAGE)[ \t]*:|VERIFIER REPORT\b).*$')

ATTEMPT = re.compile(r'^b(?P<block>\d+)-(?P<mode>rd|of|lv)-a(?P<k>\d+)(?:-r(?P<retry>\d+))?$')
WRITER = re.compile(r'^writer-b\d+-(?:rd|of|lv)(?:-r\d+)?$')


def digest(text):
    return hashlib.sha256(text.encode()).hexdigest()


def closing(text, cap=EARLY_CHARS):
    """A Verifier report's closing paragraphs, verbatim: as many whole paragraphs from the end as fit in `cap`
    characters, after its header line and its verdict, route and stage lines are dropped. A last paragraph that alone
    is longer is cut at `cap`."""
    paragraphs = [x.strip() for x in re.split(r'\n[ \t]*\n', LABEL_LINE.sub('', text)) if x.strip()]
    if not paragraphs:
        return ''
    kept = []
    for paragraph in reversed(paragraphs):
        if len('\n\n'.join([paragraph] + kept)) > cap:
            break
        kept.insert(0, paragraph)
    return '\n\n'.join(kept) if kept else paragraphs[-1][:cap]


def opening(text, cap=EARLY_CHARS):
    """An Actor's stop reason, verbatim, cut at `cap` characters."""
    return text.strip()[:cap]


EXCERPT = {'verifier_rejection': closing, 'peer_stop': opening}


def rejection_findings(user):
    """The Verifier's findings in the input of an Actor turn that tells it its work was rejected; None otherwise.

    The original's loop writes that input with core.verifier.disagreement_message; its text around the findings is
    taken from the function itself, so a changed wording is noticed (RuntimeError) instead of silently missed.
    """
    from core.verifier import disagreement_message
    mark = '\x00'
    head, tail = disagreement_message(mark).split(mark)
    if not head.strip() or not tail.startswith('\n\n'):
        raise RuntimeError('The original\'s rejection message changed; review rejection_findings')
    start = user.find(head)
    if start < 0:
        return None
    body = user[start + len(head):]
    end = body.rfind(tail)
    return (body[:end] if end >= 0 else body).strip() or None


def group_of(block, mode, retry=None):
    return f'b{block:02d}-{MODES[mode].short}' + ('' if retry is None else f'-r{retry}')


def rows(block, mode, task, seed, retry=None):
    """A group's attempts, in start order."""
    group = group_of(block, mode, retry)
    out = []
    for k in range(1, GROUP_ATTEMPTS + 1):
        label = f'b{block:02d}-{MODES[mode].short}-a{k}' + ('' if retry is None else f'-r{retry}')
        out.append(dict(id=label, task=task, block=block, arm=mode, mode=mode, k=k, group=group,
                        round=(k - 1) // ROUND + 1,
                        seed_label=int(hashlib.sha256(f'{seed}/{label}'.encode()).hexdigest()[:8], 16)))
    return out


def own(position):
    """Whether a request position is one of our group attempts (the only Actor turns that carry the stop tool)."""
    return bool(ATTEMPT.match(str(position or '')))
