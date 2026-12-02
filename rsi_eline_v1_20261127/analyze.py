"""Join frozen public reviews and booked requests first. Only the final step opens native scores."""
import argparse
from collections import Counter
import fcntl
from functools import partial
import statistics
import json
import math
import os
from pathlib import Path
from rsi_bline_v2_20261118.analyze import (digest, indexed, native_score,
                                             position_table, read, write_once)

from . import accounting, budget, evidence, judgment as j, plan

HERE = Path(__file__).resolve().parent
ATTEMPTS = 8
PUBLIC = 'PUBLIC_REVIEW.json'


def validate_cell(cell, review, lock, lock_hash):
    point = plan.POINTS[cell]
    if (lock.get('schema') != 'rsi-eline/1-lock' or lock.get('cell_id') != cell
            or lock.get('judgment') != j.RULE or lock['block'].get('assignment') != plan.ASSIGNMENT
            or lock['block'].get('seed_label_format') != plan.SEED_FORMAT
            or lock.get('drive_order') != list(plan.DRIVE_ORDER)
            or lock.get('predictions') != list(plan.PREDICTIONS)
            or lock['cell'].get('blocks') != point['blocks']):
        raise ValueError(f'{cell}: frozen cell or judgment differs')
    if any(lock['cell'].get(k) != v for k, v in point.items()):
        raise ValueError(f'{cell}: frozen point differs from plan')
    schedule = lock['block']['order']
    if schedule != list(map(list, plan.schedule(cell))) or lock['block']['group_attempts'] != ATTEMPTS:
        raise ValueError(f'{cell}: unexpected frozen design')
    processes = indexed(review['processes'], lambda p: p['process'])
    if not processes:
        raise ValueError(f'{cell}: no locked process')
    for name, p in processes.items():
        if name != plan.run_id(cell, p['leg']) or not (p['terminal'] or p['abandoned']):
            raise ValueError(f'{cell}: unexpected or unfinished process {name}')
        if p.get('lock_sha256') != lock_hash and (p.get('lock_sha256') is not None or
                                                  any(b['process'] == name for b in review['blocks'])):
            raise ValueError(f'{name}: runtime lock digest differs')
    blocks = indexed(review['blocks'], lambda b: b['block'])
    for number, b in blocks.items():
        if number not in range(1, len(schedule) + 1) or b['process'] not in processes:
            raise ValueError(f'{cell}: invalid block {number}')
        if b['leg'] != processes[b['process']]['leg']:
            raise ValueError(f'{cell}: block {number} attributed to the wrong leg')
        frozen = schedule[number - 1]
        if (b['finished'] or b.get('order') is not None) and b.get('order') != frozen:
            raise ValueError(f'{cell} block {number}: actual order differs from frozen order')
        starts = b.get('groups_started_order')
        if starts is None or starts != (frozen if b['finished'] else frozen[:len(starts)]):
            raise ValueError(f'{cell} block {number}: group start events differ from frozen order')
    groups = indexed(review['groups'], lambda g: (g['block'], g['mode']))
    rows = indexed(review['rows'], lambda r: (r['block'], r['part'], r['n']))
    for (number, mode), g in groups.items():
        if (number not in blocks or mode not in schedule[number - 1] or g['process'] != blocks[number]['process']
                or g['group'] != f'b{number:02d}-{plan.SHORT[mode]}'):
            raise ValueError(f'{cell}: group outside its block')
    for (number, short, n), r in rows.items():
        if (number not in blocks or short not in [plan.SHORT[m] for m in schedule[number - 1]]
                or r['process'] != blocks[number]['process'] or r['id'] != f'b{number:02d}-{short}-a{n}'
                or n not in range(1, ATTEMPTS + 1) or r['kind'] != 'attempt'):
            raise ValueError(f'{cell}: position outside its block')
    for number, block in blocks.items():
        group = groups.get((number, plan.SPLIT))
        if (block['groups_started_order'] and not group
                or block['clean'].get(plan.SPLIT) != bool(group and group['clean'])
                or (block['finished'] and not (group and group['finished']))):
            raise ValueError(f'{cell} {number}: block disagrees with its group')
    for (number, mode), group in groups.items():
        mine = [r for (b, part, _), r in rows.items() if b == number and part == plan.SHORT[mode]]
        if (group['has_note'] != (group['note_ready_epoch'] is not None)
                or group['peers'] != evidence.peer_rows(cell, group, mine)
                or group['in_flight_count'] != len(group['peers'])
                or group['reasons'] != evidence.reasons(group, mine) or group['clean'] != (not group['reasons'])):
            raise ValueError(f'{cell} {number}: public split, peers or group eligibility differ')
    if review['summary'] != evidence.summary(review):
        raise ValueError(f'{cell}: locked public summary differs from its blocks or positions')
    return blocks, groups, rows


