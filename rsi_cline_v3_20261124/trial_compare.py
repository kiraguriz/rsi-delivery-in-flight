"""Compare one Muse trial to every started matching historical group, before grading."""
import argparse
import json
from pathlib import Path
import re
from statistics import median

from . import accounting, analyze, budget, plan


def declarations(data, row):
    pos = Path(data) / row['process'] / 'positions' / row['id']
    path = pos / 'transport/luna/EVENTS.jsonl'
    if not path.exists():
        return None, None
    submitted = 0
    with path.open() as stream:
        for line in stream:
            event = json.loads(line)
            if (event['kind'], event.get('role'), event.get('function')) == ('framework_action', 'target', 'done'):
                submitted += 1
    approved = 0
    # A checks marker identifies a declaration turn. Read only the public verdict field
    # written first by ArtifactSink.save_verify2; the rest includes a transcript.
    for checks in (pos / 'actor').glob('iter_*/checks.json'):
        verdict = checks.with_name('verify2.json')
        if verdict.is_file():
            with verdict.open('rb', buffering=0) as stream:
                first = stream.readline(8) + stream.readline(96)
            match = re.fullmatch(rb'\s*\{\s*"verdict":\s*"([^"]+)",\s*', first)
            if not match:
                raise ValueError(f'Unrecognized public verdict header: {verdict}')
            approved += match[1] == b'pass'
    if approved > submitted:
        raise ValueError(f'{path}: more checker passes than declarations')
    return submitted, approved

def summarize(cell, info, group, accounts, data, first_score):
    key = group['process'], group['group']
    checker = plan.POINTS[cell]['checker']
    cost = accounts.checker[key]
    rows = [r for r in info['rows'].values() if r['started'] and r['process'] == key[0]
            and r['id'].rsplit('-', 1)[0] == key[1]]
    counts = [declarations(data, r) for r in rows]
    missing = [r['id'] for r, (n, _) in zip(rows, counts) if n is None]
    accepted = [(r, n) for r, (_, n) in zip(rows, counts) if n]
    cuts = {e['request_id'] for e in info['known_reply_cuts'] if e['provider'] == checker and e['process'] == key[0]}
    out = dict(process=key[0], group=key[1], started=len(rows), finished=group.get('finished', False),
               submitted=None if missing else sum(n for n, _ in counts),
               approved=None if missing else sum(n for _, n in accepted), missing_action_logs=missing,
               gave_up=sum(r.get('ending') == 'gave_up' for r in rows),
               limit=sum(r.get('ending') == 'limit' for r in rows),
               note=group.get('note_ready_epoch') is not None, ready_seconds=group.get('note_ready_seconds'),
               checker_usd=cost['usd'], checker_requests=cost['requests'],
               output_cuts=len((cuts & accounts.checker_ids[key]) | accounts.checker_cuts[key]),
               unknown_requests=accounts.checker_without_result[key])
    if first_score is not None:
        grades = [first_score(data, r) for r, _ in accepted]
        out.update(approved_positions=None if missing else len(accepted),
                   approved_correct=None if missing else grades.count(1),
                   approved_score_unknown=None if missing else grades.count(None))
    return out


def compare(trial, historical, *, first_score=None, data=budget.OUT_ROOT, locks=analyze.HERE, ledgers=None):
    cells = analyze.load_reviews([trial, historical], locks)
    trials = set(cells) & plan.TRIALS.keys()
    if len(trials) != 1 or plan.EIG not in cells:
        raise ValueError('Supply a Muse trial and the historical largest-eigenval cell')
    cell = trials.pop()
    mode = plan.TRIALS[cell]
    runs = [run for info in cells.values() for run in info['processes']]
    index = {(g['process'], g['group']): g for info in cells.values() for g in info['groups'].values()}
    accounts = accounting.ledger(runs, index, ledgers)
    analyze.public_groups(cells, accounts)  # Reconcile locked group costs before optional grading.

    def groups(name):
        return [summarize(name, cells[name], g, accounts, data, first_score)
                for (_, arm), g in sorted(cells[name]['groups'].items()) if arm == mode]

    sample = groups(cell)
    if len(sample) != 1:
        raise ValueError('Expected one started Muse trial group')
    old = groups(plan.EIG)
    metrics = [k for k in sample[0] if k not in ('process', 'group', 'missing_action_logs')]
    ranges = {}
    for k in metrics:
        values = [g[k] for g in old if g[k] is not None]
        ranges[k] = dict(n=len(values), min=min(values), median=median(values), max=max(values)) if values else dict(n=0)
    return dict(trial=cell, mode=mode, scores_read=first_score is not None,
                muse=sample[0], haiku_groups=old, haiku_ranges=ranges)


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('trial', type=Path)
    parser.add_argument('historical', type=Path)
    parser.add_argument('--first-score', action='store_true')
    args = parser.parse_args()
    print(json.dumps(compare(args.trial, args.historical, first_score=analyze.native_score if args.first_score else None),
                     ensure_ascii=False, indent=1))
