"""Figure: delivery in flight against new only, task by task (practice time and attempts right, 95% intervals).

Reads two committed analysis files and nothing else. The pooled row, the development task and the two rows of the
single-task cell are stored effects and intervals. The three per-task rows of the first round repeat the stored
interval method (resample paired blocks, 10,000 draws, same seed) on the stored per-group numbers; the row for
largest-eigenval is checked against the stored one-task analysis.
Standard library only; writes fig_delivery_effects.svg beside this file.

    python3 fig_delivery_effects.py
"""
import json
import math
import random
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
FIRST = json.loads((ROOT / 'rsi_bline_v2_result_v1_20261121' / 'ANALYSIS.json').read_text())
SECOND = json.loads((ROOT / 'rsi_cline_eig_result_v1_20261124' / 'ANALYSIS.json').read_text())
DRAWS, SEED = FIRST['rule']['interval']['draws'], FIRST['rule']['interval']['seed']

SURFACE, INK, INK2, GRID = '#fcfcfb', '#0b0b0b', '#52514e', '#d9d8d2'


def percentile(values, q):
    position = (len(values) - 1) * q
    i = int(position)
    return values[i] + (position - i) * (values[math.ceil(position)] - values[i])


def one_task(task):
    """In flight against new only on one task of the first round, by the stored method."""
    entry = FIRST['formal']['primary']['denominator']['tasks'][task]
    groups = {(g['block'], g['mode']): g for g in FIRST['scored_groups'] if g['cell'] == entry['cell']}
    out = {}
    for key in ('seconds', 'successes'):
        ratio = key == 'seconds'
        diffs = []
        for block in entry['blocks']:
            a, b = groups[block, 'on_finish'][key], groups[block, 'new_only'][key]
            diffs.append(math.log(b / a) if ratio else a - b)
        back = (lambda d: math.exp(-d)) if ratio else (lambda d: d)
        rng = random.Random(SEED)
        draws = sorted(math.fsum(rng.choices(diffs, k=len(diffs))) / len(diffs) for _ in range(DRAWS))
        out[key] = dict(effect=back(math.fsum(diffs) / len(diffs)),
                        ci95=sorted(back(percentile(draws, q)) for q in (.025, .975)))
    return out


def stored(metrics):
    return {key: dict(effect=metrics[key]['effect'], ci95=metrics[key]['ci95']) for key in ('seconds', 'successes')}


def rows():
    eig = one_task('largest-eigenval')
    check = stored(FIRST['formal']['excluding_previously_used']['metrics'])
    for key in eig:
        for mine, theirs in zip([eig[key]['effect'], *eig[key]['ci95']], [check[key]['effect'], *check[key]['ci95']]):
            assert abs(mine - theirs) < 1e-9, (key, mine, theirs)
    return [('Three screened tasks, first round', None, False),
            ('all three together', stored(FIRST['formal']['primary']['metrics']), True),
            ('largest-eigenval × medium', eig, False),
            ('sparql-university × high', one_task('sparql-university'), False),
            ('tune-mjcf × medium', one_task('tune-mjcf'), False),
            ('Development task', None, False),
            ('scheduler × low', stored(FIRST['development']['primary']['metrics']), False),
            ('One task, second round', None, False),
            ('largest-eigenval × low, stop tool', stored(SECOND['formal']['stop']['metrics']), False),
            ('largest-eigenval × low, no stop tool', stored(SECOND['formal']['primary']['metrics']), False)]


W, X0, PANEL, GAP = 860, 268, 250, 46
PANELS = [dict(key='seconds', left=X0, title='Practice time, in flight ÷ new only', log=True, lo=.4, hi=1.7,
               ticks=[.5, .75, 1, 1.5], zero=1, hint=('start', '← in flight faster')),
          dict(key='successes', left=X0 + PANEL + GAP, title='Attempts right of 8, in flight − new only',
               log=False, lo=-1.5, hi=4.5, ticks=[-1, 0, 1, 2, 3, 4], zero=0, hint=('end', 'in flight more right →'))]


def place(panel, value):
    if panel['log']:
        share = (math.log(value) - math.log(panel['lo'])) / (math.log(panel['hi']) - math.log(panel['lo']))
    else:
        share = (value - panel['lo']) / (panel['hi'] - panel['lo'])
    return panel['left'] + share * PANEL


def text(x, y, s, size=11, fill=INK, anchor='start', weight='normal'):
    return (f'<text x="{x:.1f}" y="{y:.1f}" font-size="{size}" fill="{fill}" text-anchor="{anchor}" '
            f'font-weight="{weight}">{s}</text>')


def marker(x, y, judged):
    fill, edge = (INK, INK) if judged else (SURFACE, INK)
    return f'<circle cx="{x:.1f}" cy="{y:.1f}" r="4.6" fill="{fill}" stroke="{edge}" stroke-width="1.8"/>'


def tick_label(value):
    return str(value).replace('-', '−')


def svg():
    data, parts, y = rows(), [], 20
    for panel in PANELS:
        parts.append(text(panel['left'], y, panel['title'], 11, INK, 'start', 'bold'))
    top = y + 12
    places, y = [], top
    for label, values, judged in data:
        if values is None:
            y += 10 if places else 2
            places.append((y + 15, label, None, False))
            y += 22
        else:
            places.append((y + 12, label, values, judged))
            y += 24
    bottom = y + 2
    for panel in PANELS:
        for tick in panel['ticks']:
            x = place(panel, tick)
            color = INK2 if tick == panel['zero'] else GRID
            parts.append(f'<line x1="{x:.1f}" y1="{top}" x2="{x:.1f}" y2="{bottom}" stroke="{color}" stroke-width="1"/>')
            parts.append(text(x, bottom + 14, tick_label(tick), 9.5, INK2, 'middle'))
        anchor, hint = panel['hint']
        parts.append(text(panel['left'] if anchor == 'start' else panel['left'] + PANEL, bottom + 30, hint, 9.5, INK2,
                          anchor))
    for mid, label, values, judged in places:
        if values is None:
            parts.append(text(10, mid, label, 10.5, INK2, 'start', 'bold'))
            continue
        parts.append(text(22, mid + 3.5, label, 10.5, INK, 'start', 'bold' if judged else 'normal'))
        for panel in PANELS:
            v = values[panel['key']]
            lo, hi = (place(panel, c) for c in v['ci95'])
            parts.append(f'<line x1="{lo:.1f}" y1="{mid}" x2="{hi:.1f}" y2="{mid}" stroke="{INK}" stroke-width="2" '
                         f'stroke-linecap="round"/>')
            parts.append(marker(place(panel, v['effect']), mid, judged))
    legend = bottom + 30
    parts.append(marker(16, legend - 3.5, True))
    parts.append(text(27, legend, 'judged by the rule fixed in advance', 9.5, INK2))
    parts.append(marker(16, legend + 12.5, False))
    parts.append(text(27, legend + 16, 'description only', 9.5, INK2))
    height = legend + 28
    head = (f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{height:.0f}" viewBox="0 0 {W} {height:.0f}" '
            f'font-family="Helvetica, Arial, sans-serif">\n<rect width="100%" height="100%" fill="{SURFACE}"/>\n')
    return head + '\n'.join(parts) + '\n</svg>\n'


if __name__ == '__main__':
    for label, values, _ in rows():
        if values:
            print(f'{label:38}', '  '.join(f"{k} {v['effect']:.2f} ({v['ci95'][0]:.2f} to {v['ci95'][1]:.2f})"
                                           for k, v in values.items()))
    out = HERE / 'fig_delivery_effects.svg'
    out.write_text(svg())
    print('wrote', out.name)
