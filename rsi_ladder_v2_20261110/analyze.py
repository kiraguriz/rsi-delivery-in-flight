"""A cell's judgments (protocol.judge) and its descriptive summary: the locked public review, the two ledgers and the
native scores. Runs only after the review is locked; writes ANALYSIS.json beside it, once.

A part counts in a block when the block ran to its end, the part is clean there (protocol.clean, taken from the
review) and no request of its practice is unknown on a ledger. What a practice cost:

  original   seconds: Phase 1's and Phase 2's own wall time, summed; tokens: every request on the two phases' lanes
  ours       seconds: the group's first start to its last Actor end and its note written; tokens: the eight attempts'
             requests and the writer's
Tokens are the known tokens as booked (cache reads and writes count as input). An exam without a native score is
unscored: judge() counts it as a success of the original and as a failure of ours.

A Luna request that ended without a result and was sent again (fixes.py, from leg 4 of low-sched on; its audit row
on the ledger says so) is not an unknown request of its part: it is a known failure, and the seconds it took are in
the part's time. Its cost is not known, so the ledger keeps its reservation. In the part's tokens it counts at its
input bound (tokens); tokens_upper adds the output cap, the most it can have used. The judgments are computed both
ways (judgments, judgments_upper_bound); a token test counts as passed only if it passes both ways (final).
"""
import argparse
from collections import Counter
import json
import os
from pathlib import Path
import sqlite3
import statistics
import time

from . import protocol as c
from . import cell
from .review import NAME
from rsi_ladder_v1_20261109 import protocol as p
from luna_resend_v1_20261111 import BEFORE_OUTPUT, BROKE, DEADLINE
from opus_live_round_v1_20261109.protocol import sign_p

SHORT = {name: p.ours.MODES[name].short for name in c.OURS}
EMPTY = dict(luna_tokens=0, haiku_tokens=0, usd=0., requests=0, unknown=0, resent=0, resent_upper=0)


def output_cap():
    """The most one Luna reply may put out, from the profile the runs use."""
    import tomllib
    from opus_live_round_v1_20261109 import protocol as live

    def find(node):
        if isinstance(node, dict):
            if 'output_cap' in node:
                return node['output_cap']
            for value in node.values():
                found = find(value)
                if found is not None:
                    return found
    return int(find(tomllib.loads((live.HERE / 'luna-cpa.toml').read_text())))


def ledger(processes, ledgers=None):
    """({(run, lane): cost}, {(run, provider): totals}, [unknown rows without a lane])."""
    lanes, totals, loose = {}, {}, []
    marks = ','.join('?' * len(processes))
    cap = output_cap()
    for provider, path in (ledgers or p.LEDGERS).items():
        with sqlite3.connect(Path(path).as_uri() + '?mode=ro', uri=True) as db:
            rows = db.execute('SELECT id,run_id,operation,state,actual_tokens,estimated_usd,reserved_usd,receipt FROM calls '
                              f'WHERE run_id IN ({marks})', tuple(processes)).fetchall()
            audits = {}
            if db.execute("SELECT name FROM sqlite_master WHERE name='capacity_releases'").fetchone():
                audits = {k: json.loads(v) for k, v in db.execute('SELECT request_id,audit_json FROM capacity_releases')}
        for rid, run, operation, state, tokens, usd, reserved, receipt in rows:
            r = json.loads(receipt or '{}')
            usage = r.get('usage') or {}
            known = state in ('known', 'rejected')
            audit = audits.get(rid) or {}
            if (not known and audit.get('resent') is True and audit.get('kind') in (BEFORE_OUTPUT, BROKE, DEADLINE)
                    and r.get('lane')):
                for key, bucket in (((run, r.get('lane')), lanes), ((run, provider), totals)):
                    t = bucket.setdefault(key, dict(EMPTY, unknown_risk_usd=0., haiku_cache_read=0, haiku_input=0))
                    t[provider + '_tokens'] += int(float(r.get('input_bound') or 0))
                    t['usd'] += reserved or 0
                    t['resent'] += 1
                    t['resent_upper'] += cap
                continue
            if not known and not r.get('lane'):
                loose.append(dict(id=rid, run_id=run, provider=provider, state=state))
            for key, bucket in (((run, r.get('lane')), lanes), ((run, provider), totals)):
                t = bucket.setdefault(key, dict(EMPTY, unknown_risk_usd=0., haiku_cache_read=0, haiku_input=0))
                if known:
                    t[provider + '_tokens'] += tokens or 0
                    t['usd'] += usd or 0
                    t['requests'] += not str(operation).endswith('count_tokens')
                    if provider == 'haiku':
                        t['haiku_cache_read'] += usage.get('cache_read_input_tokens') or 0
                        t['haiku_input'] += sum(usage.get(k) or 0 for k in (
                            'input_tokens', 'cache_read_input_tokens', 'cache_creation_input_tokens'))
                else:
                    t['unknown'] += 1
                    t['unknown_risk_usd'] += reserved or 0
    return lanes, totals, loose


