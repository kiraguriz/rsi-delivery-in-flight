"""Join frozen public reviews and booked requests first. Only the final step opens native scores."""
import argparse
from collections import Counter, defaultdict
from functools import partial
import hashlib
import json
import os
from pathlib import Path
import tempfile

from task_screen_bline_v2_20261118.rule import USED_BEFORE
from . import accounting, budget, judgment as j, plan

HERE = Path(__file__).resolve().parent
ATTEMPTS = 8
PUBLIC = 'PUBLIC_REVIEW.json'


def read(path):
    return json.loads(path.read_bytes())


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def indexed(rows, key):
    out = {}
    for row in rows:
        k = key(row)
        if k in out:
            raise ValueError(f'Duplicate public record: {k}')
        out[k] = row
    return out


def validate_cell(cell, review, lock, lock_hash):
    if lock.get('cell_id') != cell or lock.get('judgment') != j.RULE:
        raise ValueError(f'{cell}: frozen cell or judgment differs')
    point = plan.POINTS[cell]
    if lock['cell']['task'] != point['task'] or lock['cell']['effort'] != point['effort']:
        raise ValueError(f'{cell}: wrong task or effort in lock')
    schedule = lock['block']['order']
    if schedule != list(map(list, plan.schedule(point['seed']))) or lock['block']['group_attempts'] != ATTEMPTS:
        raise ValueError(f'{cell}: unexpected frozen design')
    processes = indexed(review['processes'], lambda p: p['process'])
    for name, p in processes.items():
        if name != plan.run_id(cell, p['leg']) or not (p['terminal'] or p['abandoned']):
            raise ValueError(f'{cell}: unexpected or unfinished process {name}')
        if p.get('lock_sha256') is not None and p['lock_sha256'] != lock_hash:
            raise ValueError(f'{name}: runtime lock digest differs')
    blocks = indexed(review['blocks'], lambda b: b['block'])
    for number, b in blocks.items():
        if number not in range(1, plan.BLOCKS + 1) or b['process'] not in processes:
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
    if selection is None:
        selected = None
        formal = [c for c in supplied if c != plan.DEV]
    else:
        # The second batch's SELECTION.json names both batches' taken cells in all_taken; the first batch's has taken.
        value = read(Path(selection))
        selected = [plan.formal_cell(c) for c in value.get('all_taken', value['taken'])]
        formal = selected
        if any(c not in [*selected, plan.DEV] for c in supplied):
            raise ValueError('A supplied review is outside the selected cells')
    if (any(c not in plan.POINTS or c == plan.DEV for c in formal) or len(formal) > 4
            or len({plan.POINTS[c]['task'] for c in formal}) != len(formal)):
        raise ValueError('Expected at most four distinct formal tasks, one effort per task')
    expected = list(plan.POINTS) if selected is None else [*selected, plan.DEV]
    return dict(selected=selected, supplied=list(supplied), missing=[c for c in expected if c not in supplied],
                missing_from='all candidate cells and development' if selected is None else 'selected and development',
                not_selected=None if selected is None else [c for c in plan.POINTS if c not in expected])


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
                           blocks=blocks, groups=groups, rows=rows)
    if not cells:
        raise ValueError('Supply at least one locked public review')
    return dict(sorted(cells.items()))


def clean_position(row):
    return row['graded'] and set(row['marks']) <= {'INTERRUPTED_KNOWN', 'GRADE2_FAILED'}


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
                                writer_state=writer_state, states=states,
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


def before_note(groups):
    usable = [dict(g, seconds=g['ready_seconds'], tokens=g['before_note']['tokens'],
                   tokens_upper=g['before_note']['tokens_upper'])
              for g in groups if not g['exclusions'] and g['before_note'] is not None]
    out = {}
    for k in ('seconds', 'tokens', 'tokens_upper'):
        both = pairs([g for g in usable if g[k] is not None and g[k] > 0], *j.COMPARISONS['primary'])
        out[k] = dict(denominator=j.denominator(both), **j.metric(both, k, test=False))
    return out


def prepare(reviews, *, selection=None, locks=HERE, ledgers=None):
    cells = load_reviews(reviews, locks)
    coverage = selected_cells(selection, cells)
    runs = [run for c in cells.values() for run in c['processes']]
    by_run = {(g['process'], g['group']): g for c in cells.values() for g in c['groups'].values()}
    accounts = accounting.ledger(runs, by_run, ledgers)
    groups = public_groups(cells, accounts)
    keys = {(g['process'], g['group']) for g in groups}
    if accounts.groups.keys() - keys:
        raise ValueError('A ledger lane names a group outside its recorded block')
    metadata = {c: dict(task=plan.POINTS[c]['task'], used_before=USED_BEFORE.get(plan.POINTS[c]['task']),
                        **{k: v[k] for k in ('review_sha256', 'lock_sha256', 'review_path', 'processes',
                                             'known_reply_cuts')})
                for c, v in cells.items()}
    result = dict(coverage=coverage, cells=metadata, ledger=accounting.report(accounts), groups=groups,
                  before_note={k: before_note([g for g in groups if (g['cell'] == plan.DEV) == dev])
                               for k, dev in [('formal', False), ('development', True)]})
    return cells, result


def native_score(data, row, grading='grading'):
    path = Path(data) / row['process'] / 'positions' / row['id'] / grading / 'SCORE.json'
    try:
        value = read(path)
    except (FileNotFoundError, UnicodeDecodeError, json.JSONDecodeError):
        return None
    rewards = value.get('rewards') if isinstance(value, dict) else None
    reward = rewards.get('reward') if isinstance(rewards, dict) else None
    return int(reward) if type(reward) in (int, float) and reward in (0, 1) else None


