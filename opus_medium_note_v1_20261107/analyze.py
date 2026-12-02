"""The pre-registered judgments, from the locked public review and the native scores; the rest is descriptive.

Runs only after the review is locked (PUBLIC_REVIEW.json, scores_read false). For each planned (task, pair, arm) it uses the
instance that reached its own end (a replacement stands in for a position a run-level stop cut off). The first grading is
the score; the second is reported beside it.
"""
import json
import sqlite3
import statistics
from collections import Counter

from rsiagent_return_v3.records import claim, utc
from . import protocol as p
from .review import LOCK


def ledger(run_ids):
    out = {}
    for provider, path in p.LEDGERS.items():
        with sqlite3.connect(path.as_uri()+'?mode=ro', uri=True) as db:
            rows = db.execute('SELECT run_id,operation,state,actual_tokens,estimated_usd,reserved_usd,receipt FROM calls WHERE run_id IN (%s)'
                              % ','.join('?'*len(run_ids)), run_ids).fetchall()
        calls = []
        for run_id, op, state, tokens, usd, reserved, receipt in rows:
            try:
                position = json.loads(receipt or '{}').get('position')
            except ValueError:
                position = None
            calls.append(dict(run_id=run_id, operation=op, state=state, tokens=tokens, usd=usd, reserved=reserved, position=position))
        out[provider] = calls
    return out


def per_position(calls):
    totals = {}
    for provider, rows in calls.items():
        for c in rows:
            t = totals.setdefault(c['position'], dict(luna=0, haiku=0, unknown=0))
            if c['state'] in ('known', 'rejected') and c['tokens'] is not None:
                t[provider] += c['tokens']
            elif c['state'] not in ('known', 'rejected'):
                t['unknown'] += 1
    return totals


def finals(rows):
    """{(task, pair, arm): public row} for the instance that reached its own end; positions never ended are absent."""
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
        out[(r['task'], r['pair'], r['arm'])] = dict(r, reward=reward, reward2=second, unscored_reason=None if state == 'scored'
            else next((n for n in ('INTERRUPTED_UNKNOWN', 'INTERRUPTED_DOCKER', 'GRADE_FAILED') if (folder/(n+'.json')).exists()), None))
    return out


def describe(group, tokens):
    def med(key):
        values = [x[key] for x in group if x.get(key) is not None]
        return statistics.median(values) if values else None
    scored = [x for x in group if x['reward'] is not None]
    return dict(positions=len(group), scored=len(scored), successes=sum(x['reward'] == 1 for x in scored),
        median_first_check=med('first_check_seconds'), median_active=med('active_seconds'), median_actor=med('actor_seconds'),
        stopped=sum(x['actor_status'] == 'stopped' for x in group), statuses=dict(Counter(str(x['actor_status']) for x in group)),
        stop_refusals=sum(x['stop_refusals'] for x in group),
        second_grading=dict(graded=sum(x['reward2'] is not None for x in scored),
                            agree=sum(x['reward2'] == x['reward'] for x in scored if x['reward2'] is not None)),
        tokens=dict(luna=sum(tokens.get(x['id'], {}).get('luna', 0) for x in group),
                    haiku=sum(tokens.get(x['id'], {}).get('haiku', 0) for x in group)),
        checker_passed=sum('pass' in x['checker_verdicts'] for x in group))


def analyze():
    review = p.read(p.OUTPUT/LOCK)
    if review['scores_read'] is not False:
        raise RuntimeError('The review must be locked before scores are read')
    gate = next((p.read(r/'GATE.json') for r in p.attempts_before()+[p.OUTPUT] if (r/'GATE.json').exists()), None)
    found = finals(review['rows'])
    run_ids = sorted({r['attempt'] for r in review['rows']} | {p.RUN_ID})
    calls = ledger(run_ids)
    tokens = per_position(calls)

    limit = p.task(p.MJCF)['actor_seconds']
    mjcf_pairs = []
    for i in range(1, p.PAIRS_STAGE1+1):
        n, m = found.get((p.MJCF, i, 'N')), found.get((p.MJCF, i, 'M'))
        if n and m and n['reward'] is not None and m['reward'] is not None:
            mjcf_pairs.append(dict(pair=i, n_check=n['first_check_seconds'], m_check=m['first_check_seconds'],
                                   n_reward=n['reward'], m_reward=m['reward']))
    mjcf = p.judge_mjcf(mjcf_pairs, limit)
    mjcf['pairs_detail'] = mjcf_pairs

    sched_pairs, triplets = [], []
    for i in range(1, p.PAIRS_STAGE1+p.PAIRS_STAGE2+1):
        n, m = found.get((p.SCHED, i, 'N')), found.get((p.SCHED, i, 'M'))
        if n and m and n['reward'] is not None and m['reward'] is not None:
            sched_pairs.append((n['reward'], m['reward']))
        e = found.get((p.SCHED, i, 'E'))
        if i <= p.PAIRS_STAGE1 and n and m and e and None not in (n['reward'], m['reward'], e['reward']):
            triplets.append((n['reward'], m['reward'], e['reward']))
    if gate is None or gate['decision'] != 'continue':
        sched = dict(verdict='gate_'+(gate['decision'] if gate else 'never_reached'), gate=gate,
                     stage1_pairs=sched_pairs)
    else:
        sched = dict(p.judge_sched(sched_pairs), gate=gate)
    arm_e = p.judge_e(triplets, sched['verdict'])

    groups = {}
    for (name, pair, arm), r in found.items():
        groups.setdefault(f'{p.SHORT[name]}-{arm}', []).append(r)
    value = dict(utc=utc(), review_sha256=p.sha(p.OUTPUT/LOCK), gate=gate,
        primary={p.MJCF: mjcf, p.SCHED: sched}, arm_e=arm_e,
        adoption={k: v['verdict'] for k, v in review['adoption'].items()},
        groups={k: describe(v, tokens) for k, v in sorted(groups.items())},
        unscored=[dict(id=r['id'], reason=r['unscored_reason']) for r in found.values() if r['reward'] is None],
        not_ended=[r['id'] for r in review['rows'] if r['started'] and (p.OUT_ROOT/r['attempt']/'positions'/r['id']/'RESULT.json').exists() is False
                   and p.state_of(p.OUT_ROOT/r['attempt']/'positions'/r['id']) == 'cut_off'],
        ledger={k: dict(calls=len(v), states=dict(Counter(c['state'] for c in v)),
                        tokens=sum(c['tokens'] or 0 for c in v if c['state'] in ('known', 'rejected')),
                        estimated_usd=round(sum(c['usd'] or 0 for c in v if c['state'] in ('known', 'rejected')), 4),
                        unknown_risk_usd=round(sum(c['reserved'] or 0 for c in v if c['state'] not in ('known', 'rejected')), 4))
                for k, v in calls.items()},
        writer_tokens={k: tokens.get(k, {}) for k in ('writer-sched', 'writer-mjcf')},
        rows=[dict(r, reward=found.get((r['task'], r['pair'], r['arm']), {}).get('reward')
                   if found.get((r['task'], r['pair'], r['arm']), {}).get('id') == r['id'] else None,
                   tokens=tokens.get(r['id'])) for r in review['rows']])
    claim(p.OUTPUT/'ANALYSIS.json', value)
    return value


if __name__ == '__main__':
    out = analyze()
    print(json.dumps({k: out[k] for k in ('gate', 'primary', 'arm_e', 'adoption', 'groups', 'unscored', 'ledger')},
                     ensure_ascii=False, indent=1, default=str))
