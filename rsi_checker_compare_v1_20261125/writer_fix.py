"""The v4 repair recorded in both the frozen protocol and the leg."""


def record(cell):
    return dict(date='2026-11-24', cells={cell: 1}, package='writer_concrete_v3_20261124',
                what='Keep v2 specifics and also compare code spans and paths with backslashes removed from '
                     'the note, source files and task statement.',
                why='In rsi-cline2-cq-medium-lste-1 group b01-nw, all three writer replies repeated the Vim '
                    'macros but were rejected with only 2 specifics each. The Python program that wrote the '
                    'source Vim script added an extra layer of escaping.')
