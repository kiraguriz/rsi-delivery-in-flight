"""The pre-registered analysis of v5 (PREREGISTRATION.zh-CN.md), written and frozen before any block runs.
v15 (PREREGISTRATION_V15.zh-CN.md): three arms; each pre-registered question (protocol.QUESTIONS: on_finish/sync,
live/on_finish) is judged by v5's rules on its own per-block log ratios and exam difference; live/sync is reported;
E pools the three arms' memory against empty memory; no interim stop. Below, "live" and "sync" read as an arm and the
arm it is compared with.

    <venv>/python -B -m rsi_share_v15.analyze interim BLOCK:RUN[,RUN...] [BLOCK:RUN ...]   # tokens only
    <venv>/python -B -m rsi_share_v15.analyze final BLOCK:RUN[,RUN...] [BLOCK:RUN ...]     # the end

A block is given as all its runs (the first and every continuation; a run is an id under protocol.BASE or a
path). A block is valid when both arms completed, the implementation check passed and every exam ended (scored
or missing); the first protocol.PRIMARY_BLOCKS valid blocks in block order are analysed, spares replacing void
blocks. The implementation check reads only sharing records:
  * sync: nothing reached a working or later branch; every branch started from the pre-wave memory;
  * live: every branch started from the latest bank; bank changes and notes made while siblings worked
    reached them (at least one delivery whenever one was due).
Per block and arm, from the attempt that completed (its run and attempt number):
  * execution tokens, the primary cost: input plus output of every request of the branches (Actors,
    Verifiers, Actors' context summaries);
  * commit tokens: the memory commits (distillation and reconciliation), reported with the total.
The Curriculum (shared), interrupted attempts, gateway failures and unknown requests (counted at their
reservation) are listed apart.

interim: after the INTERIM_BLOCK-th valid block, prints only whether the pre-registered rule stops the
experiment; no score file is opened and no ratio is printed.
final: G = geometric mean over blocks of live/sync execution tokens with a one-sided t test of the per-block
log ratios (alpha 0.10); D = mean per-block (live - sync) exam success; E = mean per-block (memory - empty)
exam success; then the pre-registered outcome. Scores are read here only.

v7 (SPEC.zh-CN.md E): tokens come from the common usage the transport writes (input with cache hits, output with
reasoning; transport.py). The primary cost is unchanged: input plus output of known results. An unknown request, an
invalid receipt or a reply without usage is booked at its reservation (input estimate + the 128,000 output cap),
never from the text received, and listed apart; it never enters the primary cost: each stops its attempt, so a
completed attempt holds none. That is an implementation check (round 3): a reservation inside a completed attempt
(reserved_in_completed_attempts > 0) voids the block (implementation['ledger']). Cash is reported apart and never
enters a rule: the known amounts at the frozen prices, the requests whose price is unknown (counted, never as 0),
and the upper bound of the reserved requests. Rate-limited attempts, recovered results and requests not sent are
listed apart as infrastructure; so are the requests a stop ended (stopped_requests: cancelled by id or abandoned
unsent; a stopped attempt is never the completed one), the endpoint compactions (endpoint mode) and the safety
compactions (any mode), each counted on its own.
"""
import json
import math
import re
import statistics
import sys
from collections import Counter, defaultdict
from pathlib import Path

from . import protocol

SAVES_G, COSTS_G = 0.85, 1.18          # the pre-registered thresholds
WORSE_D, SAVES_D = -0.30, -0.15
INTERIM_STOP_G = 1.05
ALPHA = 0.10
T90 = {1: 3.078, 2: 1.886, 3: 1.638, 4: 1.533, 5: 1.476, 6: 1.440, 7: 1.415, 8: 1.397, 9: 1.383, 10: 1.372,
       11: 1.363}                       # one-sided 0.90 quantiles of Student's t by degrees of freedom
UNKNOWN = {'unknown', 'invalid_receipt', 'known_no_usage', 'no_outcome'}   # booked at their reservation
# v15: the pairs every block reports: the two pre-registered questions, then live/sync (reported, not judged)
PAIRS = tuple(protocol.QUESTIONS) + (('live', 'sync'),)


