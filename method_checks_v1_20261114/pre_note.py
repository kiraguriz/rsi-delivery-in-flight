"""Were an on_finish group and a round group in the same position before either had a note?

In rsi_ours_v1 the sharing modes differ only in when a slot is refilled, when the note is written and (live) the early
items. Until a group has a note, an on_finish group and a round group run the same four attempts, started at 0, 40,
80 and 120 s. So whether that first wave soon produces a source must not depend on the mode. If it does, the
ablation's gap holds something other than timing: what ran just before the group, the hour, the machine.

Per group, from the public record only (starts, ends, how the Actor ended, when a note was first visible; no score):
  yes   a first-wave attempt ended 'done', not having seen a note, within HORIZON seconds of the group's start
  no    none did
  cut   a note reached the first wave before HORIZON and before any of its attempts was done: not known

Per cell: on_finish against round over the blocks where both are known, exact McNemar, one-sided for 'on_finish more
often yes' (the direction the v2 low cell showed) and two-sided. live is listed, not tested: before there is a note
its attempts are also told their peers' early items. With the blocks' part orders (a cell's LOCK.json), each group is
listed with the part that ran just before it.

HORIZON is the 400 s of the mechanism model's README (11/13), fixed here before the v3 low cell's record was locked.

    python -m method_checks_v1_20261114.pre_note --attempts <ATTEMPTS.json> --out <PRE_NOTE.json>
    python -m method_checks_v1_20261114.pre_note --analysis <ANALYSIS.json> --lock <LOCK.json> --out <PRE_NOTE.json>
"""
import argparse
import json
import math
import os
import statistics
from pathlib import Path

HORIZON = 400.
WAVE = 4                                        # rsi_ours_v1.protocol.ROUND: the attempts every mode starts at once
TESTED = ('on_finish', 'round')
SHORT = dict(on_finish='of', live='lv', round='rd')


def first_wave(group, horizon=HORIZON, wave=WAVE):
    """One group (a row of mechanism_model_v1's ATTEMPTS.json) -> dict(early='yes'|'no'|'cut', seconds)."""
    first = [a for a in group['attempts'] if a['k'] <= wave]
    done = min((a['end'] for a in first
                if a['status'] == 'done' and (a['note_seen'] is None or a['note_seen'] >= a['end'])), default=None)
    if done is not None and done <= horizon:
        return dict(early='yes', seconds=done)
    noted = min((a['note_seen'] for a in first if a['note_seen'] is not None and a['note_seen'] < a['end']),
                default=None)
    if noted is not None and noted < horizon:
        return dict(early='cut', seconds=noted)
    return dict(early='no', seconds=None)


def mcnemar(first_only, second_only):
    """Exact: of the blocks where the two groups differ, how many have the first one 'yes'."""
    n = first_only + second_only
    tail = lambda k: sum(math.comb(n, i) for i in range(k, n + 1)) / 2 ** n
    return dict(one_sided=tail(first_only), two_sided=min(1., 2 * min(tail(first_only), tail(second_only))))


def before(order, arm):
    """The part that ran just before this one in its block, or None."""
    if not order or arm not in order:
        return None
    i = order.index(arm)
    return order[i - 1] if i else None


def check(groups, orders=None, horizon=HORIZON):
    """groups: ATTEMPTS.json rows. orders: {cell: {block: [parts in the order they ran]}} or None."""
    rows, cells = [], {}
    for g in groups:
        order = ((orders or {}).get(g['effort']) or {}).get(g['block'])
        rows.append(dict(cell=g['effort'], block=g['block'], arm=g['arm'], before=before(order, g['arm']),
                         **first_wave(g, horizon)))
    for cell in sorted({r['cell'] for r in rows}):
        mine = [r for r in rows if r['cell'] == cell]
        arms = {}
        for arm in sorted({r['arm'] for r in mine}):
            of_arm = [r for r in mine if r['arm'] == arm]
            times = [r['seconds'] for r in of_arm if r['early'] == 'yes']
            arms[arm] = dict(groups=len(of_arm), **{k: sum(r['early'] == k for r in of_arm) for k in ('yes', 'no', 'cut')},
                             median_seconds_when_yes=round(statistics.median(times), 1) if times else None)
        a, b = ({r['block']: r['early'] for r in mine if r['arm'] == arm} for arm in TESTED)
        known = sorted(k for k in set(a) & set(b) if 'cut' not in (a[k], b[k]))
        first_only = [k for k in known if (a[k], b[k]) == ('yes', 'no')]
        second_only = [k for k in known if (a[k], b[k]) == ('no', 'yes')]
        by_before = {}
        for r in mine:
            if r['arm'] in TESTED and r['early'] != 'cut':
                slot = by_before.setdefault(f"{r['arm']} after {r['before'] or 'unknown'}", dict(groups=0, yes=0))
                slot['groups'] += 1
                slot['yes'] += r['early'] == 'yes'
        cells[cell] = dict(arms=arms, pairs=len(known), cut_pairs=len(set(a) & set(b)) - len(known),
                           both_yes=sum((a[k], b[k]) == ('yes', 'yes') for k in known),
                           neither=sum((a[k], b[k]) == ('no', 'no') for k in known),
                           on_finish_only=first_only, round_only=second_only,
                           p=mcnemar(len(first_only), len(second_only)), by_what_ran_before=by_before)
    return dict(horizon_seconds=horizon, wave=WAVE, cells=cells, groups=rows)


def groups_of(analysis):
    """The groups of a ladder cell that count, as ATTEMPTS.json rows, from the cell's ANALYSIS.json and its runs."""
    from mechanism_model_v1_20261113 import data
    rows = [r for r in analysis['rows'] if r['kind'] == 'attempt']
    rewards = {r['id']: r['reward'] for r in rows}
    runs = {r['id'].rsplit('-', 1)[0]: r['process'] for r in rows}
    out = []
    for b in analysis['blocks']:
        for mode, short in SHORT.items():
            if mode in b.get('left_out', {}) or 'seconds' not in b.get(mode, {}):
                continue
            name = f"b{b['block']:02d}-{short}"
            out.append(data.group_table(data.LADDER / runs[name], name, analysis['cell_id'], rewards))
    return out


def orders_of(lock, cell):
    return {cell: {i: order for i, order in enumerate(lock['block']['order'], 1)}}


def main(args):
    if args.attempts:
        groups, orders = json.loads(args.attempts.read_text())['groups'], {}
        for item in args.lock or []:                                # CELL=LOCK.json
            cell, path = item.split('=', 1)
            orders.update(orders_of(json.loads(Path(path).read_text()), cell))
    else:
        analysis = json.loads(args.analysis.read_text())
        groups = groups_of(analysis)
        orders = orders_of(json.loads(Path(args.lock[0]).read_text()), analysis['cell_id']) if args.lock else {}
    value = dict(check(groups, orders), source=str(args.attempts or args.analysis))
    fd = os.open(args.out, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o644)                  # written once
    with os.fdopen(fd, 'w') as f:
        json.dump(value, f, ensure_ascii=False, indent=1)
    return value


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument('--attempts', type=Path)
    source.add_argument('--analysis', type=Path)
    parser.add_argument('--lock', action='append')
    parser.add_argument('--out', type=Path, required=True)
    out = main(parser.parse_args())
    print(json.dumps(out['cells'], ensure_ascii=False, indent=1))
