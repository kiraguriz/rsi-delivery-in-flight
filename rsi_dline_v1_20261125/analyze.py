"""Join frozen public reviews and booked requests first. Only the final step opens native scores."""
import argparse
from collections import Counter, defaultdict
import fcntl
from functools import partial
import statistics
import json
import math
import os
from pathlib import Path
from rsi_bline_v2_20261118.analyze import (clean_position, digest, indexed, native_score,
                                             position_table, read, write_once)

from . import accounting, budget, judgment as j, plan

HERE = Path(__file__).resolve().parent
ATTEMPTS = 8
PUBLIC = 'PUBLIC_REVIEW.json'


def validate_cell(cell, review, lock, lock_hash):
    point = plan.POINTS[cell]
    if (lock.get('schema') != 'rsi-dline/1-lock' or lock.get('cell_id') != cell
            or lock.get('judgment') != j.RULE or lock.get('kind') != point['kind']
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
    summary = review['summary']
    counts = dict(positions=sum(r['started'] for r in rows.values()),
                  graded=sum(bool(r.get('graded')) for r in rows.values()),
                  blocks_started=list(blocks))
    if any(summary.get(k) != v for k, v in counts.items()):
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
                           schedule=lock['block']['order'], processes=[x['process'] for x in review['processes']],
                           known_reply_cuts=[dict(e, process=p['process']) for p in review['processes']
                                             for e in p.get('known_reply_cuts', [])],
                           transport=[p.get('transport', {}) for p in review['processes']],
                           blocks=blocks, groups=groups, rows=rows)
    if not cells:
        raise ValueError('Supply at least one locked public review')
    return dict(sorted(cells.items()))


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
                states = b.get('attempt_states', {}).get(mode, {})
                reasons = []
                complete = g.get('finished') and len(rows) == ATTEMPTS
                writer_state = (g.get('writer') or {}).get('state')
                clean = bool(complete and writer_state not in ('error', 'unknown') and all(map(clean_position, rows)))
                block_finished = b.get('finished', False)
                if block_finished and b['clean'].get(mode) != clean:
                    raise ValueError(f'{cell} {group}: block clean flag differs from public group and positions')
                if complete and mode not in b['groups_started_order']:
                    raise ValueError(f'{cell} {group}: missing group start event')
                if not complete:
                    reasons.append('incomplete_group')
                if not clean:
                    reasons.append('unclean_group')
                if cost['unknown']:
                    reasons.append('unknown_request')
                if key in accounts.uncertain_groups:
                    reasons.append('unattributed_request_during_practice')
                if g.get('finished') and (cost['tokens'] <= 0 or (g.get('practice_seconds') or 0) <= 0):
                    reasons.append('missing_practice_cost_or_time')
                ready = g.get('note_ready_epoch')
                peers = [r for r in rows if r['id'] != g.get('source_position')]
                running = [r for r in peers if r['running_at_note_ready'] is True]
                received = [r['id'] for r in running if r['note_delivered'] is True]
                delivery = None if ready is None else dict(
                    started_peers=len(peers), running=len(running), running_ids=[r['id'] for r in running],
                    unknown_running=[r['id'] for r in peers if r['running_at_note_ready'] is None],
                    subsequent_request=sum(bool(r['requests_after_note_ready']) for r in running),
                    received=len(received), received_ids=received,
                    unknown_delivery=[r['id'] for r in running if r['note_delivered'] is None])
                out.append(dict(cell=cell, task=plan.POINTS[cell]['task'], block=number, mode=mode, group=group,
                                process=key[0], actual_order=b.get('groups_started_order'), block_finished=block_finished,
                                planned=ATTEMPTS, started=len(rows),
                                actor_statuses=dict(Counter(r.get('actor_status') or 'unknown' for r in rows)),
                                finished=bool(g.get('finished')), positions=[r['id'] for r in rows], seconds=g.get('practice_seconds'),
                                writer_state=writer_state, states=states, haiku_usd=accounts.haiku[key]['usd'],
                                peers_at_ready=g.get('peers_at_ready', []),
                                cost=cost, exclusions=reasons, source=g.get('source_position'), delivery=delivery,
                                ready_seconds=g.get('note_ready_seconds'), ready_epoch=ready,
                                before_note=accounts.before_note.get(key, accounting.zero()) if ready is not None else None))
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
    metadata = {c: dict(task=plan.POINTS[c]['task'], kind=plan.POINTS[c]['kind'],
                        **{k: v[k] for k in ('review_sha256', 'lock_sha256', 'review_path', 'processes',
                                             'known_reply_cuts')})
                for c, v in cells.items()}
    result = dict(coverage=coverage, cells=metadata, ledger=accounting.report(accounts), groups=groups,
                  summary={c: public_summary(c, info, groups, accounts) for c, info in cells.items()})
    return cells, result