def load_reviews(folders, locks):
    cells = {}
    for folder in map(Path, folders):
        path = folder / PUBLIC
        review = read(path)
        cell = review['cell_id']
        if cell not in plan.POINTS or cell in cells:
            raise ValueError(f'Unknown or repeated formal-round cell: {cell}')
        if review.get('scores_read') is not False or not review.get('reviewer_comment', '').strip():
            raise ValueError(f'{cell}: expected a locked public review made before reading scores')
        lock_path = Path(locks) / f'LOCK.{cell}.json'
        lock = read(lock_path)
        lock_hash = digest(lock_path)
        blocks, groups, rows = validate_cell(cell, review, lock, lock_hash)
        cells[cell] = dict(review_sha256=digest(path), lock_sha256=lock_hash, review_path=str(path),
                           summary=review['summary'], schedule=lock['block']['order'], processes=[x['process'] for x in review['processes']],
                           known_reply_cuts=[dict(e, process=p['process']) for p in review['processes']
                                             for e in p.get('known_reply_cuts', [])],
                           transport=[p.get('transport', {}) for p in review['processes']],
                           blocks=blocks, groups=groups, rows=rows)
    if not cells:
        raise ValueError('Supply at least one locked public review')
    return {c: cells[c] for c in plan.DRIVE_ORDER if c in cells}


def public_groups(cells, accounts):
    """One record per planned group, including blocks never started. Contains no native outcomes."""
    out = []
    for cell, info in cells.items():
        for number, planned in enumerate(info['schedule'], 1):
            b = info['blocks'].get(number, {})
            for mode in planned:
                short = plan.SHORT[mode]
                group = f'b{number:02d}-{short}'
                key = b.get('process'), group
                g = info['groups'].get((number, mode), {})
                rows = [info['rows'].get((number, short, n)) for n in range(1, ATTEMPTS + 1)]
                rows = [r for r in rows if r and r['started']]
                cost = accounts.groups.get(key, accounting.zero())
                if g and not (math.isclose(g['haiku_usd'], accounts.haiku[key]['usd'], rel_tol=0, abs_tol=1e-12)
                              and math.isclose(g['total_usd'], cost['usd'], rel_tol=0, abs_tol=1e-12)):
                    raise ValueError(f'{cell} {group}: ledger differs from locked group costs')
                complete = g.get('finished', False)
                if complete and mode not in b['groups_started_order']:
                    raise ValueError(f'{cell} {group}: missing group start event')
                peers = [dict(p, **{k: accounts.positions[key[0], p['id']][k] for k in ('tokens', 'tokens_upper')})
                         for p in g.get('peers', [])]
                out.append(dict(cell=cell, block=number, mode=mode, group=group, process=key[0],
                                actual_order=b.get('groups_started_order'), planned=ATTEMPTS, started=len(rows),
                                actor_statuses=dict(Counter(r.get('actor_status') or 'unknown' for r in rows)),
                                finished=complete, clean=g.get('clean', False), reasons=g.get('reasons', ['not started']),
                                seconds=g.get('practice_seconds'), source=g.get('source_position'), peers=peers,
                                note=g.get('has_note', False), ready_seconds=g.get('note_ready_seconds'),
                                ready_epoch=g.get('note_ready_epoch'), writer_replies=g.get('writer_replies', 0),
                                empty_retries=g.get('empty_retries', 0), no_note_reason=g.get('no_note_reason'),
                                cost=cost))
    return out


