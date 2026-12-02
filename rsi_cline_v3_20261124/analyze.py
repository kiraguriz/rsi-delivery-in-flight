"""Join frozen public reviews and booked requests first. Only the final step opens native scores."""
import argparse
from collections import Counter, defaultdict
from functools import partial
import statistics
import json
import math
from pathlib import Path
from rsi_bline_v2_20261118.analyze import (clean_position, digest, indexed, native_score,
                                             position_table, read, write_once)

from rsi_cline_v1_20261123 import analyze as v1
from rsi_cline_v2_20261124 import analyze as v2
from . import accounting, budget, judgment as j, plan

HERE = Path(__file__).resolve().parent
ATTEMPTS = 8
PUBLIC = 'PUBLIC_REVIEW.json'


def validate_cell(cell, review, lock, lock_hash):
    if cell == plan.EIG:
        return v1.validate_cell(cell, review, lock, lock_hash)
    if plan.POINTS[cell]['ran_in'] == plan.V2:
        return v2.validate_cell(cell, review, lock, lock_hash)
    checker = lock.get('checker') or {}
    if (lock.get('schema') != 'rsi-cline/3-lock' or checker != budget.CHECKER
            or lock['cell'].get('checker') != 'muse' or lock['cell'].get('ran_in') != __package__
            or review.get('checker') != checker):
        raise ValueError(f'{cell}: checker identity or policy differs')
    if (lock.get('cell_id') != cell or lock.get('judgment') != j.RULE
            or lock.get('selection') != plan.SELECTION):
        raise ValueError(f'{cell}: frozen cell or judgment differs')
    point = plan.POINTS[cell]
    if lock['cell']['task'] != point['task'] or lock['cell']['effort'] != point['effort']:
        raise ValueError(f'{cell}: wrong task or effort in lock')
    schedule = lock['block']['order']
    if schedule != list(map(list, plan.schedule(cell))) or lock['block']['group_attempts'] != ATTEMPTS:
        raise ValueError(f'{cell}: unexpected frozen design')
    processes = indexed(review['processes'], lambda p: p['process'])
    if not processes:
        raise ValueError(f'{cell}: no locked process')
    for name, p in processes.items():
        if any(b['process'] == name for b in review['blocks']) and p.get('checker') != checker:
            raise ValueError(f'{name}: checker missing from leg')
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
    return blocks, groups, rows


def selected_cells(selection, supplied):
    by_point = {cell.replace('m2-', 'c2-', 1): cell for cell in supplied}
    if len(by_point) != len(supplied):
        raise ValueError('Two formal cells for the same point')
    expected = list(supplied)
    if selection is not None:
        taken = read(Path(selection))['taken']
        if any(c != plan.EIG and c not in v2.plan.POINTS for c in taken):
            raise ValueError('Expected a second-batch Haiku selection')
        expected = [by_point.get(c, c) for c in taken]
    if (len(expected) > 1 + plan.SELECTION['take_first'] or len(set(expected)) != len(expected)
            or any(plan.POINTS.get(c, {}).get('kind') != 'formal' for c in [*expected, *supplied])
            or set(supplied) - set(expected)):
        raise ValueError('Expected distinct selected formal cells only')
    if selection is not None and (plan.EIG not in expected or len(expected) < 2):
        raise ValueError('Selection did not open a formal round')
    return dict(selected=expected if selection else None, supplied=list(supplied),
                missing=[c for c in expected if c not in supplied])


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
        lock_root = {plan.V1: v1.HERE, plan.V2: v2.HERE, __package__: Path(locks)}[plan.POINTS[cell]['ran_in']]
        lock_path = lock_root / f'LOCK.{cell}.json'
        lock = read(lock_path)
        lock_hash = digest(lock_path)
        blocks, groups, rows = validate_cell(cell, review, lock, lock_hash)
        cells[cell] = dict(review_sha256=digest(path), lock_sha256=lock_hash, review_path=str(path),
                           schedule=lock['block']['order'], processes=[x['process'] for x in review['processes']],
                           known_reply_cuts=[dict(e, process=p['process']) for p in review['processes']
                                             for e in p.get('known_reply_cuts', [])],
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
                checker = plan.POINTS[cell]['checker']
                if g and checker == 'muse' and g.get('checker') != checker:
                    raise ValueError(f'{cell} {group}: wrong checker')
                cost_field = 'haiku_usd' if checker == 'haiku' else 'checker_usd'
                if g and not (math.isclose(g[cost_field], accounts.checker[key]['usd'], rel_tol=0, abs_tol=1e-12)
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
                                positions=[r['id'] for r in rows], seconds=g.get('practice_seconds'),
                                writer_state=writer_state, states=states, checker=checker, checker_usd=accounts.checker[key]['usd'],
                                checker_requests=accounts.checker[key]['requests'],
                                checker_unknown=accounts.checker[key]['unknown'],
                                peers_at_ready=g.get('peers_at_ready', []),
                                cost=cost, exclusions=reasons, source=g.get('source_position'), delivery=delivery,
                                ready_seconds=g.get('note_ready_seconds'), ready_epoch=ready,
                                before_note=accounts.before_note.get(key, accounting.zero()) if ready is not None else None))
    return out