def reward(root, row, name='grading'):
    path = Path(root) / row['process'] / 'positions' / row['id'] / name / 'SCORE.json'
    return (cell.read(path).get('rewards') or {}).get('reward') if path.exists() else None


def add(costs):
    out = dict(EMPTY)
    for t in costs:
        for key in out:
            out[key] += t.get(key, 0)
    return out


def exams_of(rows, block, part):
    mine = [r for r in rows if r['block'] == block and r['part'] == part and r['kind'] == 'exam']
    scored = [r for r in mine if r['reward'] is not None]
    return dict(exam_successes=sum(r['reward'] == 1 for r in scored), exam_unscored=p.EXAMS - len(scored),
                exam_median_active_seconds=med(r['active_seconds'] for r in mine))


def med(values):
    values = [v for v in values if v is not None]
    return round(statistics.median(values), 1) if values else None


def refilled(seconds, slots, stagger):
    """The wall time these attempts, in their start order, would have taken with a free slot refilled at once."""
    free, last, end = [0.] * slots, -stagger, 0.
    for d in seconds:
        i = free.index(min(free))
        start = max(free[i], last + stagger)
        free[i] = last_end = start + d
        last, end = start, max(end, last_end)
    return end


def entries(review, rows, lanes):
    """One entry per started block; a part's name is a key only where the part counts."""
    groups = {(g['block'], g['mode']): g for g in review['groups']}
    phases = {(x['block'], x['phase']): x for x in review['phases']}
    out = []
    for b in sorted(review['blocks'], key=lambda x: x['block']):
        block, run = b['block'], b['process']
        e = dict(block=block, leg=b['leg'], finished=b['finished'], whole=b['whole'], left_out={})
        if not b['finished']:
            e['left_out'] = {name: 'the block was cut by the end of its leg' for name in c.PARTS}
            out.append(e)
            continue
        cost = lambda lane: lanes.get((run, lane), EMPTY)                                    # noqa: E731
        e['none'] = exams_of(rows, block, 'none')
        both = add(cost(f'b{block:02d}-{ph}') for ph in ('phase1', 'phase2'))
        if not b['clean']['original']:
            e['left_out']['original'] = 'a phase did not run to its end'
        elif both['unknown']:
            e['left_out']['original'] = 'an unknown request'
        else:
            one, two = phases[(block, 'phase1')], phases[(block, 'phase2')]
            e['original'] = dict(
                seconds=one['wall_seconds'] + two['wall_seconds'], tokens=both['luna_tokens'] + both['haiku_tokens'],
                resent=both['resent'], tokens_upper=both['luna_tokens'] + both['haiku_tokens'] + both['resent_upper'],
                phase2_tokens_upper=sum(cost(f'b{block:02d}-phase2')[k] for k in ('luna_tokens', 'haiku_tokens', 'resent_upper')),
                phase1_seconds=one['wall_seconds'], phase2_seconds=two['wall_seconds'],
                phase1_tokens=sum(cost(f'b{block:02d}-phase1')[k] for k in ('luna_tokens', 'haiku_tokens')),
                phase2_tokens=sum(cost(f'b{block:02d}-phase2')[k] for k in ('luna_tokens', 'haiku_tokens')),
                phase2=dict(status=two['status'], target_cycles=two['target_cycles'],
                            practice_projects=two['practice_projects'], ceiling=two['machine_ceiling_reached'],
                            time_limits_inspected=two['time_limits_inspected']),
                usd=round(both['usd'], 4), **exams_of(rows, block, 'phase2'),
                phase1_exams=exams_of(rows, block, 'phase1'))
        for name in c.OURS:
            short = SHORT[name]
            mine = [r for r in rows if r['block'] == block and r['part'] == short and r['kind'] == 'attempt']
            g = groups.get((block, name))
            writer = cost('writer-' + g['group']) if g else EMPTY
            total = add([r for r in mine] + [writer])
            if not b['clean'][name] or g is None:
                e['left_out'][name] = 'an attempt without a native score, or an unknown writer request'
            elif total['unknown'] or any(r['reward'] is None for r in mine):
                e['left_out'][name] = 'an unknown request'
            else:
                with_note = [r for r in mine if r['note_delivered']]
                e[name] = dict(
                    seconds=g['practice_seconds'], actor_seconds=g['seconds'],
                    tokens=total['luna_tokens'] + total['haiku_tokens'], usd=round(total['usd'], 4),
                    resent=total['resent'],
                    tokens_upper=total['luna_tokens'] + total['haiku_tokens'] + total['resent_upper'],
                    writer_tokens=writer['luna_tokens'] + writer['haiku_tokens'],
                    successes=sum(r['reward'] == 1 for r in mine), note=g['note_ready_seconds'] is not None,
                    note_ready_seconds=g['note_ready_seconds'], source_seconds=g['source_seconds'],
                    got_note=len(with_note), successes_with_note=sum(r['reward'] == 1 for r in with_note),
                    successes_without_note=sum(r['reward'] == 1 for r in mine if not r['note_delivered']),
                    statuses=dict(Counter(str(r['actor_status']) for r in mine)), early_items=g['early_items'],
                    refilled_seconds=refilled(g['attempt_seconds'], p.ours.GROUP_SLOTS, p.ours.STAGGER_SECONDS),
                    **exams_of(rows, block, short))
        out.append(e)
    return out


