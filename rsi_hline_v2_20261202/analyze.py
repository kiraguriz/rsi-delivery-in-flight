"""Join frozen public reviews and booked requests first. Only the final step opens native scores."""
import sys
if __name__ == '__main__' and sys.argv[1:] == ['--no-formal']:
    from . import judgment, plan, records
    import os
    if 'CLINE_CELL' in os.environ:
        plan.require_runnable(os.environ['CLINE_CELL'])
    print(judgment.no_formal(records.committed(plan.SELECTION)))
    raise SystemExit(0)

import argparse
from collections import Counter
import subprocess
from rsiagent_return_v3.records import utc
from functools import partial
import statistics
import json
import math
import os
from pathlib import Path
from rsi_bline_v2_20261118.analyze import (digest, indexed, native_score,
                                             position_table, read)

from . import accounting, budget, evidence, judgment as j, plan, records

HERE = Path(__file__).resolve().parent
ATTEMPTS = 8
PUBLIC = 'PUBLIC_REVIEW.json'
NATIVE_SECOND = partial(native_score, grading='grading2')


def validate_cell(cell, review, lock, lock_hash):
    point = plan.POINTS[cell]
    trial = cell in plan.TRIALS
    if (lock.get('schema') != 'rsi-hline/2-lock' or lock.get('cell_id') != cell
            or lock.get('ours', {}).get('stop_tool') != dict.fromkeys(plan.PARTS, False)
            or lock['block'].get('stop_tool') != dict.fromkeys(plan.PARTS, False)
            or lock['block'].get('barrier') != plan.BARRIER_RULE
            or lock.get('judgment') != ('开发数据，只作描述' if trial else j.RULE) or lock['block'].get('assignment') != plan.ASSIGNMENT
            or lock['block'].get('seed_label_format') != plan.SEED_FORMAT
            or lock.get('drive_order') != ([] if trial else list(plan.DRIVE_ORDER))
            or lock.get('predictions') != ([] if trial else list(plan.PREDICTIONS))
            or lock['cell'].get('blocks') != point['blocks']):
        raise ValueError(f'{cell}: frozen cell or judgment differs')
    if any(lock['cell'].get(k) != v for k, v in point.items()):
        raise ValueError(f'{cell}: frozen point differs from plan')
    schedule = lock['block']['order']
    if schedule != list(map(list, plan.schedule(cell))) or lock['block']['group_attempts'] != ATTEMPTS:
        raise ValueError(f'{cell}: unexpected frozen design')
    processes = indexed(review['processes'], lambda p: p['process'])
    if sorted(p['leg'] for p in processes.values()) != list(range(1, len(processes) + 1)) or not processes:
        raise ValueError(f'{cell}: missing or non-contiguous public legs')
    for name, p in processes.items():
        if name != plan.run_id(cell, p['leg']) or not (p['terminal'] or p.get('abandoned')):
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
        if group.get('audit_error'):
            if (not group.get('audit_inputs_sha256') or group['clean'] or group['peers']
                    or group['reasons'] != evidence.reasons(group, mine)):
                raise ValueError(f'{cell} {number}: inconsistent sealed audit failure')
            continue
        evidence.check_barrier(cell, group, mine)
        if any(r.get('stop_tool') is not False or r.get('stop_refusals') != 0 or r.get('ending') == 'gave_up'
               for r in mine):
            raise ValueError(f'{cell} {number}: invalid stop evidence')
        if (group['has_note'] != (group['note_ready_epoch'] is not None)
                or group['peers'] != evidence.peer_rows(cell, group, mine)
                or group['in_flight_count'] != len(group['peers'])
                or group['reasons'] != evidence.reasons(group, mine) or group['clean'] != (not group['reasons'])):
            raise ValueError(f'{cell} {number}: public split, peers or group eligibility differ')
    if review['summary'] != evidence.summary(review):
        raise ValueError(f'{cell}: locked public summary differs from its blocks or positions')
    return blocks, groups, rows