def resolve(run):
    return Path(run) if '/' in str(run) else protocol.BASE / str(run)


def requests(run):
    """Every request of a run: tokens of a known result (common usage); an unknown one counts at its reservation.
    Cash: the known amount, None when a needed price is unknown; a reserved request carries its upper bound."""
    for root in sorted((Path(run) / 'requests').glob('*')):
        try:
            request = json.loads((root / 'REQUEST.json').read_text())
        except (OSError, ValueError):
            continue
        outcome = json.loads((root / 'OUTCOME.json').read_text()) if (root / 'OUTCOME.json').is_file() else {}
        state = outcome.get('state', 'no_outcome')
        usage = outcome.get('usage') or {}
        reserved = (request.get('input_reservation', 0) + request.get('output_reservation', 0)
                    if state in UNKNOWN else 0)
        cash = (outcome.get('cash') or {}).get('amount') if state == 'known' else None
        bound = (outcome.get('cash_reserved') or {}).get('amount') if state in UNKNOWN else None
        yield dict(phase=request['phase'], position=request['position'], role=request['role'], state=state,
                   kind=request.get('kind', 'turn'), input=usage.get('input') or 0, output=usage.get('output') or 0,
                   cached_input=usage.get('cached_input'), reasoning=usage.get('reasoning'),
                   cache_write=usage.get('cache_write'), reserved=reserved, cash=cash, cash_reserved=bound,
                   priced=state != 'known' or cash is not None, recovered=outcome.get('recovered'),
                   compact_reason=request.get('compact_reason'), stopped=bool(outcome.get('stopped')),
                   rate_limited=outcome.get('rate_limited_attempts') or 0)


def cash_total(rows):
    """Known cash at the frozen prices, apart from the primary cost: never 0 for an unknown price."""
    known = [r for r in rows if r['state'] == 'known']
    reserved = [r for r in rows if r['state'] in UNKNOWN]
    return dict(currency='USD', known_amount=round(sum(r['cash'] for r in known if r['cash'] is not None), 9),
                known_requests=len(known), unpriced_requests=sum(1 for r in known if r['cash'] is None),
                complete=all(r['cash'] is not None for r in known),
                reserved_requests=len(reserved),
                reserved_upper_bound=round(sum(r['cash_reserved'] for r in reserved if r['cash_reserved'] is not None),
                                           9),
                reserved_unpriced=sum(1 for r in reserved if r['cash_reserved'] is None))


def split_label(phase):
    """'phase1-live#a2' -> ('phase1-live', 2)."""
    base, _, attempt = phase.partition('#a')
    return base, int(attempt) if attempt else 1


def chain(runs):
    """The runs of one block: one block, and every continuation's earlier runs given too."""
    names, blocks = {r.name for r in runs}, set()
    for run in runs:
        pilot = json.loads((run / 'PILOT.json').read_text())
        if pilot.get('runner') not in protocol.RUNNERS:
            raise RuntimeError(f'{run} is not a run of this experiment')
        blocks.add(pilot['block'])
        missing = set(pilot.get('resume_from_ids', [])) - names
        if missing:
            raise RuntimeError(f'{run} continues {sorted(missing)}, which are not given')
    if len(blocks) != 1:
        raise RuntimeError('The runs of a block name different blocks')
    return blocks.pop()


def completed_arms(runs):
    found = {}
    for run in runs:
        for result in sorted((run / 'phase1').glob('*/PHASE1_RESULT.json')):
            record = json.loads(result.read_text())
            found[record['arm']] = dict(record, run=run, lineage=result.parent)
    return found


def sharing_events(lineage):
    return [json.loads(line) for line in (Path(lineage) / 'SHARING_EVENTS.jsonl').read_text().splitlines()]


def sharing_counts(events):
    kinds = Counter(e['kind'] for e in events)
    first = [e for e in events if e['kind'] == 'note_first_delivery']
    started = [e for e in events if e['kind'] == 'branch_started']
    return dict(notes_written=kinds['note_written'], memory_delivered=kinds['memory_delivered'],
                memory_push_failed=kinds['memory_push_failed'], note_deliveries=len(first),
                early_note_deliveries=sum(e['early'] for e in first), notes_used=kinds['note_used'],
                early_notes_used=sum(1 for e in events if e['kind'] == 'note_used' and e['early']),
                branches_started_with_memory=sum(1 for e in started if e['memory_version']),
                start_versions={e['branch']: e['memory_version'] for e in started},
                verifier_reports_masked=kinds['verifier_report_masked'])


