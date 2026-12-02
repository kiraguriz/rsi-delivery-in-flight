"""Re-probe one point from the frozen second-batch selection with Muse."""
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
    cost = group['checker_usd']
    evidence = dict(clean=clean, started=len(started), exclusions=group['exclusions'], accepted_note=note,
                    no_note_starts=len(without), gave_up=stops, source=group['source'], checker=group['checker'], checker_usd=cost)
    gates = dict(clean_and_scored=False if not clean else None, accepted_note=note, two_stops=len(stops) >= 2,
                 correct_source=None, checker_cost=cost <= .25 + 1e-12)
    if grades is not None:
        count = sum(v is not None for v in grades.values())
        source_score = grades.get(group['source'])
        evidence.update(first_scores=count, source_first_score=source_score)
        gates.update(clean_and_scored=clean and count == 8, correct_source=source_score == 1)
    return dict(status='probed', evidence=evidence, gates=gates, passed=None if grades is None else all(gates.values()))


def select(review, *, selection, public=False, out=None, locks=a.HERE, ledgers=None, data=budget.OUT_ROOT,
           score=a.native_score):
    cells, report = a.prepare([review], locks=locks, ledgers=ledgers, probes=True)
    cell, = cells
    taken = a.selected_cells(selection, [])['selected']
    if cell.replace('mq-', 'c2-', 1) not in taken:
        raise ValueError(f'{cell}: point absent from the Haiku selection')
    target = Path(out) / f'MUSE_PROBE.{cell}.json' if out is not None else None
    if target is not None and public:
        raise ValueError('Public stage cannot publish a scored decision')
    if target is not None and target.exists():
        raise FileExistsError(target)
    group, = report['groups']
    rows = list(cells[cell]['rows'].values())
    grades = None if public else {r['id']: score(data, r) for r in rows if r['started']}
    result = dict(schema='rsi-cline/3-muse-probe', cell=cell, checker='muse', scores_read=not public,
                  selection_sha256=a.digest(Path(selection)), rule=plan.SELECTION['conditions'],
                  inputs=report['cells'], ledger=report['ledger'], **assess(group, rows, grades))
    if target is not None:
        a.write_once(target, result)
    return result


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    phase = parser.add_mutually_exclusive_group(required=True)
    phase.add_argument('--public', action='store_true')
    phase.add_argument('--out', type=Path)
    parser.add_argument('--selection', type=Path, required=True)
    parser.add_argument('review', type=Path)
    args = parser.parse_args()
    print(json.dumps(select(**vars(args)), ensure_ascii=False, indent=1))
