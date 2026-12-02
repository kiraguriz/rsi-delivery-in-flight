"""The B line's one judgment (protocol.judge) over every B-line cell, and each cell's description: the cells' locked
public reviews (review.py), the two ledgers and the native scores. Runs once, after the last cell's review is locked;
writes ANALYSIS.json into the result directory given, once.

A group counts in a block as in rsi_ladder_v2_20261110's analyze: the block ran to its end, the group is clean there
(protocol.clean, from the review) and no request of its practice is unknown on a ledger. Its seconds are the group's
first start to its last Actor end and its note written; its tokens the eight attempts' requests and the writer's,
known tokens as booked, a resent Luna request at its input bound (tokens) and with the output cap added
(tokens_upper). Tokens are reported, not judged, so the bound does not change a judgment.

Per cell, beside the judgment: each group's practice, the cell's p (the round groups' attempts that started without
the note: their successes over their number), the two comparisons unjudged, the scheduling share (the round groups'
attempts laid out with a free slot refilled at once), stops and statuses, the second grading, the ledgers.

    python -m rsi_bline_v1_20261114.analyze --out <result dir> <review dir> [<review dir> ...]
"""
import argparse
from collections import Counter
import json
import os
from pathlib import Path
import time

from . import bind, modes

c = bind()
modes.adopt()                                                   # before v2's analyze reads the modes' short names
from rsi_ladder_v2_20261110 import analyze as v2, cell         # noqa: E402
from rsi_ladder_v1_20261109 import protocol as p               # noqa: E402
from .review import NAME                                       # noqa: E402

SHORT = {name: p.ours.MODES[name].short for name in c.PARTS}


def entries(review, rows, lanes):
    """One entry per started block of one cell; a group's mode is a key only where the group counts."""
    groups = {(g['block'], g['mode']): g for g in review['groups']}
    out = []
    for b in sorted(review['blocks'], key=lambda x: x['block']):
        block, run = b['block'], b['process']
        e = dict(cell=review['cell_id'], block=block, leg=b['leg'], finished=b['finished'], whole=b['whole'],
                 order=b.get('order'), left_out={})
        if not b['finished']:
            e['left_out'] = {name: 'the block was cut by the end of its leg' for name in c.PARTS}
            out.append(e)
            continue
        for name in c.PARTS:
            mine = [r for r in rows if r['block'] == block and r['part'] == SHORT[name] and r['kind'] == 'attempt']
            g = groups.get((block, name))
            writer = lanes.get((run, 'writer-' + g['group']), v2.EMPTY) if g else v2.EMPTY
            total = v2.add(mine + [writer])
            if not b['clean'].get(name) or g is None:
                e['left_out'][name] = 'an attempt without a native score, or an unknown writer request'
            elif total['unknown'] or any(r['reward'] is None for r in mine):
                e['left_out'][name] = 'an unknown request'
            else:
                with_note = [r for r in mine if r['note_delivered']]
                e[name] = dict(
                    seconds=g['practice_seconds'], actor_seconds=g['seconds'],
                    tokens=total['luna_tokens'] + total['haiku_tokens'],
                    tokens_upper=total['luna_tokens'] + total['haiku_tokens'] + total['resent_upper'],
                    writer_tokens=writer['luna_tokens'] + writer['haiku_tokens'], usd=round(total['usd'], 4),
                    resent=total['resent'], successes=sum(r['reward'] == 1 for r in mine),
                    note=g['note_ready_seconds'] is not None, note_ready_seconds=g['note_ready_seconds'],
                    source_seconds=g['source_seconds'], got_note=len(with_note),
                    successes_with_note=sum(r['reward'] == 1 for r in with_note),
                    successes_without_note=sum(r['reward'] == 1 for r in mine if not r['note_delivered']),
                    statuses=dict(Counter(str(r['actor_status']) for r in mine)), early_items=g['early_items'],
                    refilled_seconds=v2.refilled(g['attempt_seconds'], p.ours.GROUP_SLOTS, p.ours.STAGGER_SECONDS))
        out.append(e)
    return out


def compare(blocks):
    """The two comparisons over these blocks, unjudged: the tests' statistics without Holm or a pair minimum."""
    out = {}
    for family, (ours_name, other) in c.FAMILIES.items():
        both = [b for b in blocks if b.get(ours_name) and b.get(other)]
        out[family] = dict(pairs=len(both), time=c.ratio_test(both, ours_name, other, 'seconds'),
                           successes=c.success_test(both, ours_name, other),
                           tokens=c.ratio_test(both, ours_name, other, 'tokens'),
                           tokens_upper=c.ratio_test(both, ours_name, other, 'tokens_upper'))
    return out