def describe(blocks, rows, totals, loose):
    """What is reported beside the judgments."""
    def exams(key, sub=None):
        vs = [(b[key] if sub is None else b[key][sub]) for b in blocks if key in b]
        return dict(blocks=len(vs), successes=sum(v['exam_successes'] for v in vs),
                    unscored=sum(v['exam_unscored'] for v in vs), exams=p.EXAMS * len(vs),
                    median_active_seconds=med(v['exam_median_active_seconds'] for v in vs))

    def against_none(key, sub=None):
        pairs = [((b[key] if sub is None else b[key][sub])['exam_successes'], b['none']['exam_successes'])
                 for b in blocks if key in b and 'none' in b]
        more, fewer = sum(a > n for a, n in pairs), sum(a < n for a, n in pairs)
        return dict(blocks=len(pairs), more=more, fewer=fewer, tied=len(pairs) - more - fewer, sign_p=sign_p(more, fewer))
    out = dict(exams=dict(none=exams('none'), original_phase1=exams('original', 'phase1_exams'),
                          original=exams('original'), **{name: exams(name) for name in c.OURS}),
               against_no_memory=dict(original_phase1=against_none('original', 'phase1_exams'),
                                      original=against_none('original'), **{name: against_none(name) for name in c.OURS}))
    none = out['exams']['none']
    out['p'] = round(none['successes'] / none['exams'], 3) if none['exams'] else None
    out['practice'] = {}
    for name in ('original',) + c.OURS:
        vs = [b[name] for b in blocks if name in b]
        entry = dict(blocks=len(vs), median_seconds=med(v['seconds'] for v in vs), median_tokens=med(v['tokens'] for v in vs),
                     usd=round(sum(v['usd'] for v in vs), 2), resent_after_upstream_error=sum(v['resent'] for v in vs))
        if name == 'original':
            entry.update(median_phase1_seconds=med(v['phase1_seconds'] for v in vs),
                         median_phase2_seconds=med(v['phase2_seconds'] for v in vs),
                         phase2_ended=dict(Counter(str(v['phase2']['status']) for v in vs)),
                         phase2_at_ceiling=sum(bool(v['phase2']['ceiling']) for v in vs),
                         phase2_target_cycles=[v['phase2']['target_cycles'] for v in vs])
        else:
            statuses = Counter()
            for v in vs:
                statuses.update(v['statuses'])
            entry.update(successes=sum(v['successes'] for v in vs), attempts=p.ours.GROUP_ATTEMPTS * len(vs),
                         groups_with_note=sum(v['note'] for v in vs),
                         median_note_ready_seconds=med(v['note_ready_seconds'] for v in vs),
                         with_note=f"{sum(v['successes_with_note'] for v in vs)}/{sum(v['got_note'] for v in vs)}",
                         without_note=f"{sum(v['successes_without_note'] for v in vs)}/"
                                      f"{sum(p.ours.GROUP_ATTEMPTS - v['got_note'] for v in vs)}",
                         statuses=dict(statuses))
        out['practice'][name] = entry
    both = [b for b in blocks if 'live' in b and 'on_finish' in b]
    out['live_against_on_finish'] = dict(
        time=c.ratio_test(both, 'live', 'on_finish', 'seconds'), tokens=c.ratio_test(both, 'live', 'on_finish', 'tokens'),
        successes=dict(live=sum(b['live']['successes'] for b in both), on_finish=sum(b['on_finish']['successes'] for b in both)),
        judged=False)
    rounds = [b for b in blocks if 'round' in b and 'on_finish' in b]
    actual = sum(b['round']['actor_seconds'] for b in rounds)
    out['refilling'] = dict(
        blocks=len(rounds), round_seconds=actual, round_refilled_seconds=sum(b['round']['refilled_seconds'] for b in rounds),
        on_finish_seconds=sum(b['on_finish']['actor_seconds'] for b in rounds),
        reading='round_refilled_seconds is the round groups\' own attempts laid out with a free slot refilled at once: '
                'the part of the gap to on_finish above it is scheduling, the part below it is sharing') if rounds else None
    graded = [r for r in rows if r['reward'] is not None]
    out['second_grading'] = dict(graded=sum(r['reward2'] is not None for r in graded),
                                 agree=sum(r['reward2'] == r['reward'] for r in graded if r['reward2'] is not None))
    out['ledger'] = {f'{run} {provider}': dict(
        requests=t['requests'], tokens=t[provider + '_tokens'], estimated_usd=round(t['usd'], 4), unknown=t['unknown'],
        unknown_risk_usd=round(t['unknown_risk_usd'], 4), resent_after_upstream_error=t['resent'],
        **(dict(cache_read_share=round(t['haiku_cache_read'] / t['haiku_input'], 3) if t['haiku_input'] else None)
           if provider == 'haiku' else {})) for (run, provider), t in sorted(totals.items())}
    out['unknown_requests_without_a_lane'] = loose
    return out


