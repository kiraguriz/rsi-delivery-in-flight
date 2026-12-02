"""Figure: (a) how many attempts held the note under each way of coordinating, and how they came by it;
(b) what became of the peers that were still working when the note was ready.

Reads committed files only. Panel (a) counts started attempts in the locked public records: an attempt that held the
note got it while working if it was running when the note was ready, and started with it otherwise. Panel (b) takes
the first round's four cells from EXPLORE_PEERS.txt and the single-task cell from its ANALYSIS.json.
Standard library only; writes fig_note_reach.svg beside this file. check_palette.py checks the fill colors.

    python3 fig_note_reach.py
"""
import ast
import json
import re
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
FIRST, SECOND = ROOT / 'rsi_bline_v2_result_v1_20261121', ROOT / 'rsi_cline_eig_result_v1_20261124'
PEERS_TEXT = ROOT / 'rsi_cline_design_v1_20261123' / 'EXPLORE_PEERS.txt'

SURFACE, INK, INK2, GRID = '#fcfcfb', '#0b0b0b', '#52514e', '#d9d8d2'
NEUTRAL, NEUTRAL_EDGE, BLUE, ORANGE, MAGENTA, DARK = '#e4e3dd', '#8f8e87', '#2a78d6', '#eb6834', '#a8408a', '#3d3c3a'

KINDS = [('round', 'wave-synchronous'), ('new_only', 'new only'), ('on_finish', 'in flight'),
         ('sequential', 'sequential')]
PARTS = dict(rd='round', nw='new_only', of='on_finish', sq='sequential')
# label, folder of the public record, cell, {kind: mode in that record}
ROWS = [('scheduler × low', FIRST, 'b2-low-sched', None),
        ('largest-eigenval × medium', FIRST, 'b2-medium-eig', None),
        ('sparql-university × high', FIRST, 'b2-high-sparql', None),
        ('tune-mjcf × medium', FIRST, 'b2-medium-mjcf', None),
        ('largest-eigenval × low, stop tool', SECOND, 'c1-low-eig', dict(new_only='new_only', on_finish='on_finish')),
        ('largest-eigenval × low, no stop tool', SECOND, 'c1-low-eig',
         dict(new_only='new_only_free', on_finish='on_finish_free'))]
ENDINGS = [('submitted', 'submitted', NEUTRAL, NEUTRAL_EDGE), ('gave_up', 'gave up', MAGENTA, None),
           ('limit', 'ran to the time limit', DARK, None), ('other', 'not recorded', SURFACE, NEUTRAL_EDGE)]


def reach():
    """{(row label, kind): (started with the note, got it while working, started)}"""
    out = {}
    for label, folder, cell, modes in ROWS:
        counts = Counter()
        for r in json.loads((folder / cell / 'PUBLIC_REVIEW.json').read_text())['rows']:
            if r['kind'] != 'attempt' or not r['started']:
                continue
            mode = r['mode'] if modes else PARTS[r['part']]
            counts[mode, 'started'] += 1
            if r['note_delivered']:
                counts[mode, 'working' if r['running_at_note_ready'] else 'start'] += 1
        for kind, _ in KINDS:
            mode = modes.get(kind) if modes else kind
            if mode and counts[mode, 'started']:
                out[label, kind] = (counts[mode, 'start'], counts[mode, 'working'], counts[mode, 'started'])
    return out


def peers():
    """{(row label, kind): (endings, right, peers)} for new only and in flight."""
    names = dict(done='submitted', stopped='gave_up', safety_ceiling='limit')
    first = {}
    for line in PEERS_TEXT.read_text().splitlines():
        if line.startswith('---'):
            break
        m = re.match(r'(\S+)\s+(new_only|on_finish)\s+(\d+)\s+(\d+)/(\d+)\s+\d+\s+(\{.*\})$', line)
        if m:
            endings = Counter()
            for status, n in ast.literal_eval(m[6]).items():
                endings[names.get(status, 'other')] += n
            assert sum(endings.values()) == int(m[3]) == int(m[5])
            first[m[1], m[2]] = (endings, int(m[4]), int(m[3]))
    second = json.loads((SECOND / 'ANALYSIS.json').read_text())['peers']
    out = {}
    for label, _, cell, modes in ROWS:
        for kind in ('new_only', 'on_finish'):
            if modes:
                p = second[modes[kind]]
                out[label, kind] = (Counter(p['endings']), p['correct'], p['peers'])
            else:
                out[label, kind] = first[cell, kind]
    return out


W, X0, RIGHT = 860, 268, 832
COLUMN, COLUMN_GAP, BAR = 126, 20, 10
PER_PEER = 14.5


def text(x, y, s, size=10.5, fill=INK, anchor='start', weight='normal', halo=False):
    back = f' stroke="{SURFACE}" stroke-width="4" paint-order="stroke"' if halo else ''
    return (f'<text x="{x:.1f}" y="{y:.1f}" font-size="{size}" fill="{fill}" text-anchor="{anchor}" '
            f'font-weight="{weight}"{back}>{s}</text>')


def rect(x, y, w, fill, edge=None, h=BAR):
    stroke = f' stroke="{edge}" stroke-width="1"' if edge else ''
    return f'<rect x="{x:.1f}" y="{y:.1f}" width="{w:.1f}" height="{h}" rx="2.5" fill="{fill}"{stroke}/>'


