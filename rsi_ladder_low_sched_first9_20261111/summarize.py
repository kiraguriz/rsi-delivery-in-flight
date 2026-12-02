"""What the cell's blocks did, from the public record and the two ledgers. Opens no score file.

Sources: rsi_ladder_v2_20261110.review.collect() (START, PUBLIC_LOCK, GROUP, phase-result, phase*_INTERRUPTED, BLOCK,
LEG, SCHEDULE, TERMINAL, CLEANUP and the names of the ending markers), rsi_ladder_v2_20261110.analyze.ledger() (what
each lane booked on the Luna and Haiku ledgers), and each leg's transport/CAP_TRUNCATIONS.jsonl. Whether an attempt or
an exam succeeded is a score and is not here; that it was graded is.

  python -m rsi_ladder_low_sched_first9_20261111.summarize            prints the summary
  python -m rsi_ladder_low_sched_first9_20261111.summarize --write    also writes PUBLIC_SUMMARY.json beside this file
"""
import argparse
from collections import Counter
import json
from pathlib import Path
import time

from rsi_ladder_v2_20261110 import protocol as c
from rsi_ladder_v2_20261110 import analyze, cell, review
from rsi_ladder_v1_20261109 import protocol as p

HERE = Path(__file__).resolve().parent
SHORT = analyze.SHORT


def lines(path):
    path = Path(path)
    return [json.loads(x) for x in path.read_text().splitlines() if x.strip()] if path.exists() else []


def epoch(utc):
    import calendar
    return calendar.timegm(time.strptime(utc[:19], '%Y-%m-%dT%H:%M:%S'))


def windows(root):
    """{block: (start epoch, end epoch or None)} from a leg's schedule."""
    out = {}
    for e in lines(Path(root) / 'SCHEDULE.jsonl'):
        if e.get('kind') == 'block_start':
            out[e['block']] = [e['epoch'], None]
        elif e.get('kind') == 'block_end':
            out[e['block']][1] = e['epoch']
    return out


def block_at(spans, when):
    for block, (start, end) in spans.items():
        if start <= when and (end is None or when <= end):
            return block


