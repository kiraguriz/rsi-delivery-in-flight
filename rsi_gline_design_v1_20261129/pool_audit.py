"""Write POOL_AUDIT.json: how the G-line candidate pool follows from the four written rules.

Run from 10_rsiagent_self_improvement with the system python3 (standard library only). Reads only public task
metadata, the shared exclusion list, plan files of earlier packages, the Luna ledger (read-only, receipts only) and
folder names under the runtime root. It reads no scores, no tests, no reference solutions and no keys.
"""
import json
import os
import random
import sqlite3
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
RUNTIME = Path('/Volumes/Apple/ResearchRuntime')
LUNA_LEDGER = RUNTIME / 'cpa-platform-v1/usage.sqlite3'
SEED = 20261129
TIME_LIMIT = 1800
EARLIER = [  # packages whose Luna runs went ahead (screens, probes, cells); a mention in their plan files counts
    'opus_effort_screen_v1_20261106', 'task_screen_max_v1_20261115', 'task_screen_bline_v2_20261118',
    'task_screen_bline_v2b_20261119', 'rsi_bline_v2_20261118', 'rsi_cline_v1_20261123', 'rsi_cline_v2_20261124',
]


def text_of(folder):
    out = []
    for name in sorted(os.listdir(folder)):
        path = folder / name
        if path.is_file() and path.suffix in ('.py', '.json') and path.stat().st_size < 5_000_000:
            out.append(path.read_text(errors='ignore'))
    return '\n'.join(out)


def main():
    inventory = json.loads((ROOT / 'opus_static_value_20261102/TASK_METADATA_INVENTORY.json').read_text())
    exclusions = json.loads((ROOT / 'cleanup_followup_20261103/TASK_EXCLUSIONS.json').read_text())
    excluded = set(exclusions['security']['tasks']) | set(exclusions['bio']['tasks'])
    tested_1105 = set(json.loads((ROOT / 'opus_new_task_screen_design_20261105/PUBLIC_EVIDENCE.json').read_text())
                      ['tested_under_current_settings'])
    plans = {name: text_of(ROOT / name) for name in EARLIER}

    rows = []
    for row in sorted(inventory['rows'], key=lambda r: r['task']):
        task = row['task']
        entry = dict(task=task, cpu=row['cpu'], memory=row['memory'], agent_seconds=row['agent_seconds'],
                     tags=row['tags'])
        if task in excluded:
            entry['out'] = 'rule 1: shared exclusion list'
        elif row['cpu'] != 1 or float(row['memory'].rstrip('G')) > 2 or row['agent_seconds'] > TIME_LIMIT:
            entry['out'] = 'rule 2: resources or time limit'
        else:
            seen = (['opus_new_task_screen_design_20261105 tested_under_current_settings'] if task in tested_1105
                    else []) + [name for name, text in plans.items() if task in text]
            if seen:
                entry['out'] = 'rule 3: done by Luna before'
                entry['evidence'] = seen
            elif 'no-verified-solution' in row['tags']:
                entry['out'] = 'rule 4: tagged no-verified-solution'
            else:
                entry['out'] = None
        rows.append(entry)

    pool = sorted(r['task'] for r in rows if r['out'] is None)
    order = list(pool)
    random.Random(SEED).shuffle(order)

    receipts = {task: 0 for task in pool}
    named_runs, all_runs, calls = set(), set(), 0
    names = [r['task'] for r in inventory['rows']]
    with sqlite3.connect(f'file:{LUNA_LEDGER}?mode=ro', uri=True) as db:
        for run, receipt in db.execute('SELECT run_id, receipt FROM calls'):
            calls += 1
            all_runs.add(run)
            if any(name in receipt for name in names):
                named_runs.add(run)
            for task in pool:
                if task in receipt:
                    receipts[task] += 1
    folders = {task: [] for task in pool}
    for base, dirs, _ in os.walk(RUNTIME / 'terminal-bench-v1'):
        depth = Path(base).relative_to(RUNTIME).parts
        if len(depth) >= 6:
            dirs[:] = []
            continue
        for d in dirs:
            for task in pool:
                if d == task:
                    folders[task].append(str(Path(base, d).relative_to(RUNTIME)))

    report = dict(
        schema='rsi-gline/1-pool-audit',
        rules=['not on the shared exclusion list (security, bio)',
               'task resources: 1 CPU, memory <= 2G, time limit <= 1800 s',
               'never done by Luna in this research (no mention in the 11/05 tested list or in the plan files of '
               'the later screens, probes and cells listed in earlier_packages)',
               'not tagged no-verified-solution'],
        earlier_packages=EARLIER,
        counts=dict(inventory=len(rows), after_rule_1=sum(r['out'] != 'rule 1: shared exclusion list' for r in rows),
                    after_rule_2=sum(r['out'] not in ('rule 1: shared exclusion list',
                                                      'rule 2: resources or time limit') for r in rows),
                    pool=len(pool)),
        seed=SEED, order=order,
        pool_checks=dict(
            luna_ledger_calls=calls, luna_ledger_runs=len(all_runs), runs_with_any_task_name_in_receipts=len(named_runs),
            receipt_hits=receipts, runtime_folders_named_after_task=folders,
            note='Only a minority of ledger receipts carry a task name, so zero hits there is supporting, not '
                 'complete, evidence. Folders named after a task are fetched task folders, not attempt folders.'),
        tasks=rows)
    out = HERE / 'POOL_AUDIT.json'
    if out.exists() and '--force' not in sys.argv:
        raise SystemExit('POOL_AUDIT.json exists')
    out.write_text(json.dumps(report, ensure_ascii=False, indent=1) + '\n')
    print(json.dumps(dict(report['counts'], order=order, receipt_hits=receipts, folders=folders), ensure_ascii=False))


if __name__ == '__main__':
    main()
