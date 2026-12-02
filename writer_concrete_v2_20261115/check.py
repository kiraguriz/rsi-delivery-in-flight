"""Zero models: both concreteness checks on every writer reply the finished runs recorded; writes CHECK.json once.

For each reply: what the run decided (rejected as not concrete, rejected for another reason, accepted), what the old
check says now (it must agree with the run), and what the widened check says. Reads only the writer's own records
(PUBLIC_INPUT.json, RESULT.json, NOTE_REJECTED.json) and the source attempt's public files; never a score.

    python -m writer_concrete_v2_20261115.check
"""
import json
from pathlib import Path

from rsiagent_return_v3.records import claim, utc
from opus_live_round_v1_20261109 import writer
from . import ORIGINAL, OLD_REASON, problem, source_specifics, specifics, activate

HERE = Path(__file__).resolve().parent
RUNTIME = Path('/Volumes/Apple/ResearchRuntime')
RUNS = sorted(RUNTIME.glob('effort-ladder-v1/rsi-ladder-*')) + sorted(RUNTIME.glob('bline-v1/rsi-bline-*'))


def replies(run):
    for group in sorted((run / 'notes').glob('*')):
        source = group / 'SOURCE.json'
        if not source.exists():
            continue
        source_id = json.loads(source.read_text())['source']
        for folder in sorted((group / 'writer').glob('*'), key=lambda x: int(x.name)):
            result = folder / 'RESULT.json'
            if not result.exists():
                continue
            rejected = folder / 'NOTE_REJECTED.json'
            yield dict(run=run.name, group=group.name, reply=int(folder.name),
                       source=run / 'positions' / source_id,
                       instruction=json.loads((folder / 'PUBLIC_INPUT.json').read_text())['source_instruction'],
                       text=json.loads(result.read_text())['raw_public_text'],
                       recorded=json.loads(rejected.read_text())['reason'] if rejected.exists() else None)


def main(out=HERE / 'CHECK.json'):
    activate()
    rows = []
    for run in RUNS:
        if 'admission' in run.name or not (run / 'notes').exists():
            continue
        for r in replies(run):
            own = source_specifics(r['source'], r['instruction'])
            writer.concrete = ORIGINAL['concrete']    # the old check, exactly as the run had it
            old_reason = ORIGINAL['problem'](r['text'], own.numbers)
            activate()
            new_reason = problem(r['text'], own)
            note = None
            try:
                note = json.loads(r['text']).get('note')
            except (ValueError, AttributeError):
                pass
            rows.append(dict(
                run=r['run'], group=r['group'], reply=r['reply'],
                recorded='accepted' if r['recorded'] is None else
                         'not concrete' if r['recorded'].startswith(OLD_REASON) else 'other: ' + r['recorded'][:80],
                old_agrees=(old_reason is None) == (r['recorded'] is None),
                new='accepted' if new_reason is None else
                    'not concrete' if new_reason.startswith(OLD_REASON) else 'other',
                specifics=specifics(note, own) if isinstance(note, str) else None))
    count = lambda **kw: sum(all(x[k] == v for k, v in kw.items()) for x in rows)
    value = dict(
        utc=utc(), model_calls=0, scores_read=False, runs=sorted({x['run'] for x in rows}), replies=len(rows),
        old_check_agrees_with_runs=all(x['old_agrees'] for x in rows),
        accepted_then_accepted_now=count(recorded='accepted', new='accepted'),
        accepted_then_rejected_now=count(recorded='accepted', new='not concrete'),
        not_concrete_then_accepted_now=count(recorded='not concrete', new='accepted'),
        not_concrete_then_and_now=count(recorded='not concrete', new='not concrete'),
        rows=rows)
    claim(out, value)
    return value


if __name__ == '__main__':
    v = main()
    print(json.dumps({k: v[k] for k in v if k != 'rows'}, ensure_ascii=False, indent=1))
    for x in v['rows']:
        if x['recorded'] != 'accepted':
            print(x['run'], x['group'], x['reply'], x['recorded'], '->', x['new'], x['specifics'])