def without_result(processes):
    """How many Luna requests ended without a result, by kind and by whether they were sent again, over the legs
    that recorded it (from leg 4 of low-sched on)."""
    out = Counter()
    for leg in processes:
        out.update(f"{e.get('kind')} {'resent' if e.get('resent') else 'not resent'}"
                   for e in leg.get('requests_without_result') or [])
    return dict(out)


def upper(blocks):
    """The same blocks with every part's tokens at their upper bound (a resent request at its input bound plus the
    output cap)."""
    out = []
    for b in blocks:
        row = dict(b)
        for name in ('original',) + c.OURS:
            if name in b:
                row[name] = dict(b[name], tokens=b[name]['tokens_upper'])
                if 'phase2_tokens_upper' in b[name]:
                    row[name]['phase2_tokens'] = b[name]['phase2_tokens_upper']
        out.append(row)
    return out


def final(judged, bound, *later):
    """What the cell says. judged, bound: the judgments over all blocks, with resent requests' tokens at their input
    bound and at their upper bound. later: the same two over the blocks from protocol.DEFAULTS_FROM on, when the cell
    has earlier ones. A test passes only if it passes every way; the exam guard and the number of pairs must hold
    every way."""
    ways = (judged, bound) + later
    out = dict(primary={}, phase2_alone={})
    for version, v in judged['primary'].items():
        each = [w['primary'][version] for w in ways]
        time_ok = all(e['time']['passed'] for e in each)
        tokens_ok = all(e['tokens']['passed'] for e in each)
        held = [e['reading'] for e in each if e['reading'] in ('incomplete', 'fewer_exam_successes')]
        reading = ('incomplete' if 'incomplete' in held else held[0]) if held else (
            'faster_and_cheaper' if time_ok and tokens_ok else 'faster_only' if time_ok
            else 'cheaper_only' if tokens_ok else 'neither')
        out['primary'][version] = dict(reading=reading, time_passed=time_ok, tokens_passed=tokens_ok,
                                       tokens_passed_at_input_bound=v['tokens']['passed'],
                                       tokens_passed_at_upper_bound=bound['primary'][version]['tokens']['passed'])
        if later:
            mine = [w['primary'][version] for w in later]
            out['primary'][version]['from_block_%d_on' % c.DEFAULTS_FROM] = dict(
                pairs=mine[0]['pairs'], reading=mine[0]['reading'], time_passed=mine[0]['time']['passed'],
                tokens_passed=all(e['tokens']['passed'] for e in mine))
        alone = [w['phase2_alone'][version] for w in ways]
        out['phase2_alone'][version] = dict(time_passed=all(e['time']['passed'] for e in alone),
                                            tokens_passed=all(e['tokens']['passed'] for e in alone))
    out['ablation'] = dict(reading=judged['ablation']['reading'])           # its tokens are reported, not judged
    return out