def summarize():
    public = review.collect()
    runs = [x['process'] for x in public['processes']]
    lanes, totals, loose = analyze.ledger(runs)
    roots = review.legs()
    groups = {(g['block'], g['mode']): g for g in public['groups']}
    phases = {(x['block'], x['phase']): x for x in public['phases']}
    spans = {root.name: windows(root) for root in roots.values()}
    cuts = Counter()
    for root in roots.values():
        for e in lines(root / 'transport' / 'CAP_TRUNCATIONS.jsonl'):
            if e.get('kind') in ('cap_truncation', 'cap_truncation_exhausted'):
                block = block_at(spans[root.name], epoch(e['utc']))
                cuts[(block, str(e.get('phase')), e['kind'])] += 1
    resent = Counter()
    for x in public['processes']:
        for e in x['requests_without_result']:
            lane = str(e.get('lane'))
            resent[(int(lane[1:3]) if lane[:1] == 'b' and lane[1:3].isdigit() else None, e.get('kind'), bool(e.get('resent')))] += 1
    blocks = []
    for b in sorted(public['blocks'], key=lambda x: x['block']):
        block, run = b['block'], b['process']
        cost = lambda lane: lanes.get((run, lane), analyze.EMPTY)                        # noqa: E731
        span = spans[run].get(block) or [None, None]
        e = dict(block=block, leg=b['leg'], process=run, finished=b['finished'], order=b.get('order'), whole=b['whole'],
                 clean=b['clean'], pairs=b['pairs'],
                 wall_seconds=round(span[1] - span[0]) if span[0] and span[1] else None)
        rows = [r for r in public['rows'] if r['block'] == block and r['process'] == run and r['started']]

        def exams(part):
            mine = [r for r in rows if r['part'] == part and r['kind'] == 'exam']
            return dict(started=len(mine), graded=sum(bool(r.get('graded')) for r in mine),
                        median_active_seconds=analyze.med(r['active_seconds'] for r in mine),
                        states=dict(Counter(str(r.get('state')) for r in mine)))
        e['none'] = exams('none')
        original = {}
        for name in ('phase1', 'phase2'):
            ph = phases.get((block, name))
            if ph is None:
                continue
            spent = cost(f'b{block:02d}-{name}')
            original[name] = dict(
                ended=ph['ended'], status=ph.get('status'), seconds=ph.get('wall_seconds'),
                detail=ph.get('detail') or (ph.get('reason') if ph.get('status') != 'ready' else None),
                tokens=spent['luna_tokens'] + spent['haiku_tokens'], usd=round(spent['usd'], 3),
                requests_without_result=spent['resent'], unknown_requests=spent['unknown'],
                **{k: ph.get(k) for k in ('projects', 'target_cycles', 'practice_projects', 'machine_ceiling_reached',
                                          'time_limits_inspected') if ph.get(k) is not None})
            original['exams_' + name] = exams(name)
        e['original'] = original
        for name in c.OURS:
            g = groups.get((block, name))
            mine = [r for r in rows if r['part'] == SHORT[name] and r['kind'] == 'attempt']
            if g is None and not mine:
                continue
            writer = cost('writer-' + g['group']) if g else analyze.EMPTY
            total = analyze.add([cost(r['id']) for r in mine] + [writer])
            e[name] = dict(
                attempts_started=len(mine), attempts_graded=sum(bool(r.get('graded')) for r in mine),
                attempt_states=dict(Counter(str(r.get('state')) for r in mine)),
                actor_statuses=dict(Counter(str(r.get('actor_status')) for r in mine)),
                got_note=sum(bool(r.get('note_delivered')) for r in mine),
                practice_seconds=g['practice_seconds'] if g else None, actor_seconds=g['seconds'] if g else None,
                note_ready_seconds=g['note_ready_seconds'] if g else None,
                writer_state=(g.get('writer') or {}).get('state') if g else None,
                tokens=total['luna_tokens'] + total['haiku_tokens'], usd=round(total['usd'], 3),
                requests_without_result=total['resent'], unknown_requests=total['unknown'],
                exams=exams(SHORT[name]))
        e['output_cap_cuts'] = {f'{phase} {kind}': n for (bk, phase, kind), n in sorted(cuts.items()) if bk == block}
        e['luna_requests_without_result'] = {f"{kind} {'resent' if again else 'not resent'}": n
                                             for (bk, kind, again), n in sorted(resent.items(), key=str) if bk == block}
        blocks.append(e)
    pairs = {name: [b['block'] for b in blocks if name in b['pairs']] for name in c.COMPARISONS}
    legs = [dict(leg=x['leg'], process=x['process'], ended=bool(x['terminal'] or x['abandoned']), failure=x['failure'],
                 hours=round((x['elapsed_seconds'] or 0) / 3600, 2), fixes=x['fixes'],
                 blocks=[b['block'] for b in blocks if b['leg'] == x['leg']],
                 luna_usd=round(totals.get((x['process'], 'luna'), {}).get('usd', 0)
                                + totals.get((x['process'], 'luna'), {}).get('unknown_risk_usd', 0), 2),
                 haiku_usd=round(totals.get((x['process'], 'haiku'), {}).get('usd', 0)
                                 + totals.get((x['process'], 'haiku'), {}).get('unknown_risk_usd', 0), 2))
            for x in public['processes']]
    return dict(utc=time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime()), cell_id=public['cell_id'], scores_read=False,
                sources='public record, ledgers and CAP_TRUNCATIONS.jsonl; no score file',
                blocks=blocks, pairs=pairs, pairs_needed=c.PAIRS_STOP, legs=legs,
                hours=round(sum(x['hours'] for x in legs), 2),
                usd=round(sum(x['luna_usd'] + x['haiku_usd'] for x in legs), 2),
                limits=dict(c.CELL_LIMITS, hours=c.CELL_WORK_SECONDS / 3600),
                unknown_requests_without_a_lane=loose)


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--write', action='store_true')
    args = parser.parse_args()
    value = summarize()
    if args.write:
        (HERE / 'PUBLIC_SUMMARY.json').write_text(json.dumps(value, ensure_ascii=False, indent=1) + '\n')
    print(json.dumps(value, ensure_ascii=False, indent=1))
