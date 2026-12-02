"""Probe gates and the first three passing new tasks, in the preregistered order."""
import argparse
import json
from pathlib import Path

from . import analyze as a, budget, plan


def assess(group, rows, grades=None):
    started = [r for r in rows if r['started']]
    ready = group['ready_epoch']
    without = [r for r in started if ready is None or r['start_epoch'] < ready]
    stops = [r['id'] for r in without if r['ending'] == 'gave_up']
    clean = not group['exclusions']
    note = group['writer_state'] == 'note' and ready is not None
    cost = group['haiku_usd']
    evidence = dict(clean=clean, started=len(started), exclusions=group['exclusions'], accepted_note=note,
                    no_note_starts=len(without), gave_up=stops, source=group['source'], haiku_usd=cost)
    gates = dict(clean_and_scored=False if not clean else None, accepted_note=note, two_stops=len(stops) >= 2,
                 correct_source=None, checker_cost=cost <= .25 + 1e-12)
    if grades is not None:
        count = sum(v is not None for v in grades.values())
        source_score = grades.get(group['source'])
        evidence.update(first_scores=count, source_first_score=source_score)
        gates.update(clean_and_scored=clean and count == 8, correct_source=source_score == 1)
    return dict(status='probed', evidence=evidence, gates=gates, passed=None if grades is None else all(gates.values()))


def select(reviews, *, public=False, out=None, locks=a.HERE, ledgers=None, data=budget.OUT_ROOT, score=a.native_score):
    target = Path(out) / 'SELECTION.json' if out is not None else None
    if target is not None and (public or target.exists()):
        if public:
            raise ValueError('Public stage cannot write selection')
        raise FileExistsError(target)
    cells, report = a.prepare(reviews, locks=locks, ledgers=ledgers, probes=True)
    groups = {g['cell']: g for g in report['groups']}
    candidates = {}
    taken = [plan.EIG]
    for cell in plan.PROBES:
        if cell not in cells:
            candidates[cell] = dict(status='没探查')
            continue
        rows = list(cells[cell]['rows'].values())
        grades = None if public else {r['id']: score(data, r) for r in rows if r['started']}
        row = assess(groups[cell], rows, grades)
        candidates[cell] = row
        if row['passed'] and len(taken) <= plan.SELECTION['take_first']:
            taken.append(cell.replace('cq-', 'c2-', 1))
    result = dict(schema='rsi-cline/2-selection', scores_read=not public, rule=plan.SELECTION,
                  used_before=[plan.EIG], candidates=candidates, inputs=report['cells'], ledger=report['ledger'])
    if not public:
        result.update(taken=taken, open_formal=len(taken) >= 2,
                      text='可开正式轮' if len(taken) >= 2 else '不开正式轮')
    if target is not None:
        a.write_once(target, result)
    return result


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    phase = parser.add_mutually_exclusive_group(required=True)
    phase.add_argument('--public', action='store_true')
    phase.add_argument('--progress', action='store_true', help='Evaluate locked probes so far without publishing')
    phase.add_argument('--out', type=Path)
    parser.add_argument('reviews', type=Path, nargs='+')
    args = parser.parse_args()
    print(json.dumps(select(args.reviews, public=args.public, out=args.out), ensure_ascii=False, indent=1))