NOTE_FILE = re.compile(re.escape(protocol.NOTE_DIR) + r'/wave_\d+-(.+)-n\d+\.md')


def implementation(events, arm):
    """Whether the arm's code delivered what its visibility says (sharing records only, no model behaviour).
    v15: on_finish delivers the bank only at commits, without the raw notes of authors not yet committed, and never
    a note to [TEAM NOTES]."""
    counts = sharing_counts(events)
    if arm == 'on_finish':
        latest, starts_ok, memory_due, working, committed, leaked = 0, True, False, set(), set(), []
        for event in events:
            kind = event['kind']
            if kind == 'memory_published':
                latest, working = event['version'], set(event.get('working', []))
                committed.add(event['author'])
                leaked += [n for n in event.get('files', {}) if NOTE_FILE.fullmatch(n)
                           and NOTE_FILE.fullmatch(n).group(1) not in committed]
            elif kind == 'branch_started':
                starts_ok &= event['memory_version'] == latest
            elif kind == 'actor_request':
                memory_due |= event['recipient'] in working
        ok = (starts_ok and (counts['memory_delivered'] > 0 or not memory_due) and counts['note_deliveries'] == 0
              and not leaked)
        return dict(ok=ok, starts_from_latest=starts_ok, memory_due=memory_due, notes_leaked=leaked,
                    memory_delivered=counts['memory_delivered'], note_deliveries=counts['note_deliveries'])
    if not protocol.VISIBLE[arm]:
        ok = (counts['memory_delivered'] == counts['note_deliveries'] == 0
              and not any(counts['start_versions'].values()))
        return dict(ok=ok, **{k: counts[k] for k in ('memory_delivered', 'note_deliveries')})
    latest, starts_ok, memory_due, notes_due, working, authors = 0, True, False, False, {}, []
    for event in events:
        kind = event['kind']
        if kind == 'memory_published':
            latest = event['version']
            working = {name: latest for name in event.get('working', [])}
        elif kind == 'branch_started':
            starts_ok &= event['memory_version'] == latest
        elif kind == 'note_written':
            authors.append(event['note']['author'])
        elif kind == 'actor_request':
            memory_due |= event['recipient'] in working
            notes_due |= any(author != event['recipient'] for author in authors)
    ok = (starts_ok and (counts['memory_delivered'] > 0 or not memory_due)
          and (counts['note_deliveries'] > 0 or not notes_due))
    return dict(ok=ok, starts_from_latest=starts_ok, memory_due=memory_due, notes_due=notes_due,
                memory_delivered=counts['memory_delivered'], note_deliveries=counts['note_deliveries'])


def exam_states(runs):
    """Each exam position's final state and directory; STOPPED exams were started again and are skipped."""
    states = {}
    for run in runs:
        for root in sorted((run / 'phase3').glob('t*')):
            if (root / 'STOPPED.json').is_file():
                continue
            base = root.name[:-3] if root.name.endswith('-r2') else root.name
            if (root / 'RESULT.json').is_file():
                if not (root / 'PUBLIC_LOCK.json').is_file():
                    raise RuntimeError(f'{root} has a result but no public lock')
                states[base] = ('scored', root)
            elif root.name.endswith('-r2') or base not in states:
                states[base] = ('missing' if root.name.endswith('-r2') else 'interrupted', root)
    return states


def exams_ended(runs):
    states = exam_states(runs)
    expected = {f't{k:02d}-{arm}' for arm in protocol.ARMS for k in range(1, protocol.EXAMS_PER_ARM + 1)}
    expected |= {f't{k:02d}-empty' for k in range(1, protocol.EMPTY_EXAMS + 1)}
    return set(states) == expected and all(state != 'interrupted' for state, _ in states.values())


