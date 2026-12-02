"""The pre-registered judgments, from the locked public review, GROUP.json, the shared ledgers and the native scores; the
rest is descriptive. Runs only after the review is locked.

A block counts when, in one attempt, both its groups ended with all eight positions scored and no unknown request (positions
or writer). Group seconds: first start to last Actor end. Group tokens: the eight positions' Luna and Haiku tokens plus the
group's writer requests (known and refused-at-zero calls).
"""
import json
import statistics
from collections import Counter

from opus_medium_note_v1_20261107.analyze import ledger, per_position
from rsiagent_return_v3.records import claim, utc
from . import protocol as p
from .review import LOCK


def scores(row):
    folder = p.OUT_ROOT/row['attempt']/'positions'/row['id']
    state = p.state_of(folder)
    reward = p.read(folder/'RESULT.json')['reward'] if state == 'scored' else None
    second = p.read(folder/'RESULT2.json')['reward'] if (folder/'RESULT2.json').exists() else None
    return state, reward, second


def med(values):
    values = [v for v in values if v is not None]
    return statistics.median(values) if values else None


def analyze():
    review = p.read(p.OUTPUT/LOCK)
    if review['scores_read'] is not False:
        raise RuntimeError('The review must be locked before scores are read')
    attempts = sorted({r['attempt'] for r in review['rows']} | {p.RUN_ID})
    calls = ledger(attempts)
    tokens = per_position(calls)
    rows = []
    for r in review['rows']:
        if not r['started']:
            continue
        state, reward, second = scores(r)
        t = tokens.get(r['id'], {})
        rows.append(dict(r, state=state, reward=reward, reward2=second, luna=t.get('luna', 0), haiku=t.get('haiku', 0),
                         unknown_calls=t.get('unknown', 0)))
    groups = {(g['attempt'], g['group']): g for g in review['groups']}
    blocks, left_out = [], []
    for b in range(1, p.BLOCKS+1):
        chosen = None
        for attempt in attempts:
            mine = {arm: [r for r in rows if r['attempt'] == attempt and r['block'] == b and r['arm'] == arm] for arm in p.ARMS}
            gs = {arm: next((g for (a, _), g in groups.items() if a == attempt and g['block'] == b and g['arm'] == arm), None)
                  for arm in p.ARMS}
            if all(gs.values()) and all(len(mine[a]) == p.GROUP_ATTEMPTS for a in p.ARMS):
                chosen = (attempt, mine, gs)
        if chosen is None:
            left_out.append(dict(block=b, reason='no attempt finished both groups'))
            continue
        attempt, mine, gs = chosen
        entry, problems = dict(block=b, attempt=attempt), []
        for arm in p.ARMS:
            g, rs = gs[arm], mine[arm]
            writer = tokens.get('writer-'+g['group'], {})
            if any(r['state'] != 'scored' for r in rs):
                problems.append(f'{arm}: a position has no native score')
            if any(r['unknown_calls'] for r in rs) or writer.get('unknown') or (g['writer'] or {}).get('state') == 'unknown':
                problems.append(f'{arm}: an unknown request')
            entry[arm] = dict(group=g['group'], seconds=g['seconds'],
                              tokens=sum(r['luna']+r['haiku'] for r in rs)+writer.get('luna', 0)+writer.get('haiku', 0),
                              actor_tokens=sum(r['luna'] for r in rs), checker_tokens=sum(r['haiku'] for r in rs),
                              writer_tokens=writer.get('luna', 0)+writer.get('haiku', 0),
                              successes=sum(r['reward'] == 1 for r in rs),
                              successes_round=[sum(r['reward'] == 1 for r in rs if r['round'] == k) for k in (1, 2)],
                              note=g['note_ready_seconds'] is not None, source_seconds=g['source_seconds'],
                              note_ready_seconds=g['note_ready_seconds'], writer=g['writer'],
                              memory_wait_seconds=g['memory_wait_seconds'])
        if problems:
            left_out.append(dict(block=b, attempt=attempt, reason='; '.join(problems)))
        else:
            blocks.append(entry)
    primary = p.judge(blocks)
    counted = {(e['block'], e['attempt']) for e in blocks}
    used = [r for r in rows if (r['block'], r['attempt']) in counted]
    per_arm = {}
    for arm in p.ARMS:
        rs = [r for r in used if r['arm'] == arm]
        es = [e[arm] for e in blocks]
        def rate(xs):
            return f"{sum(x['reward'] == 1 for x in xs)}/{len(xs)}"
        per_arm[arm] = dict(successes=rate(rs), round_one=rate([r for r in rs if r['round'] == 1]),
            round_two=rate([r for r in rs if r['round'] == 2]),
            got_note_mid_run=rate([r for r in rs if r['delivered'] and not r['delivered_on_first_request']]),
            got_note_at_start=rate([r for r in rs if r['delivered_on_first_request']]),
            never_got_note=rate([r for r in rs if not r['delivered']]),
            uses_note=sum(bool(r['uses_note_after_delivery']) for r in rs),
            groups_with_note=sum(e['note'] for e in es), median_group_seconds=med(e['seconds'] for e in es),
            median_group_tokens=med(e['tokens'] for e in es),
            tokens=dict(actor=sum(e['actor_tokens'] for e in es), checker=sum(e['checker_tokens'] for e in es),
                        writer=sum(e['writer_tokens'] for e in es)),
            median_source_seconds=med(e['source_seconds'] for e in es),
            median_note_ready_seconds=med(e['note_ready_seconds'] for e in es),
            memory_wait_seconds=sum(e['memory_wait_seconds'] for e in es),
            median_position_seconds=med(r['active_seconds'] for r in rs),
            median_first_check=med(r['first_check_seconds'] for r in rs),
            statuses=dict(Counter(str(r['actor_status']) for r in rs)),
            stop_refusals=sum(r['stop_refusals'] for r in rs),
            second_grading=dict(graded=sum(r['reward2'] is not None for r in rs),
                                agree=sum(r['reward2'] == r['reward'] for r in rs if r['reward2'] is not None)))
    more_l = sum(e['L']['successes'] > e['R']['successes'] for e in blocks)
    more_r = sum(e['R']['successes'] > e['L']['successes'] for e in blocks)
    descriptive = dict(successes_by_block=dict(l_more=more_l, r_more=more_r, tied=len(blocks)-more_l-more_r,
                                               p=p.sign_p(more_l, more_r)))
    value = dict(utc=utc(), review_sha256=p.sha(p.OUTPUT/LOCK), primary=primary, reading=p.READINGS[primary['reading']],
        blocks=blocks, left_out=left_out, per_arm=per_arm, descriptive=descriptive,
        ledger={k: dict(calls=len(v), states={s: sum(c['state'] == s for c in v) for s in {c['state'] for c in v}},
                        tokens=sum(c['tokens'] or 0 for c in v if c['state'] in ('known', 'rejected')),
                        estimated_usd=round(sum(c['usd'] or 0 for c in v if c['state'] in ('known', 'rejected')), 4),
                        unknown_risk_usd=round(sum(c['reserved'] or 0 for c in v if c['state'] not in ('known', 'rejected')), 4))
                for k, v in calls.items()})
    claim(p.OUTPUT/'ANALYSIS.json', value)
    return value


if __name__ == '__main__':
    out = analyze()
    print(json.dumps({k: out[k] for k in ('primary', 'reading', 'per_arm', 'descriptive', 'left_out', 'ledger')},
                     ensure_ascii=False, indent=1, default=str))
