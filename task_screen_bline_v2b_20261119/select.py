"""After every cell of the second batch has its public record locked (review.py --lock, one folder per cell): read the
native scores and apply rule.py, once. Writes SELECTION.json (never overwritten).

    python -m task_screen_bline_v2b_20261119.select --out <results folder> <review folder> ...

A cell is counted exactly as the first batch counted its cells (task_screen_bline_v2_20261118.select: score, counts).
The first batch's selection stands and is not read again; rule.FIRST_TAKEN names what it took.
"""
import argparse
import json
import os
import time
from pathlib import Path

from task_screen_bline_v2_20261118.select import NAME, counts, score
from . import budget, rule


def select(out, reviews, data=None):
    data = Path(data or budget.OUT_ROOT)
    read = {}
    for folder in map(Path, reviews):
        review = json.loads((folder / NAME).read_text())
        if review['scores_read'] is not False:
            raise RuntimeError('Every review must be locked before scores are read: ' + str(folder))
        if review['cell_id'] not in rule.CELLS:
            raise ValueError('Not a cell of the second batch: ' + str(review['cell_id']))
        if review['cell_id'] in read:
            raise ValueError('Two reviews of one cell: ' + review['cell_id'])
        read[review['cell_id']] = (folder, review)
    results = {cell: counts(review, lambda r: score(data, r), lambda r: score(data, r, 'grading2'))
               for cell, (folder, review) in read.items()}
    chosen = rule.choose(results)
    value = dict(utc=time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime()), rule=rule.RULE,
                 reviews={cell: str(folder) for cell, (folder, _) in sorted(read.items())},
                 missing=[c for c in rule.CELLS if c not in results],
                 results={cell: dict(task=task, effort=effort, **results[cell])
                          for cell, task, effort in rule.CANDIDATES if cell in results},
                 **chosen)
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    fd = os.open(out / 'SELECTION.json', os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o644)        # written once
    with os.fdopen(fd, 'w') as f:
        json.dump(value, f, ensure_ascii=False, indent=1)
    return value


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--out', type=Path, required=True)
    parser.add_argument('reviews', nargs='+', type=Path)
    args = parser.parse_args()
    v = select(args.out, args.reviews)
    brief = {cell: dict(gates=r['gates'], first=f"{r['first']['right']}/{r['first']['graded']}",
                        with_note=f"{r['with_note']['right']}/{r['with_note']['graded']}", note_blocks=r['note_blocks'])
             for cell, r in v['results'].items()}
    print(json.dumps(dict(taken=v['taken'], all_taken=v['all_taken'], formal_round=v['formal_round'], results=brief),
                     ensure_ascii=False, indent=1))
