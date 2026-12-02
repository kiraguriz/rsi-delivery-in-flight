"""Validate locked public records before reading either native grade."""
import argparse
from collections import Counter
import json
import math
from pathlib import Path

from rsi_bline_v2_20261118.analyze import clean_position, digest, indexed, native_score, read, write_once
import writer_concrete_v3_20261124 as writer

from . import accounting, budget, exact_stats, plan, writer_fix

HERE = Path(__file__).resolve().parent
ATTEMPTS = 8


def validate_cell(cell, review, lock, lock_hash):
    checker = budget.checker(cell)
    if (lock.get('schema') != 'rsi-ckcmp/1-lock' or lock.get('cell_id') != cell
            or lock.get('checker') != checker or review.get('checker') != checker
            or any(lock['cell'].get(k) != v for k, v in plan.POINTS[cell].items())
            or lock.get('writer_check') != writer.RULE or writer_fix.record(cell) not in lock['fixes']
            or lock['block'].get('drive_order') != list(plan.DRIVE_ORDER)):
        raise ValueError(f'{cell}: frozen assignment, checker or writer differs')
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
    for b in blocks.values():
        if any((b['block'], mode) not in groups for mode in b['groups_started_order']):
            raise ValueError(f'{cell}: scheduled group missing from review')
    for key, row in rows.items():
        if row['started'] and (key[0], plan.MODE[key[1]]) not in groups:
            raise ValueError(f'{cell}: started position without group')
    if review['summary']['positions'] != sum(r['started'] for r in rows.values()):
        raise ValueError(f'{cell}: public position count differs')
    for (number, mode), group in groups.items():
        attempts = [r for r in rows.values() if r['started']]
        clean = (group['finished'] and len(attempts) == ATTEMPTS
                 and (group.get('writer') or {}).get('state') not in ('unknown', 'error')
                 and all(map(clean_position, attempts)))
        if group['checker'] != checker:
            raise ValueError(f'{cell}: group checker differs')
        if any((r['approved'] is None) != (r['submitted'] is None)
               or (r['approved'] is not None and r['approved'] > r['submitted']) for r in attempts):
            raise ValueError(f'{cell}: declaration and approval counts disagree')
        if blocks[number]['finished'] and clean != blocks[number]['clean'][mode]:
            raise ValueError(f'{cell}: public clean flag differs')
        if group.get('source_position') is not None and group['source_position'] not in {r['id'] for r in attempts}:
            raise ValueError(f'{cell}: source outside started positions')
        for field in ('approved', 'submitted'):
            counts = [r[field] for r in attempts]
            if any(n is not None and (type(n) is not int or n < 0) for n in counts):
                raise ValueError(f'{cell}: invalid {field} count')
            if group[field] != (None if None in counts else sum(counts)):
                raise ValueError(f'{cell}: public {field} count differs')
    return processes, groups, [r for r in rows.values() if r['started']]


def load(folder, locks, ledgers):
    path = Path(folder) / 'PUBLIC_REVIEW.json'
    review = read(path)
    cell = review['cell_id']
    plan.require_runnable(cell)
    if review.get('scores_read') is not False or not review.get('reviewer_comment', '').strip():
        raise ValueError(f'{cell}: expected a locked public review')
    lock_path = Path(locks) / f'LOCK.{cell}.json'
    lock_hash = digest(lock_path)
    processes, groups, rows = validate_cell(cell, review, read(lock_path), lock_hash)
    group_index = {(g['process'], g['group']): g for g in groups.values()}
    accounts = accounting.ledger(list(processes), group_index, ledgers)
    if accounts.groups.keys() - group_index.keys() or accounting.report(accounts) != review['ledger']:
        raise ValueError(f'{cell}: ledger differs from locked public record')
    group = next(iter(groups.values()), {})
    key = group.get('process'), group.get('group')
    cost, checker_cost = accounts.groups[key], accounts.checker[key]
    if group and (not math.isclose(group['checker_usd'], checker_cost['usd'], abs_tol=1e-12, rel_tol=0)
                  or not math.isclose(group['total_usd'], cost['usd'], abs_tol=1e-12, rel_tol=0)):
        raise ValueError(f'{cell}: group costs differ')
    endings = Counter(outcome(r) for r in rows)
    transport = Counter()
    cuts = Counter()
    retries = Counter(unknown_result=sum(c['resent'] for c in accounts.providers.values()))
    for proc in processes.values():
        transport.update({k: v['count'] for k, v in proc['transport'].items()})
        cuts.update(e['provider'] for e in proc['known_reply_cuts'])
        retries['luna_reply_cut'] += sum(e.get('resent') is True for e in proc['known_reply_cuts'])
        retries['checker_reply_cut'] += proc['checker_cut_resends']
    provider = plan.POINTS[cell]['checker']
    checker_bookings = [c for (run, name), c in accounts.providers.items() if name == provider]
    result = dict(checker=budget.checker(cell), processes=list(processes), lock_sha256=lock_hash,
                  review_sha256=digest(path), review_path=str(path), groups=len(groups), attempts=ATTEMPTS,
                  started=len(rows), submitted=group.get('submitted', 0), approved=group.get('approved', 0),
                  approved_positions=endings['approved'], limit=endings['limit'], other=endings['other'],
                  missing_action_logs=[r['id'] for r in rows if r['approved'] is None],
                  seconds=group.get('practice_seconds'), source=group.get('source_position'),
                  note=group.get('note_ready_epoch') is not None, writer_state=(group.get('writer') or {}).get('state'),
                  checker_requests=checker_cost['requests'], checker_usd=checker_cost['usd'], total_usd=cost['usd'],
                  checker_count_requests=checker_cost['count_requests'],
                  process_checker_usd=sum(c['usd'] for c in checker_bookings),
                  process_checker_requests=sum(c['requests'] for c in checker_bookings),
                  process_total_usd=sum(c['usd'] for c in accounts.providers.values()),
                  ledger=review['ledger'], transport=dict(transport), reply_cuts=dict(cuts),
                  resends=sum(retries.values()), resends_by_kind=dict(retries))
    return cell, result, rows


