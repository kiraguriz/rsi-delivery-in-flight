"""Zero models: this check and writer_concrete_v2_20261115 on every writer reply the B and C lines' runs recorded.

Those runs all ran with writer_concrete_v2_20261115. For each reply: what the run decided (accepted, rejected as not
concrete, rejected for another reason), what v2 says now (it must agree with the run) and what this check says. Reads
only the writer's own records (PUBLIC_INPUT.json, RESULT.json, NOTE_REJECTED.json) and the source attempt's public
files; never a score. Writes CHECK.json once.

    python -m writer_concrete_v3_20261124.check
"""
import json
from pathlib import Path

from rsiagent_return_v3.records import claim, utc
import writer_concrete_v2_20261115 as v2
from writer_concrete_v2_20261115.check import replies
from . import activate, problem, source_specifics, specifics

HERE = Path(__file__).resolve().parent
RUNTIME = Path('/Volumes/Apple/ResearchRuntime')
RUNS = sorted(RUNTIME.glob('bline-v2/rsi-*')) + sorted(RUNTIME.glob('cline-v1/rsi-cline[12]-*'))


def verdict(reason):
    return 'accepted' if reason is None else 'not concrete' if reason.startswith(v2.OLD_REASON) else 'other'


def main(out=HERE / 'CHECK.json'):
    rows = []
    for run in RUNS:
        if 'admission' in run.name or not (run / 'notes').exists():
            continue
        for r in replies(run):
            v2.activate()
            before = v2.problem(r['text'], v2.source_specifics(r['source'], r['instruction']))
            activate()
            own = source_specifics(r['source'], r['instruction'])
            now = problem(r['text'], own)
            note = None
            try:
                note = json.loads(r['text']).get('note')
            except (ValueError, AttributeError):
                pass
            rows.append(dict(run=r['run'], group=r['group'], reply=r['reply'], recorded=verdict(r['recorded']),
                             v2=verdict(before), v3=verdict(now),
                             specifics=specifics(note, own) if isinstance(note, str) else None))
    count = lambda **kw: sum(all(x[k] == v for k, v in kw.items()) for x in rows)
    value = dict(
        utc=utc(), model_calls=0, scores_read=False, runs=sorted({x['run'] for x in rows}), replies=len(rows),
        v2_agrees_with_runs=all(x['v2'] == x['recorded'] for x in rows),
        accepted_then_accepted_now=count(recorded='accepted', v3='accepted'),
        accepted_then_rejected_now=sum(x['recorded'] == 'accepted' and x['v3'] != 'accepted' for x in rows),
        not_concrete_then_accepted_now=count(recorded='not concrete', v3='accepted'),
        not_concrete_then_and_now=count(recorded='not concrete', v3='not concrete'),
        other_then_and_now=count(recorded='other', v3='other'),
        rows=rows)
    claim(out, value)
    return value


if __name__ == '__main__':
    v = main()
    print(json.dumps({k: v[k] for k in v if k != 'rows'}, ensure_ascii=False, indent=1))
    for x in v['rows']:
        if x['recorded'] != 'accepted' or x['v3'] != 'accepted':
            print(x['run'], x['group'], x['reply'], x['recorded'], '->', x['v3'], x['specifics'])