def block(number, runs):
    """Costs and checks of one block; opens no score."""
    runs = [resolve(r) for r in runs]
    if chain(runs) != number:
        raise RuntimeError(f'The runs given for block {number} are runs of another block')
    arms = completed_arms(runs)
    if set(arms) != set(protocol.ARMS):
        return dict(block=number, complete=False, valid=False, arms=sorted(arms), runs=[str(r) for r in runs])
    cost = {arm: dict(execution=0, commit=0) for arm in protocol.ARMS}
    per_project = {arm: defaultdict(int) for arm in protocol.ARMS}
    apart = dict(curriculum=0, interrupted_attempts=defaultdict(int), unknown_requests=0, unknown_reserved=0,
                 known_http_errors=0, rate_limited_attempts=0, recovered=Counter(), not_sent=0, stopped_requests=0,
                 endpoint_compactions=0, safety_compactions=0, reserved_in_completed_attempts=0)
    rows_by_arm, all_rows = {arm: [] for arm in protocol.ARMS}, []
    for run in runs:
        for r in requests(run):
            total = r['input'] + r['output'] + r['reserved']
            all_rows.append(r)
            apart['unknown_requests'] += r['state'] in UNKNOWN
            apart['unknown_reserved'] += r['reserved']
            apart['known_http_errors'] += r['state'] == 'known_http_error'
            apart['rate_limited_attempts'] += r['rate_limited']
            apart['not_sent'] += r['state'] == 'not_sent'
            apart['stopped_requests'] += r['stopped']
            apart['endpoint_compactions'] += r['kind'] == 'compact' and r['compact_reason'] != 'safety'
            apart['safety_compactions'] += r['kind'] == 'compact' and r['compact_reason'] == 'safety'
            if r['recovered']:
                apart['recovered'][r['recovered']] += 1
            phase, attempt = split_label(r['phase'])
            if phase == 'curriculum':
                apart['curriculum'] += total
                continue
            kind, _, arm = phase.partition('-')
            if kind not in {'phase1', 'commit'} or arm not in protocol.ARMS:
                continue
            if run != arms[arm]['run'] or attempt != arms[arm]['attempt']:
                apart['interrupted_attempts'][arm] += total
                continue
            # PREREGISTRATION: requests booked at their reservation are listed apart, never in the primary metric.
            # Such a request stops its attempt, so a completed attempt holds none; more than 0 voids the block.
            apart['reserved_in_completed_attempts'] += r['reserved']
            known = r['input'] + r['output']
            cost[arm]['execution' if kind == 'phase1' else 'commit'] += known
            rows_by_arm[arm].append(r)
            if kind == 'phase1':
                per_project[arm][r['position']] += known
    events = {arm: sharing_events(arms[arm]['lineage']) for arm in protocol.ARMS}
    checks = {arm: implementation(events[arm], arm) for arm in protocol.ARMS}
    reserved_inside = apart['reserved_in_completed_attempts']
    checks['ledger'] = dict(ok=reserved_inside == 0, reserved_in_completed_attempts=reserved_inside)
    if reserved_inside:
        print(f'block {number}: {reserved_inside} reserved tokens inside a completed attempt; the block is void '
              '(implementation check)', file=sys.stderr)
    ended = exams_ended(runs)
    starts = {arm: sharing_counts(events[arm])['start_versions'] for arm in protocol.ARMS}

    def log_ratio(arm, base, kind):
        a = sum(cost[arm].values()) if kind == 'total' else cost[arm][kind]
        b = sum(cost[base].values()) if kind == 'total' else cost[base][kind]
        return math.log(a / b) if a and b else float('nan')

    # v15: each pre-registered question (protocol.QUESTIONS) and live/sync, reported
    ratios = {f'{arm}/{base}': dict(execution=log_ratio(arm, base, 'execution'),
                                    commit=log_ratio(arm, base, 'commit'), total=log_ratio(arm, base, 'total'),
                                    by_project={p: math.log(per_project[arm][p] / per_project[base][p])
                                                for p in sorted(per_project[base])
                                                if per_project[base][p] and per_project[arm].get(p)})
              for arm, base in PAIRS}

    return dict(block=number, runs=[str(r) for r in runs], complete=True, exams_ended=ended,
                valid=ended and all(c['ok'] for c in checks.values()), implementation=checks,
                tokens={arm: dict(cost[arm], total=sum(cost[arm].values())) for arm in protocol.ARMS},
                log_ratios=ratios,
                execution_tokens_by_project={arm: dict(v) for arm, v in per_project.items()},
                project_start_memory_version=starts,
                sharing={arm: sharing_counts(events[arm]) for arm in protocol.ARMS},
                verifier_pass={arm: Counter(arms[arm]['outcomes'].values()).get('PASS', 0) for arm in protocol.ARMS},
                attempts={arm: arms[arm]['attempt'] for arm in protocol.ARMS},
                cash=dict(by_arm={arm: cash_total(rows_by_arm[arm]) for arm in protocol.ARMS},
                          block=cash_total(all_rows), note='reported apart; never in a rule'),
                apart=dict(apart, interrupted_attempts=dict(apart['interrupted_attempts']),
                           recovered=dict(apart['recovered'])))


