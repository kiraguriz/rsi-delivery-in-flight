"""The writer's concreteness check, widened from numbers to numbers or exact code and paths (2026-11-15). Zero models.

opus_live_round_v1_20261109's writer asks again when a reply repeats fewer than CONCRETE_NUMBERS_MIN (3) of the source's
own numbers (numbers of two or more digits that the source's public files show and the task statement does not); after
three replies the group has no note. rsi_ours_v1_20261109/notes.py calls the same three functions. The rule was set on
the scheduler, whose settings are numbers. On sparql-university at max (task_screen_max_v1_20261115) the writer's three
replies quoted the source's exact query, filters and value list, and all three were rejected: that task's specifics are
code, not numbers.

From now on a specific is either such a number or a backticked code span or an absolute path of the note whose text,
with whitespace removed as opus_sparql_note_v1_20261105 compares them, has at least TEXT_MIN characters, appears in the
source's public files and does not appear in the task statement. A reply still needs CONCRETE_NUMBERS_MIN distinct
specifics. The writer's prompt (which already asks for exact settings, parameter values and commands), its number of
replies and everything else stay as they were; a reply that passed before passes now. The reason a rejected reply is
given names both kinds.

activate() is called by every cell started after this package (the B line's points, version 3's cells on other tasks).
A finished cell is never rerun with it: v3-low-sched, the xhigh trial and the five screen cells ran with the
numbers-only check. check.py applies both checks to every writer reply those runs recorded (CHECK.json).
"""
from opus_live_round_v1_20261109 import writer
from opus_live_round_v1_20261109 import protocol as p
from opus_sparql_note_v1_20261105.writer import CODE, PATH, public_files, squash

TEXT_MIN = 4
ORIGINAL = dict(source_numbers=writer.source_numbers, concrete=writer.concrete, problem=writer.problem)
OLD_REASON = 'it was not concrete'
REASON = ('it was not concrete: it repeated fewer than {} of the exact specifics that the source record shows (numbers '
          'such as settings, parameter values and results, or code, commands and paths copied exactly)'
          ).format(p.CONCRETE_NUMBERS_MIN)
RULE = ('writer_concrete_v2_20261115: a reply repeating fewer than {} distinct specifics of the source is asked again; a '
        'specific is a number of two or more digits, or a backticked code span or absolute path of at least {} '
        'characters without whitespace, that the source\'s public files show and the task statement does not '
        '(opus-sched-concrete1 counted numbers only)').format(p.CONCRETE_NUMBERS_MIN, TEXT_MIN)


class Own:
    """What a note may repeat: the source's own numbers, and its public files and the task statement without
    whitespace."""

    def __init__(self, numbers, source, instruction):
        self.numbers, self.source, self.instruction = frozenset(numbers), source, instruction


def source_specifics(root, instruction):
    text = ' '.join(f.read_text(errors='replace') for f in public_files(root, p.SOURCE_FILES))
    return Own(ORIGINAL['source_numbers'](root, instruction), squash(text), squash(instruction))


def specifics(note, own):
    """The note's distinct specifics: its numbers as before, then its code spans and paths found in the source."""
    numbers, texts = ORIGINAL['concrete'](note, own.numbers), []
    for m in CODE.findall(note) + PATH.findall(note):
        key = squash(m.strip())
        if (len(key) >= TEXT_MIN and key in own.source and key not in own.instruction and key not in texts
                and key not in numbers):            # a number in backticks counts once
            texts.append(key)
    return numbers + sorted(texts)


def problem(text, own):
    reason = ORIGINAL['problem'](text, own)           # it calls writer.concrete, which is specifics once active
    return REASON if reason is not None and reason.startswith(OLD_REASON) else reason


def activate():
    writer.source_numbers, writer.concrete, writer.problem = source_specifics, specifics, problem


def active():
    return writer.concrete is specifics
