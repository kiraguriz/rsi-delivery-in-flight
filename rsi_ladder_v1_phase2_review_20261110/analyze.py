"""The measurement's descriptive summary: the locked public review, the two ledgers and the native scores of the two
sets of exams. Runs only after the review is locked; written once. One block: descriptions, no judgment.
"""
import json
import os

from rsi_ladder_v2_20261110 import analyze as cell_analyze, cell
from . import BLOCK, HERE, PROCESS, REVIEW, ROOT


def analyze():
    review = cell.read(REVIEW)
    if review['scores_read'] is not False:
        raise RuntimeError('The review must be locked before scores are read')
    lanes, totals, loose = cell_analyze.ledger([PROCESS])
    rows = []
    for r in review['rows']:
        if r['started']:
            cost = lanes.get((PROCESS, r['id']), cell_analyze.EMPTY)
            rows.append(dict(r, reward=cell_analyze.reward(ROOT, r) if r['graded'] else None,
                             reward2=cell_analyze.reward(ROOT, r, 'grading2'), **{k: cost[k] for k in cell_analyze.EMPTY}))
    phases = {x['phase']: x for x in review['phases']}
    out = {}
    for name in ('phase1', 'phase2'):
        cost = lanes.get((PROCESS, f'b{BLOCK:02d}-{name}'), cell_analyze.EMPTY)
        exams = [r for r in rows if r['part'] == name and r['kind'] == 'exam']
        scored = [r for r in exams if r['reward'] is not None]
        out[name] = dict(
            practice=dict(phases.get(name) or {}, luna_tokens=cost['luna_tokens'], haiku_tokens=cost['haiku_tokens'],
                          usd=round(cost['usd'], 4), requests=cost['requests'], unknown=cost['unknown']),
            exams=dict(exams=len(exams), scored=len(scored), successes=sum(r['reward'] == 1 for r in scored),
                       statuses=[str(r['actor_status']) for r in exams],
                       active_seconds=[round(r['active_seconds'] or 0) for r in exams],
                       median_active_seconds=cell_analyze.med(r['active_seconds'] for r in exams),
                       second_grading_agrees=sum(r['reward2'] == r['reward'] for r in scored if r['reward2'] is not None),
                       **cell_analyze.add(exams)))
    value = dict(measurement=PROCESS, judgments='none: one block', parts=out,
                 phase2_under_a_ceiling=review['phase2_under_a_ceiling'],
                 ledger={f'{run} {provider}': dict(
                     requests=t['requests'], tokens=t[provider + '_tokens'], estimated_usd=round(t['usd'], 4),
                     unknown=t['unknown'], unknown_risk_usd=round(t['unknown_risk_usd'], 4),
                     **(dict(cache_read_share=round(t['haiku_cache_read'] / t['haiku_input'], 3) if t['haiku_input'] else None)
                        if provider == 'haiku' else {})) for (run, provider), t in sorted(totals.items())},
                 unknown_requests_without_a_lane=loose, rows=rows)
    fd = os.open(HERE / 'ANALYSIS.json', os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o644)       # written once
    with os.fdopen(fd, 'w') as f:
        json.dump(value, f, ensure_ascii=False, indent=1)
    return value


if __name__ == '__main__':
    value = analyze()
    print(json.dumps({k: value[k] for k in ('parts', 'phase2_under_a_ceiling', 'ledger')}, ensure_ascii=False, indent=1))
