"""The pre-registered judgment, from the locked public review and the native scores; the rest is descriptive.

Runs only after the review is locked. For each planned (pair, arm) it uses the instance that reached its own end. The first
grading is the score; the second is reported beside it.
"""
import json

from opus_medium_note_v1_20261107.analyze import ledger, per_position, describe
from rsiagent_return_v3.records import claim, utc
from . import protocol as p
from .review import LOCK


def finals(rows):
    out = {}
    for r in rows:
        if not r['started'] or not r.get('ended'):
            continue
        folder = p.OUT_ROOT/r['attempt']/'positions'/r['id']
        state = p.state_of(folder)
        if state == 'cut_off':
            continue
        reward = p.read(folder/'RESULT.json')['reward'] if state == 'scored' else None
        second = p.read(folder/'RESULT2.json')['reward'] if (folder/'RESULT2.json').exists() else None
        out[(r['pair'], r['arm'])] = dict(r, reward=reward, reward2=second, unscored_reason=None if state == 'scored'
            else next((n for n in ('INTERRUPTED_UNKNOWN', 'INTERRUPTED_DOCKER', 'GRADE_FAILED') if (folder/(n+'.json')).exists()), None))
    return out


def analyze():
    review = p.read(p.OUTPUT/LOCK)
    if review['scores_read'] is not False:
        raise RuntimeError('The review must be locked before scores are read')
    found = finals(review['rows'])
    run_ids = sorted({r['attempt'] for r in review['rows']} | {p.RUN_ID})
    calls = ledger(run_ids)
    tokens = per_position(calls)
    pairs = []
    for i in range(1, p.PAIRS+1):
        n, m = found.get((i, 'N')), found.get((i, 'M'))
        if n and m and n['reward'] is not None and m['reward'] is not None:
            pairs.append((n['reward'], m['reward']))
    groups = {arm: [r for (i, a), r in found.items() if a == arm] for arm in ('N', 'M')}
    value = dict(utc=utc(), review_sha256=p.sha(p.OUTPUT/LOCK), primary=p.judge(pairs),
        adoption=review['adoption']['verdict'], groups={k: describe(v, tokens) for k, v in groups.items()},
        unscored=[dict(id=r['id'], reason=r['unscored_reason']) for r in found.values() if r['reward'] is None],
        ledger={k: dict(calls=len(v), states={s: sum(c['state'] == s for c in v) for s in {c['state'] for c in v}},
                        tokens=sum(c['tokens'] or 0 for c in v if c['state'] in ('known', 'rejected')),
                        estimated_usd=round(sum(c['usd'] or 0 for c in v if c['state'] in ('known', 'rejected')), 4),
                        unknown_risk_usd=round(sum(c['reserved'] or 0 for c in v if c['state'] not in ('known', 'rejected')), 4))
                for k, v in calls.items()},
        writer_tokens=tokens.get('writer-sched', {}),
        pairs_detail=[dict(pair=i, N=found.get((i, 'N'), {}).get('reward'), M=found.get((i, 'M'), {}).get('reward'))
                      for i in range(1, p.PAIRS+1)])
    claim(p.OUTPUT/'ANALYSIS.json', value)
    return value


if __name__ == '__main__':
    out = analyze()
    print(json.dumps({k: out[k] for k in ('primary', 'adoption', 'groups', 'unscored', 'ledger', 'pairs_detail')},
                     ensure_ascii=False, indent=1, default=str))