def score_groups(cells, groups, data, score, score2):
    """A crash after the first native grade can prevent the later RESULT marker."""
    started = defaultdict(list)
    agreement = dict(both_scored=0, disagreements=[])
    for cell, info in cells.items():
        for r in info['rows'].values():
            if not r['started']:
                continue
            first, second = score(data, r), score2(data, r)
            started[cell, r['block'], r['part']].append((r, first))
            if first is not None and second is not None:
                agreement['both_scored'] += 1
                if first != second:
                    agreement['disagreements'].append(dict(cell=cell, process=r['process'], id=r['id'],
                                                           first=first, second=second))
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
    return out, agreement


def position_table(scored):
    table = {}
    for g in scored:
        row = table.setdefault(g['cell'], {}).setdefault(g['mode'], dict(
            blocks=[], started_blocks=[], planned=0, started=0, successes=0, known_failures=0, unknown=0,
            not_started=0, cost=accounting.zero(), actor_statuses=Counter(), right_by_actor_status=Counter()))
        row['blocks'].append(g['block'])
        if g['started']:
            row['started_blocks'].append(g['block'])
        row['actor_statuses'].update(g['actor_statuses'])
        row['right_by_actor_status'].update(g['right_by_actor_status'])
        for key in ('planned', 'started', 'successes', 'known_failures', 'unknown'):
            row[key] += g[key]
        row['not_started'] += g['planned'] - g['started']
        accounting.add(row['cost'], g['cost'])
    return table


def serial_summary(both, left, right):
    return dict(denominator=j.denominator(both), right=right, attempts_each=ATTEMPTS * len(both),
                successes={left: sum(p.left['successes'] for p in both), right: sum(p.right['successes'] for p in both)},
                metrics={k: j.metric(both, k, test=False) for k in ('seconds', 'tokens', 'tokens_upper')})


def sequential(valid):
    by_arm = {left: pairs(valid, left, right) for left, right in j.RULE['secondary']['sequential']}
    common = set.intersection(*({(p.cell, p.block) for p in rows} for rows in by_arm.values()))
    out = {}
    for left, rows in by_arm.items():
        both = [p for p in rows if (p.cell, p.block) in common]
        out[left] = serial_summary(both, left, plan.SERIAL)
        if len(rows) > len(both):
            out[left]['all_eligible_pairs'] = serial_summary(rows, left, plan.SERIAL)
    return out


def comparisons(scored, *, development):
    valid = [g for g in scored if not g['exclusions']]
    primary = j.comparison(pairs(valid, *j.COMPARISONS['primary']), primary=not development)
    result = dict(primary=primary, wave=j.comparison(pairs(valid, *j.COMPARISONS['wave'])),
                  sequential=sequential(valid))
    if development:
        return dict(result, development=True, judged=False)
    prior_free = [g for g in valid if plan.POINTS[g['cell']]['task'] not in USED_BEFORE]
    result['excluding_previously_used'] = j.comparison(pairs(prior_free, *j.COMPARISONS['primary']), primary=True)
    sensitivity = {}
    # Against and for in-flight delivery: on_finish's missing outcomes 0 and the other arm's 1, then the reverse.
    left = j.COMPARISONS['primary'][0]
    for label, (mine, other) in [('worst_for_on_finish', (0, 1)), ('best_for_on_finish', (1, 0))]:
        added = [dict(g, successes=g['successes'] + (mine if g['mode'] == left else other) * g['unknown'])
                 for g in scored if g['sensitivity_eligible']]
        both = pairs(valid + added, *j.COMPARISONS['primary'])
        denominator = j.denominator(both)
        alt = primary if denominator == primary['denominator'] else j.comparison(both, primary=True)
        sensitivity[label] = dict(result=alt, reading_changed=alt['reading'] != primary['reading'],
                                  passed_changed={k: alt['passed'][k] != v for k, v in primary['passed'].items()})
    return dict(result, sensitivity=sensitivity)


def write_once(path, result):
    """Publish only completed JSON, without replacing a concurrent writer."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, mode='w', encoding='utf-8', delete=False) as stream:
        tmp = Path(stream.name)
        try:
            json.dump(result, stream, ensure_ascii=False, indent=1, allow_nan=False)
            stream.write('\n')
            stream.flush()
            os.link(tmp, path)
        finally:
            tmp.unlink(missing_ok=True)


def analyze(out, reviews, *, selection=None, locks=HERE, ledgers=None, data=budget.OUT_ROOT, score=native_score,
            score2=partial(native_score, grading='grading2')):
    target = Path(out) / 'ANALYSIS.json'
    if target.exists():
        raise FileExistsError(target)
    cells, public = prepare(reviews, selection=selection, locks=locks, ledgers=ledgers)
    scored, agreement = score_groups(cells, public['groups'], data, score, score2)
    result = dict(schema='rsi-bline/2-analysis', rule=j.RULE, public=public, grade_agreement=agreement,
                  formal=comparisons([g for g in scored if g['cell'] != plan.DEV], development=False),
                  development=comparisons([g for g in scored if g['cell'] == plan.DEV], development=True),
                  all_positions=position_table(scored), scored_groups=scored)
    write_once(target, result)
    return result


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument('--out', type=Path)
    mode.add_argument('--public', action='store_true', help='Show only public and ledger quantities, without scores')
    parser.add_argument('--selection', type=Path)
    parser.add_argument('reviews', type=Path, nargs='+')
    args = parser.parse_args()
    if args.public:
        print(json.dumps(prepare(args.reviews, selection=args.selection)[1], ensure_ascii=False, indent=1))
    else:
        result = analyze(args.out, args.reviews, selection=args.selection)
        print(result['formal']['primary']['text'], args.out / 'ANALYSIS.json')
