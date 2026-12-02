"""Whether a position's public programs written at or after a moment use the note's eight shapes.

A program's moment is its DECISIONS.jsonl epoch; the shapes count when all eight appear as standalone integers in one
program (opus-sparql-note1's integer-marker rule).
"""
import json
from pathlib import Path

from opus_sparql_note_v1_20261105.writer import present
from . import protocol as p

MARKER = dict(kind='integers', value=p.NOTE_MARKER)


def program_epochs(folder):
    out = {}
    path = Path(folder)/'DECISIONS.jsonl'
    for line in path.read_text().splitlines() if path.exists() else []:
        d = json.loads(line)
        if d.get('kind') == 'program':
            out[int(d['number'])] = d['epoch']
    return out


def uses_marker(folder, after):
    epochs = program_epochs(folder)
    for prog in sorted(Path(folder, 'actor').glob('iter_*/program.*')):
        number = int(prog.parent.name.split('_', 1)[1])
        moment = epochs.get(number)
        if moment is not None and moment >= after and present(MARKER, prog.read_text(errors='replace')):
            return True
    return False