def valid_blocks(specs):
    blocks = sorted((block(number, runs) for number, runs in specs), key=lambda b: b['block'])
    return blocks, [b for b in blocks if b['valid']][:protocol.PRIMARY_BLOCKS]


def interim(specs):
    """After the INTERIM_BLOCK-th valid block: stop or continue, and nothing else. v15: no interim stop."""
    _, valid = valid_blocks(specs)
    if protocol.INTERIM_BLOCK is None or len(valid) < protocol.INTERIM_BLOCK:
        return dict(valid_blocks=len(valid), interim_due=False)
    first = valid[:protocol.INTERIM_BLOCK]
    g = math.exp(sum(b['log_ratios']['live/sync']['execution'] for b in first) / len(first))
    return dict(valid_blocks=len(valid), interim_due=True, stop=g >= INTERIM_STOP_G)


def exam_scores(runs):
    """Per condition: successes among scored exams, missing, programs that read memory, exam tokens."""
    runs = [resolve(r) for r in runs]
    tokens = defaultdict(int)
    for run in runs:
        for r in requests(run):
            if split_label(r['phase'])[0] == 'phase3':
                tokens[(str(run), r['position'])] += r['input'] + r['output'] + r['reserved']
    rows = defaultdict(lambda: dict(success=0, scored=0, missing=0, read_memory=0, grounded=0, tokens=[]))
    for base, (state, root) in sorted(exam_states(runs).items()):
        row = rows[base.split('-', 1)[1]]
        if state != 'scored':
            row['missing'] += 1
            continue
        result = json.loads((root / 'RESULT.json').read_text())
        lock = json.loads((root / 'PUBLIC_LOCK.json').read_text())
        row['scored'] += 1
        row['success'] += int(result['score'].get('rewards', {}).get('reward') == 1)
        row['read_memory'] += int(lock.get('memory_reads', 0) > 0)
        row['grounded'] += int(bool(lock.get('grounded_verdict')))
        row['tokens'].append(tokens[(str(root.parent.parent), root.name)])
    return dict(rows)


def mean_and_bound(values):
    """Mean, standard error and one-sided 90% lower bound over blocks (nan when fewer than two)."""
    values = [v for v in values if not math.isnan(v)]
    if not values:
        return float('nan'), float('nan'), float('nan')
    m = sum(values) / len(values)
    if len(values) < 2:
        return m, float('nan'), float('nan')
    se = statistics.stdev(values) / math.sqrt(len(values))
    return m, se, m - T90[len(values) - 1] * se


def rate(row):
    return row['success'] / row['scored'] if row['scored'] else float('nan')