def prepare(reviews, *, locks=HERE, ledgers=None):
    cells = load_reviews(reviews, locks)
    coverage = dict(supplied=[c for c in plan.DRIVE_ORDER if c in cells],
                    missing=[c for c in plan.DRIVE_ORDER if c not in cells])
    runs = [run for c in cells.values() for run in c['processes']]
    by_run = {(g['process'], g['group']): g for c in cells.values() for g in c['groups'].values()}
    accounts = accounting.ledger(runs, by_run, ledgers)
    groups = public_groups(cells, accounts)
    keys = {(g['process'], g['group']) for g in groups}
    if accounts.groups.keys() - keys:
        raise ValueError('A ledger lane names a group outside its recorded block')
    metadata = {c: dict(task=plan.POINTS[c]['task'],
                        **{k: v[k] for k in ('review_sha256', 'lock_sha256', 'review_path', 'processes',
                                             'known_reply_cuts')})
                for c, v in cells.items()}
    result = dict(coverage=coverage, cells=metadata, ledger=accounting.report(accounts), groups=groups,
                  summary={c: public_summary(c, info, groups, accounts) for c, info in cells.items()})
    return cells, result


def public_summary(cell, info, groups, accounts):
    mine = [g for g in groups if g['cell'] == cell]
    endings = Counter(r.get('ending', 'other') for r in info['rows'].values() if r['started'])
    costs = accounting.zero()
    for run in info['processes']:
        for provider in ('luna', 'haiku'):
            accounting.add(costs, accounts.providers[run, provider])
    transport = Counter()
    for logs in info['transport']:
        transport.update({name: entry['count'] for name, entry in logs.items()})
    return dict(**info['summary'], blocks=len(info['blocks']), groups=len(info['groups']), finished_groups=sum(g['finished'] for g in mine),
                started=sum(g['started'] for g in mine), endings=dict(endings),
                seconds_by_group={g['group']: g['seconds'] for g in mine if g['seconds'] is not None},
                notes=sum(g['ready_epoch'] is not None for g in mine), cost=costs,
                transport=dict(transport), cuts=dict(Counter(e['kind'] for e in info['known_reply_cuts'])))


