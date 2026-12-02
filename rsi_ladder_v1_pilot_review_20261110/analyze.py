"""The pilot's descriptive summary: the locked public review, the two ledgers and the native scores.

Runs only after the review is locked. One block, so every figure is a description, not a judgment.
Per part: what the practice cost (wall time, tokens, estimated cash) and how the four exams after it went.
"""
import json
import sqlite3
import statistics
import time
from collections import Counter

from . import HERE, LEDGERS, PARTS, PROCESSES, REVIEW, ROOT, read


def reward(row, name='grading'):
    path = ROOT / row['process'] / 'positions' / row['id'] / name / 'SCORE.json'
    if not path.exists():
        return None
    return (read(path).get('rewards') or {}).get('reward')


def ledger():
    """{lane: {luna/haiku: tokens, usd, requests, unknown}} and each provider's totals per process."""
    lanes, totals = {}, {}
    marks = ','.join('?' * len(PROCESSES))
    for provider, path in LEDGERS.items():
        with sqlite3.connect(path.as_uri() + '?mode=ro', uri=True) as db:
            rows = db.execute('SELECT run_id,operation,state,actual_tokens,estimated_usd,reserved_usd,receipt FROM calls '
                              f'WHERE run_id IN ({marks})', PROCESSES).fetchall()
        for run_id, operation, state, tokens, usd, reserved, receipt in rows:
            r = json.loads(receipt or '{}')
            usage = r.get('usage') or {}
            known = state in ('known', 'rejected')
            for key, bucket in (((run_id, r.get('lane')), lanes), ((run_id, provider), totals)):
                t = bucket.setdefault(key, dict(luna_tokens=0, haiku_tokens=0, usd=0., requests=0, unknown=0,
                                                unknown_risk_usd=0., haiku_cache_read=0, haiku_input=0))
                if known:
                    t[provider + '_tokens'] += tokens or 0
                    t['usd'] += usd or 0
                    t['requests'] += not operation.endswith('count_tokens')
                    if provider == 'haiku' and usage:
                        t['haiku_cache_read'] += usage.get('cache_read_input_tokens') or 0
                        t['haiku_input'] += sum(usage.get(k) or 0 for k in (
                            'input_tokens', 'cache_read_input_tokens', 'cache_creation_input_tokens'))
                else:
                    t['unknown'] += 1
                    t['unknown_risk_usd'] += reserved or 0
    return lanes, totals


def add(items):
    out = dict(luna_tokens=0, haiku_tokens=0, usd=0., requests=0, unknown=0)
    for t in items:
        for key in out:
            out[key] += t[key]
    out['usd'] = round(out['usd'], 4)
    return out


def med(values):
    values = [v for v in values if v is not None]
    return round(statistics.median(values)) if values else None


def analyze():
    review = read(REVIEW)
    if review['scores_read'] is not False:
        raise RuntimeError('The review must be locked before scores are read')
    lanes, totals = ledger()
    empty = dict(luna_tokens=0, haiku_tokens=0, usd=0., requests=0, unknown=0)
    rows = []
    for r in review['rows']:
        if r['started']:
            cost = lanes.get((r['process'], r['id']), empty)
            rows.append(dict(r, reward=reward(r) if r['graded'] else None, reward2=reward(r, 'grading2'),
                             **{k: cost[k] for k in empty}))
    seconds = {(s['process'], s['section']): s['seconds'] for s in review['sections']}
    groups = {g['group'][4:]: g for g in review['groups']}
    phases = {p['phase']: p for p in review['phases']}
    parts = {}
    for part, label in PARTS.items():
        attempts = [r for r in rows if r['part'] == part and r['kind'] == 'attempt']
        exams = [r for r in rows if r['part'] == part and r['kind'] == 'exam']
        entry = dict(label=label)
        process = (attempts or exams or [dict(process=None)])[0]['process']
        if part in ('phase1', 'phase2'):
            ph = phases.get(part)
            process = process or (ph or {}).get('process')
            entry['practice'] = dict(
                ended=(ph or {}).get('ended'), status=(ph or {}).get('status'), projects=(ph or {}).get('projects'),
                seconds=round((ph or {}).get('wall_seconds') or 0) or None,
                **add(v for (run, lane), v in lanes.items() if lane == 'b01-' + part)) if ph else None
        elif attempts:
            g = groups[part]
            writer = lanes.get((process, 'writer-b01-' + part), empty)
            graded = [r for r in attempts if r['reward'] is not None]
            entry['practice'] = dict(
                seconds=round(g['seconds']), note_ready_seconds=round(g['note_ready_seconds']) if g['note_ready_seconds'] else None,
                source_position=g['source_position'], early_items=g['early_items'],
                attempts=len(attempts), graded=len(graded), successes=sum(r['reward'] == 1 for r in graded),
                successes_by_round={str(k): f"{sum(r['reward'] == 1 for r in graded if r['round'] == k)}/"
                                            f"{sum(r['round'] == k for r in graded)}" for k in (1, 2)},
                got_note=sum(bool(r['note_delivered']) for r in attempts),
                successes_with_note=f"{sum(r['reward'] == 1 for r in graded if r['note_delivered'])}/"
                                    f"{sum(bool(r['note_delivered']) for r in graded)}",
                statuses=dict(Counter(str(r['actor_status']) for r in attempts)),
                median_active_seconds=med(r['active_seconds'] for r in attempts),
                **add([r for r in attempts] + [writer]), writer_tokens=writer['luna_tokens'] + writer['haiku_tokens'])
        if exams:
            graded = [r for r in exams if r['reward'] is not None]
            entry['exams'] = dict(
                seconds=round(seconds.get((process, part + ' exams')) or 0) or None,
                exams=len(exams), graded=len(graded), successes=sum(r['reward'] == 1 for r in graded),
                with_memory=sum(bool(r['memory']) for r in exams),
                statuses=dict(Counter(str(r['actor_status']) for r in exams)),
                median_active_seconds=med(r['active_seconds'] for r in exams),
                second_grading_agrees=f"{sum(r['reward2'] == r['reward'] for r in graded if r['reward2'] is not None)}/"
                                      f"{sum(r['reward2'] is not None for r in graded)}",
                **add(exams))
        if len(entry) > 1:
            parts[part] = entry
    value = dict(utc=time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime()), pilot=True, judgments='none in a pilot',
                 parts=parts,
                 ledger={f'{run} {provider}': dict(
                     requests=t['requests'], tokens=t[provider + '_tokens'], estimated_usd=round(t['usd'], 4),
                     unknown=t['unknown'], unknown_risk_usd=round(t['unknown_risk_usd'], 4),
                     **(dict(cache_read_share=round(t['haiku_cache_read'] / t['haiku_input'], 3) if t['haiku_input'] else None)
                        if provider == 'haiku' else {})) for (run, provider), t in sorted(totals.items())},
                 processes=review['processes'], rows=rows)
    (HERE / 'ANALYSIS.json').write_text(json.dumps(value, ensure_ascii=False, indent=1) + '\n')
    return value


if __name__ == '__main__':
    out = analyze()
    print(json.dumps({k: out[k] for k in ('parts', 'ledger')}, ensure_ascii=False, indent=1))