def load_reviews(folders, locks, data=None):
    cells = {}
    for folder in map(Path, folders):
        path = folder / PUBLIC
        review = records.committed(path)
        cell = review['cell_id']
        if cell not in plan.DRIVE_ORDER or cell in cells:
            raise ValueError(f'Unknown or repeated formal-round cell: {cell}')
        if review.get('scores_read') is not False or not review.get('reviewer_comment', '').strip():
            raise ValueError(f'{cell}: expected a locked public review made before reading scores')
        lock_path = Path(locks) / f'LOCK.{cell}.json'
        lock = records.committed(lock_path)
        if (lock.get('selection_sha256') != digest(Path(locks)/'results'/'SELECTION.json') or
                lock.get('stage0_sha256') != digest(Path(locks)/'LOCK.screen.json')):
            raise ValueError('Frozen selection or stage 0 digest differs')
        evidence.verify_inputs(review, Path(data or budget.OUT_ROOT))
        lock_hash = digest(lock_path)
        blocks, groups, rows = validate_cell(cell, review, lock, lock_hash)
        processes = sorted(review['processes'], key=lambda p: p['leg'])
        end_path = Path(locks) / 'results' / cell / 'UNIT_END.json'
        manual = records.committed(end_path) if end_path.exists() else None
        if manual is not None and (manual.get('cell') != cell or manual.get('last_leg') != processes[-1]['leg']
                                   or not manual.get('reason', '').strip() or not manual.get('utc')):
            raise ValueError(f'{cell}: invalid UNIT_END.json')
        cells[cell] = dict(review_sha256=digest(path), lock_sha256=lock_hash, review_path=str(path),
                           summary=review['summary'], schedule=lock['block']['order'], unit_end=manual,
                           processes=[p['process'] for p in processes],
                           endings=[dict(process=p['process'], secured=bool(p['terminal'] or p.get('abandoned')) and p.get('secured') is True,
                                         failure=p.get('failure'),
                                         preflight=p.get('preflight_fault'), stop=p.get('stop_reason'))
                                    for p in processes],
                           known_reply_cuts=[dict(e, process=p['process']) for p in review['processes']
                                             for e in p.get('known_reply_cuts', [])],
                           count_decisions=[p.get("count_decisions", {}) for p in processes],
                           transport=[p.get('transport', {}) for p in review['processes']],
                           blocks=blocks, groups=groups, rows=rows)
    return {c: cells[c] for c in plan.DRIVE_ORDER if c in cells}


def public_groups(cells, accounts):
    """One record per planned group, including blocks never started. Contains no native outcomes."""
    out = []
    for cell, info in cells.items():
        last = info['endings'][-1]
        why = ((info['unit_end'] or {}).get('reason') or (last.get('preflight') or {}).get('kind')
               or last['stop'] or last['failure'] or 'group did not start')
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
                began = mode in b.get('groups_started_order', [])
                reasons = list(g['reasons']) if g else []
                if not began:
                    reasons.append('group did not start: ' + why)
                elif not g:
                    reasons.append('missing GROUP.json')
                out.append(dict(cell=cell, block=number, mode=mode, group=group, process=key[0],
                                actual_order=b.get('groups_started_order'), planned=ATTEMPTS, started=len(rows),
                                actor_statuses=dict(Counter(r.get('actor_status') or 'unknown' for r in rows)),
                                finished=complete, clean=g.get('clean', False), reasons=reasons,
                                counts_as_bad=bool(reasons),
                                seconds=g.get('practice_seconds'), source=g.get('source_position'), peers=peers,
                                note=g.get('has_note', False), ready_seconds=g.get('note_ready_seconds'),
                                ready_epoch=g.get('note_ready_epoch'), writer_replies=g.get('writer_replies', 0),
                                barrier=g.get('barrier'), barrier_start=g.get('barrier_start'), late_note=g.get('late_note', False),
                                faults=g.get('faults', []), task_faults=g.get('task_faults', []),
                                checker_cuts=g.get('checker_cuts'), writer_rejections=g.get('writer_rejections', []),
                                empty_retries=g.get('empty_retries', 0), no_note_reason=g.get('no_note_reason'),
                                cost=cost))
    return out


