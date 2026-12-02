"""Figure: peers running when the note was ready, send half against hold half (Rounds 4 and 5).

Reads the two committed analysis files and nothing else; every effect and interval is stored there (first grade,
95% intervals from resampling groups within each point). No score file is read.
Standard library only; writes fig_peers.svg beside this file.

    python3 fig_peers.py
"""
import json
import math
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
R5 = json.loads((ROOT / 'rsi_fline_result_v1_20261128' / 'ANALYSIS.json').read_text())['first_grade']
R4 = json.loads((ROOT / 'rsi_eline_result_v1_20261127' / 'ANALYSIS.json').read_text())['first_grade']

SURFACE, INK, INK2, GRID = '#fcfcfb', '#0b0b0b', '#52514e', '#d9d8d2'


def pick(entry):
    return dict(effect=entry['effect'], ci95=entry['ci95'])


def rows():
    r5c, r5t = R5['correctness']['main'], R5['time']
    r4c, r4t = R4['first'], R4['second']
    out = [('Round 5, no stop tool', None, False),
           ('both points', dict(right=pick(r5c), time=pick(r5t)), True)]
    for cell, label in (('f1-low-eig', 'largest-eigenval × low'), ('f1-low-sched', 'scheduler × low')):
        out.append((label, dict(right=pick(r5c['per_cell'][cell]), time=pick(r5t['per_cell'][cell])), False))
    out += [('Round 4, stop tool', None, False),
            ('three points', dict(right=pick(r4c), time=pick(r4t)), True)]
    for cell, label in (('e1-low-sched', 'scheduler × low'), ('e1-low-eig', 'largest-eigenval × low'),
                        ('e1-low-chess', 'chess-best-move × low')):
        out.append((label, dict(right=pick(r4c['per_cell'][cell]), time=pick(r4t['per_cell'][cell])), False))
    return out


W, X0, PANEL, GAP = 860, 268, 250, 46
PANELS = [dict(key='right', left=X0, title='Share right, send − hold', log=False, lo=-.1, hi=.85,
               ticks=[0, .2, .4, .6, .8], zero=0, hint=('end', 'send more often right →')),
          dict(key='time', left=X0 + PANEL + GAP, title='Time from note to end, send ÷ hold', log=True, lo=.15,
               hi=3.5, ticks=[.2, .5, 1, 2, 3], zero=1, hint=('start', '← send ends sooner'))]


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
    return f'{value:g}'.replace('-', '−')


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
    parts.append(text(27, legend + 16, 'single point, description only', 9.5, INK2))
    height = legend + 28
    head = (f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{height:.0f}" viewBox="0 0 {W} {height:.0f}" '
            f'font-family="Helvetica, Arial, sans-serif">\n<rect width="100%" height="100%" fill="{SURFACE}"/>\n')
    return head + '\n'.join(parts) + '\n</svg>\n'


if __name__ == '__main__':
    for label, values, _ in rows():
        if values:
            print(f'{label:26}', '  '.join(f"{k} {v['effect']:.2f} ({v['ci95'][0]:.2f} to {v['ci95'][1]:.2f})"
                                           for k, v in values.items()))
    out = HERE / 'fig_peers.svg'
    out.write_text(svg())
    print('wrote', out.name)