def judge(valid, runs, arm, base):
    """One comparison (arm against base) over the valid blocks, by the pre-registered rules."""
    r = [b['log_ratios'][f'{arm}/{base}']['execution'] for b in valid]
    n, m = len(r), sum(r) / len(r)
    sd = statistics.stdev(r)
    t = m / (sd / math.sqrt(n)) if sd else math.copysign(math.inf, m) if m else 0.0
    g = math.exp(m)
    d_blocks, missing_as_failure = [], []
    for b in valid:
        exam = b['exam']
        d_blocks.append(rate(exam[arm]) - rate(exam[base]))
        missing_as_failure.append((exam[arm]['success'] - exam[base]['success']) / protocol.EXAMS_PER_ARM)
    d, d_se, _ = mean_and_bound(d_blocks)
    crit = T90[n - 1]
    if d <= WORSE_D:
        outcome = '考试明显变差'
    elif g <= SAVES_G and t <= -crit and d >= SAVES_D:
        outcome = '更省'
    elif g >= COSTS_G and t >= crit:
        outcome = '更费'
    else:
        outcome = '判不出'
    g_total = math.exp(sum(b['log_ratios'][f'{arm}/{base}']['total'] for b in valid) / n)
    g_commit = math.exp(sum(b['log_ratios'][f'{arm}/{base}']['commit'] for b in valid) / n)
    return dict(n=n, G=g, log_ratio_mean=m, log_ratio_sd=sd, t=t, t_critical=crit, D=d, D_se=d_se,
                D_missing_as_failure=sum(missing_as_failure) / n, outcome=outcome,
                total_not_cheaper=(outcome == '更省' and g_total >= 1), G_total=g_total, G_commit=g_commit,
                blocks_cheaper=sum(x < 0 for x in r), per_block=r)


def final(specs):
    """The end of the experiment: the pre-registered outcome of each question over the valid blocks (v15:
    protocol.QUESTIONS, judged alike; live/sync reported); E pools the three arms' memory against empty memory."""
    blocks, valid = valid_blocks(specs)
    runs = {b['block']: b['runs'] for b in blocks}
    out = dict(blocks=[{k: b[k] for k in ('block', 'complete', 'valid')} for b in blocks],
               valid_blocks=[b['block'] for b in valid])
    if len(valid) < protocol.MIN_BLOCKS:
        return dict(out, outcome='判不出（有效块不足）', detail=valid)
    e_blocks = []
    for b in valid:
        exam = exam_scores(runs[b['block']])
        b['exam'] = exam
        memory = dict(success=sum(exam[arm]['success'] for arm in protocol.ARMS),
                      scored=sum(exam[arm]['scored'] for arm in protocol.ARMS))
        e_blocks.append(rate(memory) - rate(exam['empty']))
    e, e_se, e_lower = mean_and_bound(e_blocks)
    questions = {f'{arm}/{base}': judge(valid, runs, arm, base) for arm, base in protocol.QUESTIONS}
    reported = {f'{arm}/{base}': judge(valid, runs, arm, base) for arm, base in PAIRS
                if (arm, base) not in protocol.QUESTIONS}
    exam_tokens = {}
    for condition in tuple(protocol.ARMS) + ('empty',):
        values = [x for b in valid for x in b['exam'][condition]['tokens'] if x > 0]
        exam_tokens[condition] = math.exp(sum(map(math.log, values)) / len(values)) if values else float('nan')
    cash = {arm: round(sum(b['cash']['by_arm'][arm]['known_amount'] for b in valid), 9) for arm in protocol.ARMS}
    cash_complete = all(b['cash']['block']['complete'] for b in valid)
    return dict(out, n=len(valid), questions=questions, reported=reported, alpha=ALPHA,
                outcomes={k: v['outcome'] for k, v in questions.items()},
                cash_known_by_arm=cash, cash_complete=cash_complete,
                E=e, E_se=e_se, E_lower90=e_lower, memory_useful=bool(e_lower > 0),
                exam_tokens_geomean=exam_tokens,
                thresholds=dict(saves_g=SAVES_G, costs_g=COSTS_G, worse_d=WORSE_D, saves_d=SAVES_D, alpha=ALPHA),
                detail=valid)


def parse(argv):
    specs = []
    for spec in argv:
        number, runs = spec.split(':', 1)
        specs.append((int(number), runs.split(',')))
    return specs


def main(argv):
    mode, specs = argv[0], parse(argv[1:])
    if mode not in {'interim', 'final'}:
        raise SystemExit('usage: analyze interim|final BLOCK:RUN[,RUN...] ...')
    result = interim(specs) if mode == 'interim' else final(specs)
    print(json.dumps(result, indent=1, ensure_ascii=False, default=str))


if __name__ == '__main__':
    main(sys.argv[1:])