def prepare(reviews, *, locks=HERE, ledgers=None, data=None):
    selection = records.committed(Path(locks)/'results'/'SELECTION.json')
    stage = records.committed(Path(locks)/'LOCK.screen.json')
    if not selection['open_formal'] or selection['stage0_sha256'] != digest(Path(locks)/'LOCK.screen.json'):
        raise ValueError('No formal round or stage 0 digest differs')
    plan.configure_formal(selection)
    cells = load_reviews(reviews, locks, data)
    coverage = dict(supplied=[c for c in plan.DRIVE_ORDER if c in cells],
                    missing=[c for c in plan.DRIVE_ORDER if c not in cells])
    runs = [run for c in cells.values() for run in c['processes']]
    by_run = {(g['process'], g['group']): g for c in cells.values() for g in c['groups'].values()}
    accounts = accounting.ledger(runs, by_run, ledgers) if runs else accounting.Accounts()
    groups = public_groups(cells, accounts)
    keys = {(g['process'], g['group']) for g in groups}
    if accounts.groups.keys() - keys:
        raise ValueError('A ledger lane names a group outside its recorded block')
    metadata = {c: dict(task=plan.POINTS[c]['task'],
                        **{k: v[k] for k in ('review_sha256', 'lock_sha256', 'review_path', 'processes',
                                             'known_reply_cuts', 'endings', 'unit_end')})
                for c, v in cells.items()}
    result = dict(selection=selection, stage0=stage, coverage=coverage, cells=metadata, ledger=accounting.report(accounts), groups=groups,
                  summary={c: public_summary(c, info, groups, accounts) for c, info in cells.items()})
    return cells, result