def pairs(groups, left, right):
    """Only methods of the same cell/block can pair. Orientation comes exclusively from the actual order."""
    by_block = defaultdict(dict)
    for g in groups:
        by_block[g['cell'], g['block']][g['mode']] = g
    out = []
    for (cell, number), block in sorted(by_block.items()):
        if left in block and right in block:
            order = block[left]['actual_order']
            out.append(j.Pair(cell, number, order.index(left) < order.index(right), block[left], block[right]))
    return out


def before_note(groups, pair):
    usable = [dict(g, seconds=g['ready_seconds'], tokens=g['before_note']['tokens'],
                   tokens_upper=g['before_note']['tokens_upper'])
              for g in groups if not g['exclusions'] and g['before_note'] is not None]
    out = {}
    for k in ('seconds', 'tokens', 'tokens_upper'):
        both = pairs([g for g in usable if g[k] is not None and g[k] > 0], *pair)
        out[k] = dict(denominator=j.denominator(both), **j.metric(both, k, test=False))
    return out


def prepare(reviews, *, selection=None, locks=HERE, ledgers=None, probes=False):
    cells = load_reviews(reviews, locks)
    if probes and any(c not in plan.MUSE_PROBES for c in cells):
        raise ValueError('Selection accepts probe reviews only')
    coverage = dict(supplied=list(cells)) if probes else selected_cells(selection, cells)
    runs = [run for c in cells.values() for run in c['processes']]
    by_run = {(g['process'], g['group']): g for c in cells.values() for g in c['groups'].values()}
    accounts = accounting.ledger(runs, by_run, ledgers)
    groups = public_groups(cells, accounts)
    keys = {(g['process'], g['group']) for g in groups}
    if accounts.groups.keys() - keys:
        raise ValueError('A ledger lane names a group outside its recorded block')
    metadata = {c: dict(task=plan.POINTS[c]['task'], checker=plan.POINTS[c]['checker'], used_before=plan.POINTS[c]['task'] == 'largest-eigenval',
                        **{k: v[k] for k in ('review_sha256', 'lock_sha256', 'review_path', 'processes',
                                             'known_reply_cuts')})
                for c, v in cells.items()}
    result = dict(coverage=coverage, cells=metadata, ledger=accounting.report(accounts), groups=groups,
                  before_note={k: before_note(groups, pair) for k, pair in plan.PAIRS.items()})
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
                        actor_statuses=g['actor_statuses'],
                        right_by_actor_status=dict(Counter(r.get('actor_status') or 'unknown'
                                                           for r, first in entries if first == 1)),
                        cost=g['cost'], seconds=g['seconds'],
                        tokens=g['cost']['tokens'], tokens_upper=g['cost']['tokens_upper'],
                        exclusions=reasons, sensitivity_eligible=recoverable,
                        received_outcomes=None if receipt is None else dict(received=len(delivered),
                            right=sum(rewards[r] == 1 for r in delivered), unknown=sum(rewards[r] is None for r in delivered))))
    return out


