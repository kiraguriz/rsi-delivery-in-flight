"""Read the two native grades only after every pilot review and its actual legs have been sealed."""
from pathlib import Path
from rsi_bline_v2_20261118.analyze import native_score
from rsiagent_return_v3.records import utc
from . import analyze, budget, plan, records


def counts(rows):
    return dict(positions=len(rows), known=sum(x is not None for x in rows), correct=sum(x == 1 for x in rows))


def summarize(cell, review, data, score):
    attempts = []
    groups = review['groups']
    group = groups[0] if groups else {}
    arms = {p['id']: p['arm'] for p in group.get('peers', []) if not p['ended_before_ready']}
    for row in sorted(review['rows'], key=lambda r: r['n']):
        if row['started']:
            values = [score(data, row, grading=k) for k in ('grading', 'grading2')]
            seconds = row.get('active_seconds')
            if seconds is None and row.get('end_epoch') is not None and row.get('start_epoch') is not None:
                seconds = row['end_epoch'] - row['start_epoch']
            attempts.append(dict(id=row['id'], arm=arms.get(row['id']), seconds=seconds,
                                 first=values[0], second=values[1]))
    def grades(rows):
        return {k: counts([r[k] for r in rows]) for k in ('first', 'second')}
    by_id = {r['id']: r for r in attempts}
    def assigned(arm):
        # An interrupted peer may have a registered assignment but no surviving attempt record.
        return grades([by_id.get(rid, dict(first=None, second=None)) for rid, side in arms.items() if side == arm])
    process = next((p for p in review['processes'] if p['process'] == group.get('process')), {})
    def logged(name):
        return sum(row['count'] for row in process.get('transport', {}).get(name, {}).get('by', [])
                   if row['block'] == 1 and row['part'] == 'sx')
    return dict(cell=cell, planned=8, started=len(attempts), grades=grades(attempts),
                assigned={arm: assigned(arm) for arm in ('deliver', 'withhold')},
                registered_assignment={arm: sum(p['arm'] == arm for p in group.get('peers', []))
                                       for arm in ('deliver', 'withhold')},
                roster=group.get('peers', []), attempts=attempts, group_seconds=group.get('seconds'),
                practice_seconds=group.get('practice_seconds'), muse=group.get('muse_usage'),
                haiku_usd=group.get('haiku_usd'), haiku=group.get('haiku_usage'), writer=group.get('writer'),
                no_note_reason=group.get('no_note_reason'),
                count_decisions=process.get('count_decisions', {}), skipped_compactions=logged('COMPACTIONS_SKIPPED.jsonl'), no_tool=logged('MUSE_WITHOUT_TOOL_CALL.jsonl'),
                reasons=group.get('reasons', ['group did not start']),
                processes=[dict(process=p['process'], elapsed_seconds=p['elapsed_seconds'], failure=p.get('failure'),
                                costs=p['cost_by_provider'], muse=p['muse_usage'], transport=p['transport'])
                           for p in review['processes']])


def run(*, root=plan.HERE, data=budget.OUT_ROOT, score=native_score):
    root, data = Path(root), Path(data)
    dest = root / 'results' / 'TRIAL'
    target, marker = dest / 'DEVELOPMENT.json', dest / 'SCORES_READ.json'
    if marker.exists() or target.exists():
        raise FileExistsError('Trial grades have already been opened')
    reviews, hashes = {}, {}
    for cell in plan.TRIALS:
        path = root / 'results' / cell / analyze.PUBLIC
        lock_path = root / f'LOCK.{cell}.json'
        lock, review = records.committed(lock_path), records.committed(path)
        if (review['cell_id'] != cell or review.get('scores_read') is not False
                or not review.get('reviewer_comment', '').strip()
                or not all(p.get('secured') for p in review['processes'])
                or {p['process'] for p in review['processes']} != plan.runs(cell, data)):
            raise ValueError(f'{cell}: expected a committed review of all secured legs')
        analyze.validate_cell(cell, review, lock, records.digest(lock_path))
        if (lock['trial_caps'] != budget.TRIAL_CAPS or lock['actor_provider'] != 'muse'
                or lock['writer_provider'] != 'muse' or lock['checker_provider'] != 'haiku'):
            raise ValueError(f'{cell}: trial transport or limits differ')
        reviews[cell] = review
        hashes[cell] = dict(public=records.digest(path), lock=records.digest(lock_path))
    processes = [p for review in reviews.values() for p in review['processes']]
    total = dict(elapsed_seconds=sum(p['elapsed_seconds'] for p in processes),
                 providers={provider: {key: sum(p['cost_by_provider'][provider][key] for p in processes)
                                       for key in ('requests', 'booked_tokens', 'usd', 'unknown', 'resent')}
                            for provider in ('muse', 'haiku')})
    records.once(marker, dict(utc=utc(), inputs=hashes))
    groups = [summarize(c, r, data, score) for c, r in reviews.items()]
    result = dict(description='H 线改动后的单组开发数据，只作描述。', inputs=hashes,
                  groups=groups, total=total)
    records.once(target, result)
    return target


if __name__ == '__main__':
    print(run())