def position_totals(scored):
    table = position_table(scored)
    for cell in plan.DRIVE_ORDER:
        for mode in plan.PARTS:
            mine = sorted((g for g in scored if g['cell'] == cell and g['mode'] == mode), key=lambda g: g['block'])
            if not mine:
                planned = ATTEMPTS * plan.POINTS[cell]['blocks']
                table.setdefault(cell, {})[mode] = dict(planned=planned, started=0, successes=0, known_failures=0,
                    unknown=0, not_started=planned, cost=accounting.zero(), blocks=list(range(1, planned//ATTEMPTS+1)),
                    started_blocks=[], actor_statuses={}, right_by_actor_status={})
            row = table[cell][mode]
            row.update(groups_started=sum(g['actual_order'] is not None and mode in g['actual_order'] for g in mine),
                       groups_finished=sum(g['finished'] for g in mine), scored=row['started']-row['unknown'],
                       successes_by_block=[g['successes'] if g['started'] else None for g in mine]
                                          if mine else [None] * plan.POINTS[cell]['blocks'],
                       seconds=sum(g['seconds'] or 0 for g in mine),
                       measured_groups=sum(g['seconds'] is not None for g in mine),
                       note_groups=sum(g['note'] for g in mine), source_correct=sum(g['source_score'] == 1 for g in mine))
    return table


def analyze(out, reviews, *, locks=HERE, ledgers=None, data=budget.OUT_ROOT, score=native_score,
            score2=partial(native_score, grading='grading2')):
    target = Path(out) / 'ANALYSIS.json'
    if target.exists():
        raise FileExistsError(target)
    cells, public = prepare(reviews, locks=locks, ledgers=ledgers)
    for cell in plan.DRIVE_ORDER:
        uncovered = plan.runs(cell, data) - set(cells.get(cell, {}).get('processes', ()))
        if uncovered:
            raise ValueError(f'Missing locked public review for {sorted(uncovered)}')
    # Serialize score access for concurrent invocations targeting this result directory.
    # The directory descriptor is released by the OS even when a process dies.
    target.parent.mkdir(parents=True, exist_ok=True)
    directory = os.open(target.parent, os.O_RDONLY | os.O_DIRECTORY)
    try:
        fcntl.flock(directory, fcntl.LOCK_EX)
        if target.exists():
            raise FileExistsError(target)
        result = scored_analysis(cells, public, data, score, score2)
        write_once(target, result)
        return result
    finally:
        os.close(directory)


def scored_analysis(cells, public, data, score, score2):
    grades = {}
    agreement = dict(both_scored=0, disagreements=[], missing_grades=[])
    for cell, info in cells.items():
        for r in info['rows'].values():
            if r['started']:
                first, second = score(data, r), score2(data, r)
                grades[r['process'], r['id']] = first, second
                if first is not None and second is not None:
                    agreement['both_scored'] += 1
                    if first != second:
                        agreement['disagreements'].append(dict(cell=cell, process=r['process'], id=r['id'],
                                                               first=first, second=second))
                else:
                    agreement['missing_grades'].append(dict(cell=cell, process=r['process'], id=r['id'],
                                                           first=first, second=second))
    scored, peers = [], []
    clusters = {cell: [] for cell in cells}
    for group in public['groups']:
        cell = group['cell']
        rows = [r for (block, _, _), r in cells[cell]['rows'].items() if block == group['block'] and r['started']]
        rewards = {r['id']: grades[r['process'], r['id']][0] for r in rows}
        source = rewards.get(group['source'])
        cluster = []
        for p in group['peers']:
            first, second = grades.get((group['process'], p['id']), (None, None))
            z = int(p['arm'] == 'deliver')
            if p['ended_before_ready']:
                # Not working when the note was ready (judgment.RULE['excluded']): no outcome in either step.
                peer = dict(p, cell=cell, clean=group['clean'], score=None, second_score=None, source_score=source,
                            best=None, worst=None, remaining_seconds=None, recorded_score=first,
                            recorded_second_score=second, recorded_remaining_seconds=p['remaining_seconds'])
            else:
                peer = dict(p, cell=cell, clean=group['clean'], score=first, second_score=second, source_score=source,
                            best=z if first is None else first, worst=1-z if first is None else first)
            cluster.append(peer)
            peers.append(peer)
        if group['clean']:
            clusters[cell].append(cluster)
        arms = Counter(p['arm'] for p in cluster)
        scored.append(dict(**group, successes=sum(r==1 for r in rewards.values()),
                           known_failures=sum(r==0 for r in rewards.values()), unknown=sum(r is None for r in rewards.values()),
                           source_score=source, right_by_actor_status=dict(Counter(r.get('actor_status') or 'unknown'
                           for r in rows if rewards[r['id']] == 1)), in_flight=len(cluster),
                           deliver=arms['deliver'], withhold=arms['withhold']))
    timing = j.time_step(clusters)
    first = j.readings(j.first_step(clusters), timing)
    alternate = j.readings(j.first_step(clusters, 'second_score'), timing)
    agreement['same_reading'] = first['reading'] == alternate['reading']
    eligible = [p for p in peers if p['clean'] and not p['ended_before_ready']]
    sensitivity = {field: j.first_step(clusters, field) for field in ('best', 'worst')}
    table = position_totals(scored)
    writers = [g for g in scored if g['finished'] or g['started'] or g['mode'] in (g['actual_order'] or [])]
    retried = [g for g in writers if g['empty_retries']]
    return dict(schema='rsi-eline/1-analysis', rule=j.RULE, coverage=public['coverage'], public=public,
                first_grade=first, second_grade=alternate, grade_agreement=agreement, peers=peers,
                ended_before_ready=[dict(cell=p['cell'], id=p['id'], arm=p['arm'], clean=p['clean'])
                                    for p in peers if p['ended_before_ready']],
                descriptive=describe(eligible), sensitivity=sensitivity, all_positions=table, scored_groups=scored,
                historical=historical(table), implied_group_gain=group_gains(clusters, first['first']),
                writer=dict(empty_retried_groups=len(retried), note_after_retry=sum(g['note'] for g in retried),
                            no_note_groups=sum(not g['note'] for g in writers),
                            no_note_reasons=dict(Counter(g['no_note_reason'] or 'unfinished' for g in writers if not g['note']))))


def proportion(peers):
    scored = [p['score'] for p in peers if p['score'] is not None]
    return dict(n=len(peers), scored=len(scored), correct=sum(scored), proportion=statistics.mean(scored) if scored else None)


def describe(peers):
    sides = {a: [p for p in peers if p['arm'] == a] for a in j.ARMS}
    tokens = {}
    for key in ('tokens', 'tokens_upper'):
        means = {a: statistics.mean(p[key] for p in side) if side else None for a, side in sides.items()}
        tokens[key] = dict(**means, ratio=means['deliver']/means['withhold'] if means['deliver'] is not None
                           and means['withhold'] else None)
    return dict(actual_receipt=dict(deliver_received=proportion([p for p in sides['deliver'] if p['received']]),
                                    withhold=proportion(sides['withhold'])),
                endings={a: {status: proportion([p for p in side if p['actor_status'] == status])
                             for status in {p['actor_status'] for p in side}} for a, side in sides.items()},
                tokens=tokens, source_post_hoc={label: {a: proportion([p for p in side if p['source_score'] == score])
                                                for a, side in sides.items()}
                                                for label, score in [('correct', 1), ('wrong', 0), ('unknown', None)]})


def group_gains(clusters, first):
    """Descriptive projection including clean groups with no in-flight peers."""
    out = {}
    for cell, groups in clusters.items():
        diff = first['per_cell'].get(cell, {}).get('effect')
        size = statistics.mean(sum(not p['ended_before_ready'] for p in g) for g in groups) if groups else None
        out[cell] = dict(mean_in_flight=size, peer_rate_difference=diff,
                         implied_extra_correct_per_group=diff * size if diff is not None and size is not None else None)
    return out


def historical(table):
    # Published whole-position totals only. Never open an earlier round's score files.
    earlier = [('B', (39, 61), (51, 56)), ('D', (19, 48), (29, 48)), ('D', (30, 56), (34, 62))]
    out = {}
    for cell, (line, new, immediate) in zip(plan.DRIVE_ORDER, earlier, strict=True):
        current = table[cell][plan.SPLIT]
        out[cell] = dict(earlier_round=line, new_only_correct_started=list(new), on_finish_correct_started=list(immediate),
                         split_correct_started=[current['successes'], current['started']],
                         split_unknown=current['unknown'], earlier_on_finish_unknown=4 if cell=='e1-low-chess' else 0)
    return dict(description='Published whole-group positions across rounds, descriptive only.', cells=out)


if __name__ == '__main__':
    if 'CLINE_CELL' in os.environ:
        plan.require_runnable(os.environ['CLINE_CELL'])
    parser = argparse.ArgumentParser()
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument('--out', type=Path)
    mode.add_argument('--public', action='store_true')
    parser.add_argument('reviews', type=Path, nargs='+')
    args = parser.parse_args()
    if args.public:
        print(json.dumps(prepare(args.reviews)[1]['summary'], ensure_ascii=False, indent=1))
    else:
        print(analyze(args.out, args.reviews)['first_grade']['text'])
