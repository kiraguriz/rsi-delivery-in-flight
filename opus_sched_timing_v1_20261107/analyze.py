"""The pre-registered judgments, from the locked public review and the native scores; the rest is descriptive.

Runs only after the review is locked. For each planned (block, arm) it uses the instance that reached its own end.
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
        out[(r['block'], r['arm'])] = dict(r, reward=reward, reward2=second)
    return out


def pairs(found, a, b):
    out = []
    for i in range(1, p.BLOCKS+1):
        x, y = found.get((i, a)), found.get((i, b))
        if x and y and x['reward'] is not None and y['reward'] is not None:
            out.append((x['reward'], y['reward']))
    return out


def analyze():
    review = p.read(p.OUTPUT/LOCK)
    if review['scores_read'] is not False:
        raise RuntimeError('The review must be locked before scores are read')
    found = finals(review['rows'])
    calls = ledger(sorted({r['attempt'] for r in review['rows']} | {p.RUN_ID}))
    tokens = per_position(calls)
    primary = p.judge({k: pairs(found, a, b) for k, (a, b) in p.COMPARISONS.items()})
    rate = {}
    for arm in p.ARMS:
        scored = [r for (i, a), r in found.items() if a == arm and r['reward'] is not None]
        rate[arm] = sum(r['reward'] == 1 for r in scored)/len(scored) if scored else None
    span = (rate['D0']-rate['N']) if None not in (rate['D0'], rate['N']) else None
    groups = {}
    for arm in p.ARMS:
        rs = [r for (i, a), r in found.items() if a == arm]
        g = describe(rs, tokens)
        got = [r for r in rs if r['delivered'] and r['reward'] is not None]
        missed = [r for r in rs if not r['delivered'] and r['reward'] is not None]
        g.update(rate=rate[arm], delivered=len([r for r in rs if r['delivered']]),
                 success_if_delivered=f"{sum(r['reward'] == 1 for r in got)}/{len(got)}",
                 success_if_not_delivered=f"{sum(r['reward'] == 1 for r in missed)}/{len(missed)}",
                 uses_shapes=sum(r['uses_shapes_after_delivery'] for r in rs),
                 recovery_share=((rate[arm]-rate['N'])/span) if span and rate[arm] is not None else None)
        groups[arm] = g
    descriptive = {f'{a}_vs_{b}': p.compare(pairs(found, a, b)) for a, b in
                   (('D300', 'N'), ('D0', 'D300'), ('D300', 'D600'), ('D0', 'N'))}
    value = dict(utc=utc(), review_sha256=p.sha(p.OUTPUT/LOCK), primary=primary, reading=p.READINGS[primary['reading']],
        groups=groups, descriptive=descriptive,
        unscored=[dict(id=r['id']) for r in found.values() if r['reward'] is None],
        ledger={k: dict(calls=len(v), states={s: sum(c['state'] == s for c in v) for s in {c['state'] for c in v}},
                        tokens=sum(c['tokens'] or 0 for c in v if c['state'] in ('known', 'rejected')),
                        estimated_usd=round(sum(c['usd'] or 0 for c in v if c['state'] in ('known', 'rejected')), 4),
                        unknown_risk_usd=round(sum(c['reserved'] or 0 for c in v if c['state'] not in ('known', 'rejected')), 4))
                for k, v in calls.items()},
        blocks_detail=[{arm: found.get((i, arm), {}).get('reward') for arm in p.ARMS} | dict(block=i) for i in range(1, p.BLOCKS+1)])
    claim(p.OUTPUT/'ANALYSIS.json', value)
    return value


if __name__ == '__main__':
    out = analyze()
    print(json.dumps({k: out[k] for k in ('primary', 'reading', 'groups', 'descriptive', 'unscored', 'ledger')},
                     ensure_ascii=False, indent=1, default=str))
