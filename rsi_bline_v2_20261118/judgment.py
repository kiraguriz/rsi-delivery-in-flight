"""Frozen formal-round decision and its paired, task-weighted statistics. No cell binding."""
import bisect
from collections import defaultdict
from dataclasses import dataclass
from itertools import combinations, product
import math
import random

from . import plan

COMPARISONS = dict(primary=(plan.FINISH, plan.NEW), wave=(plan.FINISH, plan.ROUND))
# The pair minimum is three tasks with six pairs each (set 2026-11-19, before the second batch's selection was read):
# FINAL_PLAN's 24 pairs left no block to break when exactly three tasks are taken.
ALPHA, MIN_PAIRS, MIN_TASKS, MIN_PER_TASK = .05, 18, 3, 6
BOOT_SEED, BOOT_DRAWS = 20261118, 10_000
TIE_TOL = 1e-12
READINGS = {
    'both': '在途送达省时，组内做对更多。',
    'time_only': '在途送达省时。组内做对更多未测出。',
    'successes_only': '在途送达的组内做对更多。省时未测出。',
    'neither': '在途送达在用时和组内做对数上的优势均未测出。',
}
TOKEN_READING = '在途送达也更省 token。'
RULE = dict(
    primary=list(COMPARISONS['primary']), population='Selected new tasks only; one effort per task.',
    eligibility='Each paired group has a GROUP record and eight started attempts, each with a RESULT, '
                'only INTERRUPTED_KNOWN or GRADE2_FAILED markers if any, and a first native score. '
                'The writer state must be neither error nor unknown. Require practice cost and time, '
                'with no unknown or unattributed practice requests. A note is optional. '
                'Retain eligible pairs even if another group interrupts the block.',
    scoring='Only the first native grade determines success. Report second-grade agreement descriptively.',
    statistics='Average within task, then equally across represented tasks. Test log(other/on_finish) for '
               'seconds and tokens and on_finish minus other for successes. Report ratios as on_finish/other.',
    test='Exact one-sided randomization. Hold the observed earlier-arm count fixed among retained blocks '
         'within each task, independently across tasks. Count assignments at least as favorable as observed.',
    tie_tolerance_absolute=TIE_TOL, monte_carlo=False, holm_family=['seconds', 'successes', 'tokens'], alpha=ALPHA,
    minimum=dict(pairs=MIN_PAIRS, tasks=MIN_TASKS, pairs_per_task=MIN_PER_TASK),
    tokens='Test both input bound and input bound plus output cap. Use the larger exact p in Holm. '
           'Unresolved calls retain reservations. Count-token requests retain their booked zero token bound.',
    interval=dict(method='Resample paired blocks within each task with replacement; keep task sizes and weights. '
                         'Percentiles with linear interpolation. Unavailable if any included task has one pair.',
                  coverage=.95, draws=BOOT_DRAWS, seed=BOOT_SEED),
    secondary=dict(wave=list(COMPARISONS['wave']), sequential=[[plan.NEW, plan.SERIAL], [plan.FINISH, plan.SERIAL]],
                   sequential_blocks='Use the same eligible three-arm blocks for the two serial ratios. Also report '
                                     'a comparison on its own eligible pairs if it has additional blocks.',
                   note_ready='Paired pre-publication seconds and tokens for calls created strictly before readiness.',
                   delivery='All active peers, including peers with no subsequent Actor request.',
                   positions='All planned and started positions and booked costs, including broken blocks.',
                   development=plan.DEV, previously_used='Repeat primary excluding tune-mjcf and sparql-university.'),
    readings=READINGS, token_if_passed=TOKEN_READING, incomplete='Below the pair minimum, no endpoint passes.',
    sensitivity='Re-admit otherwise usable pairs excluded for an unknown request. Keep known native scores. '
                'Assign missing outcomes due to unknown requests 0 in on_finish and 1 in the other arm, then the '
                'reverse (worst and best for in-flight delivery). Preserve measured '
                'time and charge unresolved requests at reservation. Repeat both token tests and Holm. '
                'Unstarted attempts, missing group records and unrelated grading failures cannot be imputed.')


@dataclass(frozen=True)
class Pair:
    cell: str
    block: int
    left_first: bool
    left: dict
    right: dict


def strata(pairs):
    out = defaultdict(list)
    for pair in sorted(pairs, key=lambda p: (p.cell, p.block)):
        out[pair.cell].append(pair)
    return out


