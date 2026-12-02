"""After every screen cell's public record is locked (review.py --lock, one folder per cell): read the native scores
and apply rule.py, once. Writes SELECTION.json (never overwritten).

    python -m task_screen_bline_v2_20261118.select --out <results folder> <review folder> ...

Per cell, beside the gates: what the note did for the attempts that started with it (share right and median active
seconds against the first wave's), the second-wave attempts that started without a note (their block had none), and
per block whether the attempt that became the source was right. These are reported, not gated on.
"""
import argparse
import json
import os
import statistics
import time
from pathlib import Path

from . import budget, rule

NAME = 'PUBLIC_REVIEW.json'


def score(data, row, name='grading'):
    path = Path(data) / row['process'] / 'positions' / row['id'] / name / 'SCORE.json'
    return (json.loads(path.read_text()).get('rewards') or {}).get('reward') if path.exists() else None


def tally(rows):
    graded = [r for r in rows if r['reward'] is not None]
    done = [r for r in graded if r['actor_status'] == 'done']
    seconds = [r['active_seconds'] for r in rows if r['active_seconds'] is not None]
    return dict(started=len(rows), graded=len(graded), right=sum(r['reward'] == 1 for r in graded),
                done=len(done), done_right=sum(r['reward'] == 1 for r in done),
                statuses={s: sum(str(r['actor_status']) == s for r in rows)
                          for s in sorted({str(r['actor_status']) for r in rows})},
                median_active_seconds=statistics.median(seconds) if seconds else None)


def counts(review, reward, reward2=lambda row: None):
    """One cell: its attempts by wave, its blocks' notes and sources, and the gates. reward(row): the native score of
    a graded attempt, or None."""
    rows = []
    for r in review['rows']:
        if r.get('kind') == 'attempt' and r.get('part') == 'rd' and r.get('started'):
            rows.append(dict(id=r['id'], process=r['process'], block=r['block'], n=r['n'],
                             wave=1 if r['n'] <= rule.WAVE else 2, actor_status=r.get('actor_status'),
                             active_seconds=r.get('active_seconds'), note_at_start=bool(r.get('note_delivered')),
                             reward=reward(r) if r.get('graded') else None, reward2=reward2(r)))
    by_id = {r['id']: r for r in rows}
    first = [r for r in rows if r['wave'] == 1]
    second = [r for r in rows if r['wave'] == 2]
    with_note = [r for r in second if r['note_at_start']]
    blocks = []
    for g in sorted((g for g in review['groups'] if g['mode'] == 'round'), key=lambda g: g['block']):
        source = by_id.get(g.get('source_position'))
        blocks.append(dict(block=g['block'], note=g.get('note_ready_seconds') is not None,
                           source=g.get('source_position'), source_wave=source and source['wave'],
                           source_right=None if source is None or source['reward'] is None else source['reward'] == 1,
                           started_with_note=sum(r['block'] == g['block'] for r in with_note)))
    out = dict(blocks_started=sorted(b['block'] for b in review['blocks']),
               blocks_whole=sorted(b['block'] for b in review['blocks'] if b['whole']),
               first=tally(first), with_note=tally(with_note),
               second_without_note=tally([r for r in second if not r['note_at_start']]),
               note_blocks=sum(b['note'] for b in blocks), blocks=blocks,
               second_grading_agrees=all(r['reward2'] == r['reward'] for r in rows
                                         if r['reward'] is not None and r['reward2'] is not None),
               attempts=rows)
    out['gates'] = rule.gates(out)
    out['eligible'] = all(out['gates'].values())
    share = lambda t: None if not t['graded'] else round(t['right'] / t['graded'], 3)     # noqa: E731
    out['described'] = dict(
        share_right_first_wave=share(out['first']), share_right_with_note=share(out['with_note']),
        median_seconds_first_wave=out['first']['median_active_seconds'],
        median_seconds_with_note=out['with_note']['median_active_seconds'],
        note='reported, not gated on beyond gate 4: the second wave always runs after the first and a cell gives at '
             'most three notes')
    return out


def select(out, reviews, data=None):
    data = Path(data or budget.OUT_ROOT)
    read = {}
    for folder in map(Path, reviews):
        review = json.loads((folder / NAME).read_text())
        if review['scores_read'] is not False:
            raise RuntimeError('Every review must be locked before scores are read: ' + str(folder))
        if review['cell_id'] not in rule.CELLS:
            raise ValueError('Not a screen cell: ' + str(review['cell_id']))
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
    print(json.dumps(dict(taken=v['taken'], formal_round=v['formal_round'], results=brief), ensure_ascii=False, indent=1))