def score_groups(cells, groups, grades, index):
    """A crash after the first native grade can prevent the later RESULT marker."""
    started = defaultdict(list)
    for cell, info in cells.items():
        for r in info['rows'].values():
            if not r['started']:
                continue
            value = grades[r['process'], r['id']][index]
            started[cell, r['block'], r['part']].append((r, value))
    out = []
    for g in groups:
        entries = started[g['cell'], g['block'], plan.SHORT[g['mode']]]
        rewards = {r['id']: first for r, first in entries}
        unknown = [rid for rid, reward in rewards.items() if reward is None]
        reasons = list(g['exclusions'])
        if unknown:
            reasons.append('missing_native_score')
        # Only an unknown-request ending may excuse a missing grade in the sensitivity analysis.
        unknown_endings = {r['id'] for r, _ in entries if r['marks'] == ['INTERRUPTED_UNKNOWN']}
        recoverable = (g['cost']['unknown'] > 0 and set(unknown) <= unknown_endings
                       and all(r['id'] in unknown_endings or clean_position(r) for r, _ in entries)
                       and g['writer_state'] != 'error'
                       and set(reasons) <= {'unclean_group', 'unknown_request', 'missing_native_score'})
        receipt = g['delivery']
        delivered = receipt['received_ids'] if receipt else []
        out.append(dict(cell=g['cell'], block=g['block'], mode=g['mode'], actual_order=g['actual_order'],
                        successes=sum(v == 1 for v in rewards.values()), known_failures=sum(v == 0 for v in rewards.values()),
                        unknown=len(unknown), unknown_ids=unknown, rewards=rewards, planned=g['planned'], started=g['started'],
                        actor_statuses=g['actor_statuses'], source=g['source'],
                        source_score=rewards.get(g['source']), finished=g['finished'], note=g['ready_epoch'] is not None,
                        right_by_actor_status=dict(Counter(r.get('actor_status') or 'unknown'
                                                           for r, first in entries if first == 1)),
                        cost=g['cost'], seconds=g['seconds'],
                        tokens=g['cost']['tokens'], tokens_upper=g['cost']['tokens_upper'],
                        exclusions=reasons, sensitivity_eligible=recoverable,
                        received_outcomes=None if receipt is None else dict(received=len(delivered),
                            right=sum(rewards[r] == 1 for r in delivered), unknown=sum(rewards[r] is None for r in delivered))))
    return out


def peer_table(groups, scored):
    rewards = {(g['cell'], g['block'], g['mode']): g['rewards'] for g in scored}
    out = {}
    for mode in plan.PARTS:
        rows = [(p, rewards[g['cell'], g['block'], mode].get(p['id']))
                for g in groups if g['mode'] == mode for p in g['peers_at_ready']]
        times = [p['seconds_after_ready'] for p, _ in rows if p['seconds_after_ready'] is not None]
        endings = Counter(p['ending'] for p, _ in rows)
        out[mode] = dict(peers=len(rows), endings={k: endings[k] for k in ('submitted','gave_up','limit','other')},
                         correct=sum(r == 1 for _, r in rows), unknown_score=sum(r is None for _, r in rows),
                         received=sum(p['received'] is True for p, _ in rows),
                         unknown_delivery=sum(p['received'] is None for p, _ in rows), known_times=len(times),
                         median_seconds=statistics.median(times) if times else None)
    return out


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
    return dict(blocks=len(info['blocks']), groups=len(info['groups']), finished_groups=sum(g['finished'] for g in mine),
                started=sum(g['started'] for g in mine), endings=dict(endings),
                seconds_by_group={g['group']: g['seconds'] for g in mine if g['seconds'] is not None},
                notes=sum(g['ready_epoch'] is not None for g in mine), cost=costs,
                transport=dict(transport), cuts=dict(Counter(e['kind'] for e in info['known_reply_cuts'])))


def source_class(group):
    if group['source'] is None:
        return 'no_source'
    return {0: 'wrong', 1: 'correct', None: 'unscored'}[group['source_score']]


def by_source(pairs):
    # Each arm chooses its own source. Preserve both classifications of a discordant pair.
    diffs = defaultdict(list)
    for pair in pairs:
        key = source_class(pair.right), source_class(pair.left)
        diffs[key].append(pair.left['successes'] - pair.right['successes'])

    def describe(values):
        return dict(pairs=len(values), mean_difference=statistics.mean(values) if values else None)

    return dict(post_hoc=True, same_class={k: describe(diffs.get((k, k), []))
                                          for k in ('correct', 'wrong', 'no_source', 'unscored')},
                by_A_and_B=[dict(A=a, B=b, **describe(values)) for (a, b), values in sorted(diffs.items())])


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
    groups = public['groups']
    scored, second = (score_groups(cells, groups, grades, i) for i in (0, 1))
    pairs = j.paired(scored)
    first = j.readings(pairs)
    # Retain the primary eligibility requirement even when the second grade exists by itself.
    for g, primary in zip(second, scored, strict=True):
        if primary['unknown']:
            g['exclusions'].append('missing_first_native_score')
    alternate = j.readings(j.paired(second))
    agreement['same_reading'] = first['reading'] == alternate['reading']
    result = dict(schema='rsi-dline/1-analysis', rule=j.RULE, coverage=public['coverage'], public=public,
                  first_grade=first, second_grade=alternate, grade_agreement=agreement,
                  descriptive=j.descriptive(pairs), source_post_hoc=by_source(pairs),
                  peers={c: peer_table([g for g in groups if g['cell'] == c], scored) for c in plan.DRIVE_ORDER},
                  sensitivity=j.sensitivity(scored), all_positions=position_totals(scored), scored_groups=scored)
    return result


if __name__ == '__main__':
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