def public_summary(cell, info, groups, accounts):
    mine = [g for g in groups if g['cell'] == cell]
    endings = Counter(r.get('ending', 'other') for r in info['rows'].values() if r['started'])
    costs = accounting.zero()
    for run in info['processes']:
        for provider in ('muse', 'haiku'):
            accounting.add(costs, accounts.providers[run, provider])
    transport = Counter()
    for logs in info['transport']:
        transport.update({name: entry['count'] for name, entry in logs.items()})
    return dict(**info['summary'], blocks=len(info['blocks']), groups=len(info['groups']), finished_groups=sum(g['finished'] for g in mine),
                started=sum(g['started'] for g in mine), endings=dict(endings),
                seconds_by_group={g['group']: g['seconds'] for g in mine if g['seconds'] is not None},
                notes=sum(g['ready_epoch'] is not None for g in mine), cost=costs,
                count_decisions={kind: sum(p.get(kind, 0) for p in info.get('count_decisions', []))
                                 for kind in ('skipped', 'counted')},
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


def unit_ending(info):
    last = info['endings'][-1]
    if not last['secured']:
        return None, 'waiting for TERMINAL.json and passed cleanup'
    faults = [(p['preflight'] or {}).get('kind') for p in info['endings']]
    if 'false_positive' in faults:
        return 'false_positive', '段首评分自检得 1'
    if last['stop']:
        return 'limit', last['stop']
    if faults[-1] == 'retryable' and faults.count('retryable') > plan.PREFLIGHT_RESTARTS:
        return 'preflight_exhausted', '评分自检的两次重开已用完'
    if info['unit_end']:
        return info['unit_end'].get('kind', 'manual'), info['unit_end']['reason']
    if all(info['blocks'].get(n, {}).get('groups_started_order') == modes
           for n, modes in enumerate(info['schedule'], 1)):
        return 'finished', '计划的组均已开始，末段已清理'
    return None, 'waiting for next leg or UNIT_END.json'


def analyze(out, reviews, *, locks=HERE, ledgers=None, data=budget.OUT_ROOT, score=native_score,
            score2=NATIVE_SECOND):
    folder = Path(locks) / 'results' / 'ANALYSIS'
    if Path(out).resolve() != folder.resolve():
        raise ValueError(f'Formal analysis output is fixed at {folder}')
    target, marker = folder/'ANALYSIS.json', folder/'SCORES_READ.json'
    if target.exists():
        raise FileExistsError(target)
    cells, public = prepare(reviews, locks=locks, ledgers=ledgers, data=data)
    coverage = public['coverage']
    coverage.update(not_started={}, unit_endings={})
    pending = []
    for cell in plan.DRIVE_ORDER:
        info = cells.get(cell)
        uncovered = plan.runs(cell, data) - set(info['processes'] if info else ())
        if uncovered:
            pending.append(f'Missing locked public review for {sorted(uncovered)}')
            continue
        admission = Path(locks) / 'results' / cell / 'NOT_STARTED.json'
        if info:
            if admission.exists():
                raise ValueError(f'{cell}: started unit has a NOT_STARTED.json')
            kind, reason = unit_ending(info)
            if not kind:
                pending.append(f'{cell}: {reason}')
                continue
        elif admission.is_file():
            decision = records.committed(admission)
            if decision.get('cell') != cell or 'Insufficient round budget:' not in decision.get('reason', ''):
                raise ValueError(f'Invalid admission decision for {cell}')
            coverage['not_started'][cell] = decision
            kind, reason = 'not_started', decision['reason']
        else:
            pending.append(f'Missing locked review or admission decision for {cell}')
            continue
        coverage['unit_endings'][cell] = dict(kind=kind, reason=reason)
    if pending:
        raise ValueError('\n'.join(pending))
    commit = subprocess.check_output(['git', '-C', str(HERE), 'rev-parse', 'HEAD'], text=True).strip()
    binding = dict(commit=commit, public_sha256=records.value_digest(public))
    try:
        with records.exclusive(folder):
            if target.exists():
                raise FileExistsError(target)
            if marker.exists():
                if any(records.read(marker).get(k) != v for k, v in binding.items()):
                    raise ValueError('Sealed analysis inputs changed since score access')
            else:
                records.once(marker, dict(**binding, utc=utc()))

            result = scored_analysis(cells, public, data, checkpoint(folder, score, 'grading'),
                                     checkpoint(folder, score2, 'grading2'))
            records.once(target, result)
            return result
    except BlockingIOError as exc:
        raise FileExistsError('Formal analysis is already running') from exc


def checkpoint(folder, reader, grade):
    def read_once(root, row):
        rel = Path(row['process'])/'positions'/row['id']/grade
        result = folder/'scores'/rel/'VALUE.json'
        if not result.exists():
            if reader is native_score or reader is NATIVE_SECOND:
                # Freeze the input before interpreting it. Even a kill between parsing
                # and publishing VALUE cannot expose a changed native grade on resume.
                snapshot = folder/'scores'/rel/'SCORE.json'
                if not snapshot.exists():
                    try:
                        content = (Path(root)/rel/'SCORE.json').read_bytes()
                    except FileNotFoundError:
                        content = b'null'
                    records.once_bytes(snapshot, content)
                value = native_score(folder/'scores', row, grading=grade)
            else:
                value = reader(root, row)
            records.once(result, dict(score=value))
        return records.read(result)['score']
    return read_once


def scored_analysis(cells, public, data, score, score2):
    grades = {}
    agreement = dict(both_scored=0, disagreements=[], missing_grades=[])
    for cell, info in cells.items():
        for r in info['rows'].values():
            if r['started']:
                if 'INTERRUPTED_UNKNOWN' in r.get('marks', []):
                    first, second = None, None
                else:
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
            if p['ended_before_ready']:
                # Retain the raw roster and observations separately from the eligible peers.
                peer = dict(p, cell=cell, clean=group['clean'], score=None, second_score=None, source_score=source,
                            remaining_seconds=None, recorded_score=first,
                            recorded_second_score=second, recorded_remaining_seconds=p['remaining_seconds'])
            else:
                peer = dict(p, cell=cell, clean=group['clean'], score=first, second_score=second, source_score=source)
            cluster.append(peer)
            peers.append(peer)
        if group['clean']:
            clusters[cell].append(cluster)
        arms = Counter(p['arm'] for p in cluster if not p['ended_before_ready'])
        scored.append(dict(**group, successes=sum(r==1 for r in rewards.values()),
                           known_failures=sum(r==0 for r in rewards.values()), unknown=sum(r is None for r in rewards.values()),
                           source_score=source, right_by_actor_status=dict(Counter(r.get('actor_status') or 'unknown'
                           for r in rows if rewards[r['id']] == 1)), roster_count=len(cluster), in_flight=sum(arms.values()),
                           deliver=arms['deliver'], withhold=arms['withhold']))
    bad_groups = [dict(cell=g['cell'], group=g['group'], reasons=g['reasons']) for g in scored if g['counts_as_bad']]
    counts = Counter(g['cell'] for g in bad_groups)
    endings = public['coverage']['unit_endings']
    units = dict.fromkeys(plan.DRIVE_ORDER, 'not_started')
    for c in cells:
        incomplete = counts[c] > 3 or endings[c]['kind'] == 'false_positive'
        units[c] = 'unit_incomplete' if incomplete else 'complete'
    first = j.judge(clusters, 'score', bad_groups, units)
    alternate = j.judge(clusters, 'second_score', bad_groups, units)
    j.sensitivity(first, alternate)
    agreement['same_reading'] = not any(first['reading']['sensitive_to_grading'].values())
    first['text'] = j.reading_text(first, public['selection'], units, alternate, endings=endings)
    alternate['text'] = j.reading_text(alternate, public['selection'], units, endings=endings)
    unclean_peers = [dict(cell=p['cell'], group=p['group'], id=p['id'], arm=p['arm'], ending=p['ending'],
                          actor_status=p['actor_status'], score=p.get('recorded_score', p['score']))
                    for p in peers if not p['clean']]
    eligible = [p for p in peers if p['clean'] and not p['ended_before_ready']]
    table = position_totals(scored)
    writers = [g for g in scored if g['finished'] or g['started'] or g['mode'] in (g['actual_order'] or [])]
    retried = [g for g in writers if g['empty_retries']]
    return dict(schema='rsi-hline/2-analysis', rule=j.RULE, coverage=public['coverage'], public=public,
                units=units, reading=first['reading'], first_grade=first, second=alternate, grade_agreement=agreement,
                peers=peers, unclean_peers=unclean_peers,
                ended_before_ready=[dict(cell=p['cell'], id=p['id'], arm=p['arm'], clean=p['clean'])
                                    for p in peers if p['ended_before_ready']],
                cannot_infer=j.CANNOT_INFER, muse_positions=muse_positions(cells, peers), descriptive=describe(eligible), barriers=evidence.barrier_summary(scored),
                all_positions=table, scored_groups=scored,
                historical=dict(f_line=F_LINE_REFERENCE, h_line=first['per_configuration']),
                held_refills=sum((g['barrier'] or {}).get('held_starts', 0) for g in scored),
                positions=[dict(cell=c, **r, grades=grades[r['process'], r['id']]) for c, info in cells.items()
                           for r in info['rows'].values() if r['started']],
                writer=dict(empty_retried_groups=len(retried), note_after_retry=sum(g['note'] for g in retried),
                            no_note_groups=sum(not g['note'] for g in writers),
                            no_note_reasons=dict(Counter(g['no_note_reason'] or 'unfinished' for g in writers if not g['note']))))


def muse_positions(cells, peers):
    roster = {(p['cell'], p['group'], p['id']): p for p in peers}
    positions = []
    for cell, info in cells.items():
        for row in info['rows'].values():
            if not row['started']:
                continue
            group = row['id'].rsplit('-a', 1)[0]
            peer = roster.get((cell, group, row['id']), {})
            ready = peer.get('ready_epoch')
            dispatched = (sum(t >= ready for t in row.get('muse_dispatch_epochs', []))
                          if ready is not None else None)
            positions.append(dict(cell=cell, group=group, id=row['id'], arm=peer.get('arm', 'unassigned'),
                ended_unknown='INTERRUPTED_UNKNOWN' in row.get('marks', []), muse_unknown=row.get('muse_unknown', False),
                longest_no_tool=row.get('muse_longest_no_tool', 0), output_full=row.get('muse_output_full', 0), no_tool_replies=row.get('muse_no_tool', 0),
                requests_after_ready=dispatched, delivery_checks_after_ready=peer.get('requests_after_ready'),
                received=peer.get('received', False),
                receipt_delay=peer.get('received_after_seconds')))
    sides = {}
    for arm in (*j.ARMS, 'unassigned'):
        mine = [r for r in positions if r['arm'] == arm]
        def counts(rows):
            return dict(n=len(rows), output_full=sum(bool(r['output_full']) for r in rows),
                        any_no_tool=sum(bool(r['no_tool_replies']) for r in rows),
                        repeated_no_tool=sum(r['longest_no_tool'] >= 2 for r in rows),
                        longest_no_tool=max((r['longest_no_tool'] for r in rows), default=0),
                        no_tool_replies=sum(r['no_tool_replies'] for r in rows),
                        muse_unknown=sum(r['muse_unknown'] for r in rows))
        sides[arm] = dict(all=counts(mine), ended_unknown=counts([r for r in mine if r['ended_unknown']]),
                          post_ready_request=sum(bool(r['requests_after_ready']) for r in mine),
                          received=sum(r['received'] for r in mine),
                          receipt_delays=[r['receipt_delay'] for r in mine if r['received']])
    return dict(positions=positions, arms=sides)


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
    w = sides['withhold']
    remaining = sum(p['remaining_seconds'] for p in w)
    submitted = {a: sum(p['remaining_seconds'] <= 120 and p['actor_status']=='done' and p['score']==1
                        for p in side) for a, side in sides.items()}
    return dict(met_later_start={a: sum(p['met_later_start'] for p in side) for a,side in sides.items()},
                deliver_end_then_later_start=sum(p['met_deliver_then_start'] for p in w),
                withhold_limit_time_share=sum(p['remaining_seconds'] for p in w if p['actor_status']=='safety_ceiling')/remaining if remaining else None,
                submitted_correct_by_120={a: dict(n=len(side), correct=submitted[a],
                    proportion=submitted[a]/len(side) if side else None) for a, side in sides.items()},
                actual_receipt=dict(deliver_received=proportion([p for p in sides['deliver'] if p['received']]),
                                    withhold_after_request=proportion([p for p in sides['withhold']
                                                                       if p['requests_after_ready']])),
                age_post_hoc={label: {a: proportion([p for p in side if (p['age_at_ready'] < 60) == young])
                                      for a, side in sides.items()}
                              for label, young in [('under_60s', True), ('at_least_60s', False)]},
                started_after_source={a: sum(p['started_after_source'] for p in side) for a, side in sides.items()},
                withhold_met_later_start=sum(p['met_later_start'] for p in sides['withhold']),
                endings={a: {status: proportion([p for p in side if p['actor_status'] == status])
                             for status in {p['actor_status'] for p in side}} for a, side in sides.items()},
                tokens=tokens, source_post_hoc={label: {a: proportion([p for p in side if p['source_score'] == score])
                                                for a, side in sides.items()}
                                                for label, score in [('correct', 1), ('wrong', 0), ('unknown', None)]})


F_LINE_REFERENCE = dict(cells={'largest-eigenval × low': dict(deliver=[23,25], withhold=[23,32], time_ratio=.51),
                               'scheduler × low': dict(deliver=[33,33], withhold=[12,27], time_ratio=.24)},
                        equal_cell_difference=.38, time_ratio=.35, description='不同轮次、不同配置，只作描述。')


if __name__ == '__main__':
    if 'CLINE_CELL' in os.environ:
        plan.require_runnable(os.environ['CLINE_CELL'])
    parser = argparse.ArgumentParser()
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument('--out', type=Path)
    mode.add_argument('--public', action='store_true')
    mode.add_argument('--no-formal', action='store_true')
    parser.add_argument('reviews', type=Path, nargs='*')
    args = parser.parse_args()
    if args.no_formal:
        print(j.no_formal(records.committed(plan.SELECTION)))
    elif args.public:
        print(json.dumps(prepare(args.reviews)[1]['summary'], ensure_ascii=False, indent=1))
    else:
        print(analyze(args.out, args.reviews)['first_grade']['text'])
