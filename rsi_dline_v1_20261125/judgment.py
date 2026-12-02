"""Fixed-sequence test of successes, using the B-line exact distribution and bootstrap."""
from rsi_bline_v2_20261118 import judgment as base
from . import plan

TEXT = {
    'both': '带停止工具时，在途送达让组里多做对；在以前没做过这项比较的两道题上也测出来了',
    'first_only': '多做对在新数据上重现了；只看没比过的两道题没有测出来，所以只能说“在看到过它的题上是真的”',
    'none': '以前看到的每组多做对约 2 次，在事先定好的检验里没有重现；在途送达的好处仍只有 scheduler 一道题上站得住',
    'harm': '照实报：在这些题上在途送达让组里做对更少',
    'incomplete': '配对不足，判断不完整',
}
RULE = dict(
    outcome='First native successes per group of eight; on_finish minus new_only.',
    eligibility=base.RULE['eligibility'], weighting='Equal weight for each represented task.',
    test=base.RULE['test'], alpha=.05, tie_tolerance_absolute=base.TIE_TOL,
    interval=base.RULE['interval'], first=dict(population='all', tasks=3, pairs_per_task=5),
    second=dict(population='unused', tasks=2, pairs_per_task=6),
    sequence='Test the second step only after the first passes. No multiplicity adjustment.',
    harm='A judged step with its upper 95% confidence bound strictly below zero takes precedence.',
    readings=TEXT,
)


def paired(groups):
    """Orient each retained pair by the observed group starts in its block."""
    blocks = {}
    for group in groups:
        if not group['exclusions']:
            blocks.setdefault((group['cell'], group['block']), {})[group['mode']] = group
    result = []
    for (cell, number), arms in sorted(blocks.items()):
        if arms.keys() >= set(plan.PARTS):
            b, a = arms[plan.FINISH], arms[plan.NEW]
            order = b['actual_order']
            result.append(base.Pair(cell, number, order.index(plan.FINISH) < order.index(plan.NEW), b, a))
    return result


def step(pairs, rule, *, enabled=True):
    counts = {cell: [p.block for p in rows] for cell, rows in base.strata(pairs).items()}
    enough = sum(len(blocks) >= rule['pairs_per_task'] for blocks in counts.values()) >= rule['tasks']
    judged = enabled and enough
    m = base.metric(pairs, 'successes', test=judged)
    return dict(**m, pairs=len(pairs), blocks=counts, sufficient=enough, judged=judged,
                passed=m['test']['p'] <= RULE['alpha'] if judged else None,
                status='gated' if not enabled else ('judged' if enough else 'insufficient'))


def readings(pairs):
    first = step(pairs, RULE['first'])
    unused = [p for p in pairs if plan.POINTS[p.cell]['kind'] == 'unused']
    second = step(unused, RULE['second'], enabled=first['passed'] is True)
    if any(s['judged'] and s['ci95'] and s['ci95'][1] < 0 for s in (first, second)):
        key = 'harm'
    elif not first['sufficient']:
        key = 'incomplete'
    elif not first['passed']:
        key = 'none'
    else:
        key = 'both' if second['passed'] else 'first_only'
    message = TEXT[key]
    if key == 'first_only':
        message += '。第二步未达显著性水平。' if second['judged'] else '。第二步配对不足。'
    return dict(first=first, second=second, reading=key, text=message)


def descriptive(pairs):
    groups = {'all': pairs}
    for kind in ('unused', 'seen'):
        groups[kind] = [p for p in pairs if plan.POINTS[p.cell]['kind'] == kind]
    for cell in plan.DRIVE_ORDER:
        groups[cell] = [p for p in pairs if p.cell == cell]
    return {name: dict(pairs=len(rows), **{
        key: base.metric(rows, key, test=key == 'successes' and name not in ('unused', 'all'))
        for key in ('successes', 'seconds', 'tokens', 'tokens_upper')}) for name, rows in groups.items()}


def sensitivity(scored):
    result = {}
    for name, fill_b in [('worst_for_inflight', 0), ('best_for_inflight', 1)]:
        groups = []
        for g in scored:
            if g['sensitivity_eligible']:
                fill = fill_b if g['mode'] == plan.FINISH else 1 - fill_b
                g = dict(g, exclusions=[], successes=g['successes'] + fill * g['unknown'])
            groups.append(g)
        result[name] = step(paired(groups), RULE['first'])
    return result