def comparisons(scored):
    valid = [g for g in scored if not g['exclusions']]
    free, stop = (pairs(valid, *plan.PAIRS[k]) for k in ('free', 'stop'))
    primary = j.comparison(free, test=True)
    condition = j.interaction(free, stop)
    descriptive = j.comparison(stop)
    descriptive['ranges'] = {k: j.range_check(descriptive['metrics'][k], bounds) for k, bounds in j.RANGES.items()}
    return dict(primary=primary, interaction=condition, stop=descriptive,
                **j.interpret(primary, condition, descriptive))


def batch_readings(scored):
    formal = comparisons(scored)
    new = [g for g in scored if g['cell'] != plan.EIG]
    new_only = comparisons(new)
    enough = new_only['primary']['sufficient'] and new_only['interaction']['sufficient']
    new_only['sufficient'] = enough
    if not enough:
        new_only.update(reading='incomplete', text=j.TEXT['incomplete'], stop_imprecise=False)

    stop_pairs = pairs([g for g in new if not g['exclusions']], *plan.PAIRS['stop'])
    stop_successes = j.stop_successes_new(stop_pairs)
    if enough:
        same = new_only['reading'] == formal['reading']
        note = '与包含 largest-eigenval 的读法一致。' if same else '与包含 largest-eigenval 的读法不同。'
        final = dict(source='new_only', reading=new_only['reading'], agrees_with_formal=same,
                     text=new_only['text'] + note)
    else:
        text = formal['text']
        if any(g['cell'] == plan.EIG for g in scored):
            text += '其中 largest-eigenval 那一格的分是定第二批之前读过的。'
        final = dict(source='formal', reading=formal['reading'], agrees_with_formal=None, text=text)
    return dict(formal=formal, new_only=new_only, stop_successes_new=stop_successes, final=final)


def sensitivity(scored):
    valid = [g for g in scored if not g['exclusions']]
    result = {}
    for label, positive in [('worst_for_inflight', 0), ('best_for_inflight', 1)]:
        added = []
        for g in scored:
            if g['sensitivity_eligible']:
                fill = positive if g['mode'] in (plan.FINISH, plan.FINISH_FREE) else 1-positive
                added.append(dict(g, exclusions=[], successes=g['successes'] + fill*g['unknown']))
        result[label] = comparisons(valid + added)
    return result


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


def analyze(out, reviews, *, selection=None, locks=HERE, ledgers=None, data=budget.OUT_ROOT, score=native_score,
            score2=partial(native_score, grading='grading2')):
    target = Path(out) / 'ANALYSIS.json'
    if target.exists():
        raise FileExistsError(target)
    cells, public = prepare(reviews, selection=selection, locks=locks, ledgers=ledgers)
    if selection is not None and plan.EIG not in cells:
        raise ValueError(f'Include the locked first-batch review of {plan.EIG} for the combined analysis')
    grades = {}
    agreement = dict(both_scored=0, disagreements=[])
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
    groups = public['groups']
    scored, second = (score_groups(cells, groups, grades, i) for i in (0, 1))
    valid = [g for g in scored if not g['exclusions']]
    tools = {left: j.comparison(pairs(valid, left, right))
             for left, right in ((plan.NEW, plan.NEW_FREE), (plan.FINISH, plan.FINISH_FREE))}
    result = dict(schema='rsi-cline/3-analysis', rule=j.RULE, public=public, grade_agreement=agreement,
                  **batch_readings(scored), checkers={plan.POINTS[c]['task']: plan.POINTS[c]['checker'] for c in cells},
                  per_cell={c: dict(checker=plan.POINTS[c]['checker'], **comparisons([g for g in scored if g['cell'] == c]))
                                                         for c in cells},
                  second_grade=comparisons(second), eig_second_grade=comparisons([g for g in second if g['cell'] == plan.EIG]),
                  tools=tools, peers=peer_table(groups, scored), sensitivity=sensitivity(scored),
                  all_positions=position_table(scored), scored_groups=scored)
    write_once(target, result)
    return result


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument('--out', type=Path)
    mode.add_argument('--public', action='store_true')
    parser.add_argument('--selection', type=Path)
    parser.add_argument('reviews', type=Path, nargs='+')
    args = parser.parse_args()
    if args.public:
        print(json.dumps(prepare(args.reviews, selection=args.selection)[1], ensure_ascii=False, indent=1))
    else:
        print(analyze(args.out, args.reviews, selection=args.selection)['final']['text'])