def outcome(row):
    if row['approved']:
        return 'approved'
    return 'limit' if row['ending'] == 'limit' else 'other'


def aggregate(cells, scored):
    out = {}
    for arm in plan.ARMS:
        units = [v for c, v in cells.items() if plan.POINTS[c]['arm'] == arm]
        fields = ['groups', 'attempts', 'started', 'submitted', 'approved', 'approved_positions', 'limit', 'other',
                  'checker_usd', 'total_usd', 'process_total_usd', 'checker_requests', 'checker_count_requests',
                  'process_checker_usd', 'process_checker_requests', 'resends']
        if scored:
            fields += ['scored', 'correct', 'approved_correct', 'approved_unscored', 'limit_correct', 'other_correct']
        result = {}
        for field in fields:
            values = [r[field] for r in units]
            result[field] = None if None in values else sum(values)
        # Both checker ledgers book costs to nine decimal places.
        result['checker_usd'] = round(result['checker_usd'], 9)
        for field in ('transport', 'reply_cuts', 'resends_by_kind'):
            totals = Counter()
            for unit in units:
                totals.update(unit[field])
            result[field] = dict(totals)
        times = [u['seconds'] for u in units if u['seconds'] is not None]
        result.update(timed_groups=len(times), seconds=sum(times), mean_seconds=sum(times)/len(times) if times else None,
                      notes=sum(u['note'] for u in units), sources=sum(u['source'] is not None for u in units))
        if scored:
            k, n = result['approved_correct'], result['approved_positions']
            known = bool(n and not result['approved_unscored'] and all(not u['missing_action_logs'] for u in units))
            result.update(accuracy=k/n if known else None, ci95=exact_stats.clopper_pearson(k, n) if known else None,
                          mean_correct=result['correct']/result['groups'] if result['groups'] else None,
                          sources_correct=sum(u['source_correct'] == 1 for u in units),
                          sources_unscored=sum(u['source'] is not None and u['source_correct'] is None for u in units))
        out[arm] = result
    return out


def prepare(folders, *, data, locks, ledgers, require_all):
    cells, positions = {}, {}
    for folder in folders:
        cell, summary, rows = load(folder, locks, ledgers)
        if cell in cells:
            raise ValueError(f'Duplicate cell: {cell}')
        cells[cell], positions[cell] = summary, rows
    if not cells:
        raise ValueError('Supply at least one locked review')
    missing, omitted = [], []
    for cell in plan.DRIVE_ORDER:
        runs = plan.runs(cell, data)
        if not runs and cell not in cells:
            missing.append(cell)
        if require_all and cell in cells and runs != set(cells[cell]['processes']):
            raise ValueError(f'{cell}: run directories differ from locked processes')
        if runs and cell not in cells:
            omitted.append(cell)
    if require_all and omitted:
        raise ValueError(f'Missing locked public reviews: {omitted}')
    public = dict(coverage=dict(supplied=list(cells), missing=missing, omitted=omitted), cells=cells,
                  arms=aggregate(cells, scored=False))
    return public, positions


def compare(folders, *, out=None, data=None, locks=HERE, ledgers=None, score=native_score):
    target = Path(out) / 'COMPARE.json' if out is not None else None
    if target is not None and target.exists():
        raise FileExistsError(target)
    data = budget.OUT_ROOT if data is None else data
    public, positions = prepare(folders, data=data, locks=locks, ledgers=ledgers, require_all=target is not None)
    if target is None:
        return public
    result = dict(schema='rsi-ckcmp/1-compare', coverage=public['coverage'], public=public)
    first_scores = {}
    agreement = dict(both_scored=0, disagreements=[])
    for grading, label in [('grading', 'first'), ('grading2', 'second')]:
        cells = {}
        for cell, rows in positions.items():
            unit = public['cells'][cell]
            rewards = {r['id']: score(data, r, grading) for r in rows}
            correct = Counter(outcome(r) for r in rows if rewards[r['id']] == 1)
            cells[cell] = dict({k: v for k, v in unit.items() if k != 'ledger'}, scores=rewards, scored=sum(v is not None for v in rewards.values()),
                               correct=sum(correct.values()), approved_correct=correct['approved'],
                               approved_unscored=sum(bool(r['approved']) and rewards[r['id']] is None for r in rows),
                               limit_correct=correct['limit'], other_correct=correct['other'],
                               source_correct=rewards.get(unit['source']))
            if label == 'first':
                first_scores[cell] = rewards
            else:
                for rid, second in rewards.items():
                    first = first_scores[cell][rid]
                    if first is not None and second is not None:
                        agreement['both_scored'] += 1
                        if first != second:
                            agreement['disagreements'].append(dict(cell=cell, id=rid, first=first, second=second))
        arms = aggregate(cells, scored=True)
        result[label] = dict(cells=cells, arms=arms, **exact_stats.interpret(arms))
    result['grade_agreement'] = agreement
    write_once(target, result)
    return result


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument('--out', type=Path)
    mode.add_argument('--public', action='store_true')
    parser.add_argument('reviews', type=Path, nargs='+')
    args = parser.parse_args()
    result = compare(args.reviews, out=args.out)
    print(json.dumps(result if args.public else {k: result[k]['text'] for k in ('first', 'second')},
                     ensure_ascii=False, indent=1))
