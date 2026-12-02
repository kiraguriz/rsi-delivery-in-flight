"""The writer's concreteness check: code and paths are compared without backslashes too (2026-11-24). Zero models.

writer_concrete_v2_20261115 counts a backticked code span or an absolute path of the note as a specific when its text,
with whitespace removed, appears in the source's public files and not in the task statement. On
large-scale-text-editing at medium (cq-medium-lste, rsi_cline_v2_20261124, 2026-11-24) the writer's three replies each
quoted the source's three Vim macros and the commands that set them, and all three were rejected one specific short
(two numbers counted, three needed): the source wrote its Vim script through a Python program, so the same macro
stands in the source's files with one more level of backslashes than in the note. The group had no note.

From now on such a span or path also counts when it matches the source's public files with every backslash removed
on both sides, is not in the task statement compared the same way, and has at least TEXT_MIN characters left. The
same code quoted under two escapings counts once. Numbers, the minimum of CONCRETE_NUMBERS_MIN distinct specifics, the
writer's prompt, its three replies and the reason a rejected reply is given stay as they were; whatever
writer_concrete_v2_20261115 counts is still counted, so a reply that passed before passes now.

activate() is called by cells started after this package. A finished cell is never rerun with it. check.py applies
both checks to every writer reply the C line's runs recorded (CHECK.json).
"""
import writer_concrete_v2_20261115 as v2
from opus_live_round_v1_20261109 import writer
from opus_live_round_v1_20261109 import protocol as p
from opus_sparql_note_v1_20261105.writer import CODE, PATH, squash

TEXT_MIN = v2.TEXT_MIN
REASON = v2.REASON
RULE = ('writer_concrete_v3_20261124: as writer_concrete_v2_20261115 (a reply repeating fewer than {} distinct '
        'specifics of the source is asked again; a specific is a number of two or more digits, or a backticked code '
        'span or absolute path of at least {} characters without whitespace, that the source\'s public files show and '
        'the task statement does not), and a code span or path also counts when it matches the source\'s public files '
        'with backslashes removed on both sides and, compared the same way, is not in the task statement'
        ).format(p.CONCRETE_NUMBERS_MIN, TEXT_MIN)


def bare(text):
    """Squashed text without its backslashes: the same code under any level of escaping."""
    return text.replace('\\', '')


class Own(v2.Own):
    """v2's record of what a note may repeat, with the source and the task statement also kept without backslashes."""

    def __init__(self, numbers, source, instruction):
        super().__init__(numbers, source, instruction)
        self.source_bare, self.instruction_bare = bare(source), bare(instruction)


def source_specifics(root, instruction):
    own = v2.source_specifics(root, instruction)
    return Own(own.numbers, own.source, own.instruction)


def specifics(note, own):
    """What v2 counts, then the note's code spans and paths found in the source once backslashes are set aside."""
    found = v2.specifics(note, own)
    seen = {bare(x) for x in found}
    more = []
    for m in CODE.findall(note) + PATH.findall(note):
        key = bare(squash(m.strip()))
        if (len(key) >= TEXT_MIN and key not in seen and key in own.source_bare
                and key not in own.instruction_bare):
            seen.add(key)
            more.append(key)
    return found + sorted(more)


def problem(text, own):
    return v2.problem(text, own)            # the original problem calls writer.concrete, which is specifics once active


def activate():
    writer.source_numbers, writer.concrete, writer.problem = source_specifics, specifics, problem


def active():
    return writer.concrete is specifics