def describe(blocks, rows):
    """What is reported for one cell (or for all cells together)."""
    out = dict(blocks_started=len(blocks), whole=sum(b['whole'] for b in blocks), practice={})
    for name in c.PARTS:
        vs = [b[name] for b in blocks if name in b]
        statuses = Counter()
        for v in vs:
            statuses.update(v['statuses'])
        out['practice'][name] = dict(
            blocks=len(vs), median_seconds=v2.med(v['seconds'] for v in vs), median_tokens=v2.med(v['tokens'] for v in vs),
            usd=round(sum(v['usd'] for v in vs), 2), resent_after_upstream_error=sum(v['resent'] for v in vs),
            successes=sum(v['successes'] for v in vs), attempts=p.ours.GROUP_ATTEMPTS * len(vs),
            groups_with_note=sum(v['note'] for v in vs), median_note_ready_seconds=v2.med(v['note_ready_seconds'] for v in vs),
            with_note=f"{sum(v['successes_with_note'] for v in vs)}/{sum(v['got_note'] for v in vs)}",
            without_note=f"{sum(v['successes_without_note'] for v in vs)}/"
                         f"{sum(p.ours.GROUP_ATTEMPTS - v['got_note'] for v in vs)}",
            statuses=dict(statuses))
    rounds = [b['round'] for b in blocks if 'round' in b]
    started_without = sum(p.ours.GROUP_ATTEMPTS - v['got_note'] for v in rounds)
    out['p'] = dict(successes=sum(v['successes_without_note'] for v in rounds), attempts=started_without,
                    value=round(sum(v['successes_without_note'] for v in rounds) / started_without, 3)
                    if started_without else None,
                    of='the round groups\' attempts that ran without the note')
    out['comparisons'] = compare(blocks)
    both = [b for b in blocks if 'round' in b and 'on_finish' in b]
    out['refilling'] = dict(
        blocks=len(both), round_seconds=sum(b['round']['actor_seconds'] for b in both),
        round_refilled_seconds=sum(b['round']['refilled_seconds'] for b in both),
        on_finish_seconds=sum(b['on_finish']['actor_seconds'] for b in both),
        reading='round_refilled_seconds is the round groups\' own attempts laid out with a free slot refilled at once: '
                'the part of the gap to on_finish above it is scheduling, the part below it is sharing') if both else None
    graded = [r for r in rows if r['reward'] is not None]
    out['second_grading'] = dict(graded=sum(r['reward2'] is not None for r in graded),
                                 agree=sum(r['reward2'] == r['reward'] for r in graded if r['reward2'] is not None))
    return out


def analyze(out, reviews, *, data=None, ledgers=None):
    out = Path(out)
    data = Path(data or c.OUT_ROOT)
    read = {}
    for folder in map(Path, reviews):
        review = cell.read(folder / NAME)
        if review['scores_read'] is not False:
            raise RuntimeError('Every review must be locked before scores are read: ' + str(folder))
        if review['cell_id'] in read:
            raise ValueError('Two reviews of one cell: ' + review['cell_id'])
        read[review['cell_id']] = (folder, review)
    if not read:
        raise ValueError('Give the locked review of every B-line cell')
    processes = [x['process'] for _, review in read.values() for x in review['processes']]
    lanes, totals, loose = v2.ledger(processes, ledgers)
    blocks, rows, cells = [], [], {}
    for cell_id, (folder, review) in sorted(read.items()):
        mine = []
        for r in review['rows']:
            if r['started']:
                cost = lanes.get((r['process'], r['id']), v2.EMPTY)
                mine.append(dict(r, cell=cell_id, reward=v2.reward(data, r) if r['graded'] else None,
                                 reward2=v2.reward(data, r, 'grading2'), **{k: cost[k] for k in v2.EMPTY}))
        found = entries(review, mine, lanes)
        cells[cell_id] = dict(review=str(folder), review_sha256=p.sha(folder / NAME),
                              task=c.CELLS[cell_id]['task'], effort=c.CELLS[cell_id]['effort'],
                              **describe(found, mine), luna_requests_without_a_result=v2.without_result(review['processes']))
        blocks += found
        rows += mine
    judged = c.judge(blocks)
    value = dict(
        utc=time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime()), cells_judged=sorted(read), judgments=judged,
        readings={family: c.READINGS[family][judged[family]['reading']] for family in judged},
        all_cells=describe(blocks, rows), cells=cells,
        ledger={f'{run} {provider}': dict(
            requests=t['requests'], tokens=t[provider + '_tokens'], estimated_usd=round(t['usd'], 4), unknown=t['unknown'],
            unknown_risk_usd=round(t['unknown_risk_usd'], 4), resent_after_upstream_error=t['resent'])
            for (run, provider), t in sorted(totals.items())},
        unknown_requests_without_a_lane=loose, blocks=blocks, rows=rows)
    out.mkdir(parents=True, exist_ok=True)
    fd = os.open(out / 'ANALYSIS.json', os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o644)        # written once
    with os.fdopen(fd, 'w') as f:
        json.dump(value, f, ensure_ascii=False, indent=1)
    return value


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--out', type=Path, required=True)
    parser.add_argument('reviews', nargs='+', type=Path)
    args = parser.parse_args()
    value = analyze(args.out, args.reviews)
    print(json.dumps({k: value[k] for k in ('judgments', 'readings', 'all_cells')}, ensure_ascii=False, indent=1))
