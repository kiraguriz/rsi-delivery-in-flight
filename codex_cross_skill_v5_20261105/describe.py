"""Descriptive times read from public records after the scores; not part of any gate.

When each counted position first had a login prompt (S: the end of its first run of the skill; N: the first program whose
output shows the prompt), and how long a verifier container stayed after its last step, before it was released.
"""
import json
import os
import re
from datetime import datetime
from pathlib import Path
from statistics import median
from . import protocol as p

PROMPT = re.compile(r'localhost login:')


def seconds(utc):
    return datetime.fromisoformat(utc.replace('Z', '+00:00')).timestamp()


def login_prompt(root, start, arm):
    for folder in sorted((root/'actor').glob('iter_*')):
        program = next(iter(folder.glob('program.*')), None)
        if program is None or not (folder/'trace_meta.json').exists():
            continue
        code = program.read_text()
        if arm == 'S':
            if re.search(r'peer-skill/run\.sh\s+--|bash /opt/peer-skill/run\.sh\s*$', code, re.M):
                return os.path.getmtime(folder/'trace_meta.json')-start, folder.name
            continue
        if PROMPT.search((folder/'trace.txt').read_text(errors='replace')):
            return os.path.getmtime(folder/'trace_meta.json')-start, folder.name
    return None, None


def main():
    runs = {i: p.STOPPED_RUN_ID for i in (1, 2, 3)} | {i: p.RUN_ID for i in (6, 7, 8)}
    rows = []
    for pair, run in runs.items():
        for arm in ('N', 'S'):
            root = p.BASE/run/'positions'/f'p{pair}-{arm}'
            start = p.read(root/'START.json')['epoch']
            login, program = login_prompt(root, start, arm)
            first = root/'FIRST_SUBMISSION.json'
            first = p.read(first)['epoch']-start if first.exists() else float(p.ACTOR_SECONDS)
            steps = [os.path.getmtime(x)-start for x in (root/'actor').glob('iter_*/verify*.json')]
            events = [json.loads(x) for x in (root/'CONTAINERS.jsonl').read_text().splitlines()]
            released = [seconds(e['utc'])-start for e in events if e.get('kind') == 'released' and 'verifier' in e.get('name', '')]
            rows.append(dict(position=f'p{pair}-{arm}', pair=pair, arm=arm, login_prompt_seconds=login, login_prompt_program=program,
                             first_submission_seconds=first, after_prompt_seconds=None if login is None else first-login,
                             verifier_container_left_seconds=released[0]-max(steps) if steps and released else None))
    summary = {}
    for arm in ('N', 'S'):
        use = [r for r in rows if r['arm'] == arm]
        summary[arm] = dict(login_prompt_median=median(r['login_prompt_seconds'] for r in use),
                            after_prompt_median=median(r['after_prompt_seconds'] for r in use))
    value = dict(rows=rows, summary=summary, read_after_scores=True, in_any_gate=False)
    (p.HERE/'DESCRIPTIVE_TIMES.json').write_text(json.dumps(value, ensure_ascii=False, indent=1))
    print(json.dumps(summary))
    for r in rows:
        print(r['position'], r['login_prompt_program'], round(r['login_prompt_seconds']), round(r['first_submission_seconds']),
              round(r['after_prompt_seconds']), None if r['verifier_container_left_seconds'] is None else round(r['verifier_container_left_seconds']))


if __name__ == '__main__':
    main()