def denominator(pairs):
    return dict(pairs=len(pairs), tasks={
        plan.POINTS[cell]['task']: dict(cell=cell, blocks=[p.block for p in rows],
                                       left_first=[p.block for p in rows if p.left_first])
        for cell, rows in strata(pairs).items()})


def exact(values, observed):
    """Meet in the middle. Keep ties with multiplicity without materializing 70**4 draws."""
    distributions = []
    for contrasts, first in values:
        oriented = [d if earlier else -d for d, earlier in zip(contrasts, first)]
        total = math.fsum(oriented)
        scale = len(oriented) * len(values)
        distributions.append([(2 * math.fsum(chosen) - total) / scale
                              for chosen in combinations(oriented, sum(first))])
    mid = len(distributions) // 2
    right = sorted(math.fsum(x) for x in product(*distributions[mid:]))
    threshold = observed - TIE_TOL
    hits = sum(len(right) - bisect.bisect_left(right, threshold - math.fsum(x))
               for x in product(*distributions[:mid]))
    count = math.prod(map(len, distributions))
    return dict(at_least_observed=hits, assignments=count, p=hits / count)


def percentile(sorted_values, q):
    position = (len(sorted_values) - 1) * q
    i = int(position)
    return sorted_values[i] + (position - i) * (sorted_values[math.ceil(position)] - sorted_values[i])


def bootstrap(values, transform):
    if any(len(x) < 2 for x, _ in values):
        return None
    rng = random.Random(BOOT_SEED)
    draws = [0.] * BOOT_DRAWS
    for x, _ in values:
        if min(x) == max(x):
            draws = [v + x[0] for v in draws]
        else:
            for i in range(BOOT_DRAWS):
                draws[i] += math.fsum(rng.choices(x, k=len(x))) / len(x)
    draws.sort()
    return sorted(transform(percentile(draws, q) / len(values)) for q in (.025, .975))


def metric(pairs, key, *, test):
    """Reported ratios are left/right. Positive test contrasts always favor left."""
    values = []
    ratio = key != 'successes'
    for rows in strata(pairs).values():
        diffs = []
        for p in rows:
            a, b = p.left[key], p.right[key]
            diffs.append(math.log(b / a) if ratio else a - b)
        values.append((diffs, [p.left_first for p in rows]))
    if not values:
        return dict(effect=None, ci95=None, interval_status='no_pairs', test=None)
    observed = math.fsum(math.fsum(x) / len(x) for x, _ in values) / len(values)
    transform = (lambda d: math.exp(-d)) if ratio else (lambda d: d)
    ci = bootstrap(values, transform)
    return dict(effect=transform(observed), ci95=ci, interval_status='ok' if ci else 'single_pair_in_task',
                test=exact(values, observed) if test else None)


def holm(raw):
    adjusted, largest = {}, 0.
    for i, name in enumerate(sorted(raw, key=raw.get)):
        largest = max(largest, min(1., (len(raw) - i) * raw[name]))
        adjusted[name] = largest
    return adjusted


def comparison(pairs, *, primary=False):
    denom = denominator(pairs)
    metrics = {k: metric(pairs, k, test=True) for k in ('seconds', 'successes', 'tokens', 'tokens_upper')}
    raw = {k: m['test']['p'] for k, m in metrics.items()} if pairs else {}
    if raw:
        raw['tokens'] = max(raw.pop('tokens_upper'), raw['tokens'])
    result = dict(denominator=denom, metrics=metrics, p_raw=raw)
    if not primary:
        return dict(result, secondary=True)
    enough = len(pairs) >= MIN_PAIRS and sum(len(v) >= MIN_PER_TASK for v in strata(pairs).values()) >= MIN_TASKS
    adjusted = holm(raw)
    passed = {k: enough and adjusted[k] <= ALPHA for k in RULE['holm_family']}
    reading = {(True, True): 'both', (True, False): 'time_only', (False, True): 'successes_only',
               (False, False): 'neither'}[passed['seconds'], passed['successes']] if enough else 'incomplete'
    message = READINGS.get(reading, '配对不足，主判断不完整。')
    if passed['tokens']:
        message += ' ' + TOKEN_READING
    return dict(result, sufficient=enough, p_holm=adjusted, passed=passed, reading=reading, text=message)
