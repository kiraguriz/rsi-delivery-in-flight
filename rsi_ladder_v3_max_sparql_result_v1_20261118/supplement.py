"""Additions to v3-max-sparql's summary promised on 2026-11-17 (astra_review_check_v1_20261117), computed after the lock
and after ANALYSIS.json was written. Nothing locked is changed; the output goes to SUPPLEMENT.json.

  started    every started position by part and kind: started, scored, successes (the denominators of the whole cell)
  original   each block's original: how each phase ended, its wall seconds up to that end, tokens and USD on its lanes
  block_3    the locked judgments again with block 3's three finished groups counted (its original's Phase 2 broke)

    LADDER_CELL=v3-max-sparql LADDER_LEG=8 python -B -m rsi_ladder_v3_max_sparql_result_v1_20261118.supplement
"""
from collections import defaultdict
import copy
from datetime import datetime
import json
from pathlib import Path

from rsi_ladder_v3_20261113 import protocol as p  # noqa: F401  (binds v2's modules to v3's protocol)
from rsi_ladder_v2_20261110 import analyze as a

HERE = Path(__file__).resolve().parent
RUNS = Path('/Volumes/Apple/ResearchRuntime/effort-ladder-v1')


def utc(text):
    return datetime.fromisoformat(text.replace('Z', '+00:00')).timestamp()


def started_table(rows):
    out = defaultdict(lambda: dict(started=0, scored=0, successes=0))
    for r in rows:
        if not r['started']:
            continue
        t = out[f"{r['part']} {r['kind']}"]
        t['started'] += 1
        t['scored'] += r['reward'] is not None
        t['successes'] += r['reward'] == 1
    return dict(sorted(out.items()))


def original_table(review, lanes):
    ended = {(x['block'], x['phase']): x for x in review['phases']}
    out = {}
    for b in sorted(review['blocks'], key=lambda x: x['block']):
        block, run = b['block'], b['process']
        root = RUNS / run / 'blocks' / f'b{block:02d}' / 'original'
        if not root.exists():
            out[block] = dict(ran=False)
            continue
        entry = dict(ran=True, process=run)
        for phase in ('phase1', 'phase2'):
            start = root / phase / 'START.json'
            if not start.exists():
                continue
            x = ended.get((block, phase), {})
            stop = root / f'{phase}_INTERRUPTED.json'
            failure = RUNS / run / 'FAILURE.json'
            if x.get('wall_seconds') is not None:
                seconds, how = x['wall_seconds'], x.get('status')
            elif stop.exists():
                s = json.loads(stop.read_text())
                seconds = utc(s['utc']) - utc(json.loads(start.read_text())['utc'])
                how = (s.get('known') or {}).get('which') or (s.get('known') or {}).get('kind') or s.get('error')
            elif failure.exists():
                seconds = utc(json.loads(failure.read_text())['utc']) - utc(json.loads(start.read_text())['utc'])
                how = 'cut by the end of the leg'
            else:                                          # leg 1: the host froze; its last record ends it
                last = next(x['abandoned']['last_record_epoch'] for x in review['processes'] if x['process'] == run)
                seconds = last - utc(json.loads(start.read_text())['utc'])
                how = 'cut by the host freeze'
            cost = lanes.get((run, f'b{block:02d}-{phase}'), a.EMPTY)
            entry[phase] = dict(ended=how, seconds=round(seconds, 1),
                                tokens=cost['luna_tokens'] + cost['haiku_tokens'], usd=round(cost['usd'], 4),
                                unknown=cost['unknown'])
        out[block] = entry
    return out


def with_block_3(review, rows, lanes):
    changed = copy.deepcopy(review)
    for b in changed['blocks']:
        if b['block'] == 3:
            b['finished'] = True
            b['clean'] = dict(none=True, original=False, on_finish=True, live=True, round=True)
    blocks = a.entries(changed, rows, lanes)
    three = next(b for b in blocks if b['block'] == 3)
    judged = a.c.judge(blocks)
    keep = lambda j: dict(primary={v: dict(reading=j['primary'][v]['reading'],
                                           time=j['primary'][v]['time'].get('ratio'),
                                           tokens=j['primary'][v]['tokens'].get('ratio'),
                                           same_exams=j['primary'][v]['same_exams'])
                                   for v in ('on_finish', 'live')},
                          ablation=dict(reading=j['ablation']['reading'], pairs=j['ablation']['pairs'],
                                        time=j['ablation']['time'], successes=j['ablation']['successes']))
    return dict(block_3={k: three.get(k) for k in ('none', 'on_finish', 'live', 'round', 'left_out')},
                counted=keep(judged))


def main():
    review = json.loads((HERE / a.NAME).read_text())
    analysis = json.loads((HERE / 'ANALYSIS.json').read_text())
    rows = analysis['rows']
    lanes, _, _ = a.ledger([x['process'] for x in review['processes']])
    value = dict(started=started_table(rows), original=original_table(review, lanes),
                 block_3=with_block_3(review, rows, lanes))
    (HERE / 'SUPPLEMENT.json').write_text(json.dumps(value, ensure_ascii=False, indent=1, default=str))
    print(json.dumps(value, ensure_ascii=False, indent=1, default=str))


if __name__ == '__main__':
    main()
