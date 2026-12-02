"""Read only six named public Actor traces and existing public audit fields.

Never opens provider REQUEST/OUTCOME/RECEIPT, grading, reference solutions or tests.
Actor transcripts contain action-normalized assistant content, not raw reasoning.
"""
import hashlib
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
BASE = Path('/Volumes/Apple/ResearchRuntime/terminal-bench-v1/opus-budget2/positions')
IDS = ('b01-sync-r2-m60','b04-on_finish-r2-m60','b03-sync-r1-m15',
       'b01-sync-r1-m15','b03-live-r2-m15','b04-sync-r1-m15')


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def build():
    old = json.loads((ROOT/'rsi_share_budget_comparison_20261101/AUDIT.json').read_text())
    outcomes = {r['id']: r for r in old['rows']}
    rows = []
    hashes = {}
    for identity in IDS:
        root = BASE/identity/'actor'
        result = root/'result.json'
        hashes[str(result)] = sha(result)
        row = dict(id=identity, outcome=outcomes[identity], actor_result=json.loads(result.read_text()), inspections=[])
        for path in sorted(root.glob('iter_*/verify2.json')):
            hashes[str(path)] = sha(path)
            record = json.loads(path.read_text())
            row['inspections'].append(dict(iteration=path.parent.name, verdict=record['verdict'],
                                           findings=record.get('findings','')))
        actions = []
        transcript = root/'transcript.json'
        hashes[str(transcript)] = sha(transcript)
        for message in json.loads(transcript.read_text())['messages']:
            if message['role'] != 'assistant':
                continue
            try:
                action = json.loads(message['content'])
            except (json.JSONDecodeError,TypeError):
                # Deliberately do not preserve unparsed assistant text.
                continue
            if set(action) not in ({'program'},{'done'},{'ask'},{'look'}):
                continue
            actions.append(action)
        row['public_action_sequence'] = actions
        rows.append(row)
    frozen = {}
    for name in ('rsi_share_v17','rsi_share_v19'):
        path = ROOT/name/'FREEZE.json'
        files = json.loads(path.read_text())['files']
        mismatch = [name for name, expected in files.items() if not Path(name).is_file() or sha(name)!=expected]
        frozen[path.parent.name] = dict(files=len(files),mismatches=mismatch,freeze_sha256=sha(path))
    return dict(scope='Six named public normalized Actor action traces/check reports; reward alignment from existing AUDIT only',
                no_private_reasoning_or_hidden_grader_read=True, positions=rows,source_sha256=hashes,old_freezes=frozen)


if __name__ == '__main__':
    report = build()
    (HERE/'PUBLIC_REVIEW.json').write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n')
    print(json.dumps(dict(positions=len(report['positions']),old_freezes=report['old_freezes']),ensure_ascii=False))