def analyze(out, *, data=None, ledgers=None):
    out = Path(out)
    review = cell.read(out / NAME)
    if review['scores_read'] is not False:
        raise RuntimeError('The review must be locked before scores are read')
    data = Path(data or p.OUT_ROOT)
    lanes, totals, loose = ledger([x['process'] for x in review['processes']], ledgers)
    rows = []
    for r in review['rows']:
        if r['started']:
            cost = lanes.get((r['process'], r['id']), EMPTY)
            rows.append(dict(r, reward=reward(data, r) if r['graded'] else None, reward2=reward(data, r, 'grading2'),
                             **{k: cost[k] for k in EMPTY}))
    blocks = entries(review, rows, lanes)
    judged, bound = c.judge(blocks), c.judge(upper(blocks))
    kept = [b for b in blocks if b['block'] >= c.DEFAULTS_FROM]
    later = (c.judge(kept), c.judge(upper(kept))) if len(kept) < len(blocks) else ()
    said = final(judged, bound, *later)
    value = dict(utc=time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime()), cell_id=review['cell_id'],
                 review_sha256=p.sha(out / NAME), final=said, judgments=judged, judgments_upper_bound=bound,
                 original_defaults_from_block=c.DEFAULTS_FROM,
                 **(dict(judgments_from_that_block=later[0], judgments_from_that_block_upper_bound=later[1])
                    if later else {}),
                 readings=dict({v: c.READINGS['primary'][said['primary'][v]['reading']] for v in said['primary']},
                               ablation=c.READINGS['ablation'][said['ablation']['reading']]),
                 descriptive=dict(describe(blocks, rows, totals, loose),
                                  luna_requests_without_a_result=without_result(review['processes'])),
                 blocks=blocks, rows=rows)
    fd = os.open(out / 'ANALYSIS.json', os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o644)        # written once
    with os.fdopen(fd, 'w') as f:
        json.dump(value, f, ensure_ascii=False, indent=1)
    return value


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--out', type=Path, required=True)
    value = analyze(parser.parse_args().out)
    print(json.dumps({k: value[k] for k in ('final', 'readings', 'judgments', 'descriptive')}, ensure_ascii=False, indent=1))
