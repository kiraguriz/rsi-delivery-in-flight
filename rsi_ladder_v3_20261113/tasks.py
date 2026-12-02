"""Version 3's tasks other than the scheduler (added 2026-11-15, for the cell after the max screen).

A version-3 cell on the scheduler runs exactly as before (protocol.py imports the pilot with it). A cell on any task here
imports the pilot with the scheduler as a stand-in and then sets the pilot's task to this one, as the B line does
(rsi_bline_v1_20261114/protocol.py). The public side of a task (folder, image, its own time limit, the exclusion list,
1 CPU and 2G) is the B line's task table; what this table adds is the original's: the files a practice container of
the original must not hold (the target's own input, as the scheduler's two request files), and whether /app may be
empty once they are gone. Only task.toml, instruction.md and environment/ were read to write it; never tests or a
solution.
"""
from rsi_bline_v1_20261114 import tasks as bline

SCHEDULER = 'llm-inference-batching-scheduler'
# name: (target inputs, /app empty without them)
ORIGINAL = {
    'sparql-university': (('/app/university_graph.ttl',), True),            # the graph the query runs on
    'raman-fitting': (('/app/graphene.dat',), True),                        # the measured spectrum
    'polyglot-c-py': ((), True),                                            # nothing given: /app starts empty
    'make-doom-for-mips': (('/app/vm.js', '/app/doom.wad', '/app/doomgeneric/doomgeneric/doomgeneric_img.c'), False),
    'path-tracing': (('/app/image.ppm', '/app/orig'), True),               # the image and the program that drew it
}
SHORT = {name: bline.SHORT[name] for name in ORIGINAL}


def task(name):
    """The public side of a task, with the original's target inputs."""
    if name not in ORIGINAL:
        raise ValueError('Not a version-3 task beside the scheduler: ' + str(name))
    return dict(bline.task(name), target_inputs=ORIGINAL[name][0])


def app_may_be_empty(name):
    return ORIGINAL[name][1]