def legend(y, entries, x=X0):
    out = []
    for fill, edge, label in entries:
        out.append(rect(x, y - 9, 16, fill, edge))
        out.append(text(x + 21, y, label, 9.5, INK2))
        x += 21 + 4.9 * len(label) + 18
    return out


def line(x, y0, y1, color=GRID):
    return f'<line x1="{x:.1f}" y1="{y0:.1f}" x2="{x:.1f}" y2="{y1:.1f}" stroke="{color}" stroke-width="1"/>'


def panel_a(y, held):
    parts = [text(10, y, '(a) Attempts that held the note, of those started', 11, INK, 'start', 'bold')]
    parts += legend(y + 19, [(BLUE, None, 'started with the note'), (ORANGE, None, 'got the note while working'),
                             (NEUTRAL, NEUTRAL_EDGE, 'never held it')])
    y += 44
    lefts = [X0 + i * (COLUMN + COLUMN_GAP) for i in range(len(KINDS))]
    for left, (_, name) in zip(lefts, KINDS):
        parts.append(text(left, y, name, 10, INK2, 'start', 'bold'))
    top = y + 8
    bottom = top + 22 * len(ROWS)
    for left, (kind, _) in zip(lefts, KINDS):
        last = max(i for i, (label, *_) in enumerate(ROWS) if (label, kind) in held)
        parts.append(line(left + COLUMN / 2, top, top + 22 * (last + 1)))
        for share, label in ((0, '0'), (.5, '50'), (1, '100%')):
            anchor = 'start' if share == 0 else 'end' if share == 1 else 'middle'
            parts.append(text(left + share * COLUMN, bottom + 12, label, 9, INK2, anchor))
    for i, (label, *_) in enumerate(ROWS):
        mid = top + 22 * i + 11
        parts.append(text(10, mid + 3.5, label))
        for left, (kind, _) in zip(lefts, KINDS):
            if (label, kind) not in held:
                parts.append(text(left + COLUMN / 2, mid + 3.5, 'not run', 9, NEUTRAL_EDGE, 'middle'))
                continue
            start, working, started = held[label, kind]
            parts.append(rect(left, mid - BAR / 2, COLUMN, NEUTRAL, NEUTRAL_EDGE))
            x = left
            for n, fill in ((start, BLUE), (working, ORANGE)):
                if n:
                    w = n / started * COLUMN
                    parts.append(rect(x, mid - BAR / 2, w - (1 if x + w < left + COLUMN - .5 else 0), fill))
                    x += w + 1                                      # a gap of surface between neighbouring fills
    return parts, bottom + 12


def panel_b(y, fate):
    parts = [text(10, y, '(b) Peers still working when the note was ready, by how they ended', 11, INK, 'start',
                  'bold')]
    parts += legend(y + 19, [(fill, edge, name) for _, name, fill, edge in ENDINGS])
    top = y + 34
    rows, yy = [], top + 4
    for label, *_ in ROWS:
        rows.append((label, yy))
        yy += 2 * 15 + 9
    bottom = yy - 5
    for tick in (0, 10, 20, 30):
        x = X0 + tick * PER_PEER
        parts.append(line(x, top, bottom, INK2 if tick == 0 else GRID))
        parts.append(text(x - 5, bottom + 12, '30 peers', 9, INK2) if tick == 30 else
                     text(x, bottom + 12, str(tick), 9, INK2, 'middle'))
    for label, y0 in rows:
        parts.append(text(10, y0 + 15 + 1, label))
        for j, (kind, name) in enumerate((('new_only', 'new only'), ('on_finish', 'in flight'))):
            endings, right, n = fate[label, kind]
            mid = y0 + 15 * j + 7.5
            parts.append(text(X0 - 8, mid + 3.3, name, 9.5, INK2, 'end'))
            x = X0 + 1
            for key, _, fill, edge in ENDINGS:
                if endings[key]:
                    w = endings[key] * PER_PEER
                    parts.append(rect(x, mid - BAR / 2, w - 2, fill, edge))
                    x += w
            parts.append(text(x + 5, mid + 3.3, f'{right} of {n} right', 9.5, INK2, halo=True))
    return parts, bottom + 12


def svg():
    a, y = panel_a(20, reach())
    b, y = panel_b(y + 34, peers())
    height = y + 14
    head = (f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{height:.0f}" viewBox="0 0 {W} {height:.0f}" '
            f'font-family="Helvetica, Arial, sans-serif">\n<rect width="100%" height="100%" fill="{SURFACE}"/>\n')
    return head + '\n'.join(a + b) + '\n</svg>\n'


if __name__ == '__main__':
    held, fate = reach(), peers()
    for label, *_ in ROWS:
        print(f'{label:38}', '  '.join(f'{kind} {s}+{w}/{n}' for kind, _ in KINDS if (label, kind) in held
                                       for s, w, n in [held[label, kind]]))
    for (label, kind), (endings, right, n) in fate.items():
        print(f'{label:38} {kind:10} {right}/{n} right  {dict(endings)}')
    out = HERE / 'fig_note_reach.svg'
    out.write_text(svg())
    print('wrote', out.name)
