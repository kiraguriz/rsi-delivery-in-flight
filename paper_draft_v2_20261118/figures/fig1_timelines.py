"""Figure 1: the four ways to coordinate a group of eight attempts, on one made-up set of attempt lengths.

Illustrative only: the lengths below are chosen by hand to show the mechanism, they are not measurements.
Standard library only; writes fig1_timelines.svg beside this file.

    python3 fig1_timelines.py
"""
from pathlib import Path

STAGGER, WRITER, SLOTS = 40 / 60, .5, 4
ALONE = {1: 9., 2: 5., 3: 10., 4: 8., 5: 7.5, 6: 9., 7: 8.5, 8: 9.5}     # minutes without the note; only a2 solves
SOLVES_ALONE = {2}
WITH_NOTE = [2., 2.4, 1.8, 2.2]                                          # minutes when started with the note
AFTER_NOTE = {1: 2., 3: 2.6, 4: 1.6, 5: 2.2, 6: 2., 7: 2.4, 8: 1.8}      # minutes left once the note arrives

SURFACE, INK, INK2, GRID = '#fcfcfb', '#0b0b0b', '#52514e', '#d9d8d2'
NONE_FILL, NONE_EDGE, BLUE, ORANGE = '#e4e3dd', '#8f8e87', '#2a78d6', '#eb6834'


def with_note(k):
    return WITH_NOTE[k % len(WITH_NOTE)]


def wave():
    bars, t0, ready = [], 0., None
    for first in (1, 5):
        ends = []
        for i, k in enumerate(range(first, first + SLOTS)):
            start = t0 + i * STAGGER
            length = ALONE[k] if ready is None else with_note(k)
            bars.append(dict(k=k, lane=i, start=start, end=start + length, note_from=None if ready is None else start,
                             solved=ready is not None or k in SOLVES_ALONE, source=ready is None and k in SOLVES_ALONE))
            ends.append(start + length)
        if ready is None:
            ready = max(ends) + WRITER
            t0 = ready
    return bars, ready


def refill(in_flight):
    bars, running, free, ready, k, last, t = [], [], list(range(SLOTS)), None, 1, -9., 0.
    while k <= 8 or running:
        start_at = max(t, last + STAGGER) if k <= 8 and free else float('inf')
        end_at = min(b['end'] for b in running) if running else float('inf')
        note_at = ready if ready is not None and in_flight and any(b['note_from'] is None for b in running) else float('inf')
        if note_at <= min(start_at, end_at):
            t = note_at
            for b in running:
                if b['note_from'] is None:
                    b.update(note_from=t, end=t + AFTER_NOTE[b['k']], solved=True)
            continue
        if start_at <= end_at:
            t = start_at
            noted = ready is not None and t >= ready
            b = dict(k=k, lane=free.pop(0), start=t, end=t + (with_note(k) if noted else ALONE[k]),
                     note_from=t if noted else None, solved=noted or k in SOLVES_ALONE, source=False)
            running.append(b)
            bars.append(b)
            last, k = t, k + 1
            continue
        t = end_at
        b = min(running, key=lambda b: b['end'])
        running.remove(b)
        free.append(b['lane'])
        free.sort()
        if ready is None and b['solved']:
            b['source'], ready = True, t + WRITER
    return bars, ready


def sequential():
    bars, t, ready = [], 0., None
    for k in range(1, 9):
        length = ALONE[k] if ready is None else with_note(k)
        solved = ready is not None or k in SOLVES_ALONE
        bars.append(dict(k=k, lane=0, start=t, end=t + length, note_from=None if ready is None else t, solved=solved,
                         source=ready is None and solved))
        t += length
        if ready is None and solved:
            ready = t + WRITER
            t = ready
    return bars, ready


PANELS = [('(a) wave-synchronous', 'next four wait for the wave', wave()),
          ('(b) asynchronous, new only', 'note only to later starts', refill(False)),
          ('(c) asynchronous, in flight', 'note also to running peers', refill(True)),
          ('(d) sequential', 'one attempt at a time', sequential())]

W, LEFT, RIGHT, X_MAX = 860, 196, 28, 29.
ROW, BAR, GAP = 20, 14, 30
PX = (W - LEFT - RIGHT) / X_MAX


def x(t):
    return LEFT + t * PX


def text(xx, yy, s, size=11, fill=INK, anchor='start', weight='normal'):
    return (f'<text x="{xx:.1f}" y="{yy:.1f}" font-size="{size}" fill="{fill}" text-anchor="{anchor}" '
            f'font-weight="{weight}">{s}</text>')


def rect(x0, yy, w, fill, edge=None, r=3):
    stroke = f' stroke="{edge}" stroke-width="1"' if edge else ''
    return f'<rect x="{x0:.1f}" y="{yy:.1f}" width="{max(w, 1):.1f}" height="{BAR}" rx="{r}" fill="{fill}"{stroke}/>'


def bar(b, top, ready):
    yy = top + b['lane'] * ROW + (ROW - BAR) / 2
    x0, x1 = x(b['start']) + 1, x(b['end']) - 1                     # a gap of surface between neighbours in a lane
    out = []
    note = b['note_from']
    if note is None:
        out.append(rect(x0, yy, x1 - x0, NONE_FILL, NONE_EDGE))
    elif note == b['start']:
        out.append(rect(x0, yy, x1 - x0, BLUE))
    else:
        xn = x(note)
        out.append(rect(x0, yy, xn - x0 - 1, NONE_FILL, NONE_EDGE))
        out.append(rect(xn + 1, yy, x1 - xn - 1, ORANGE))
    if b['source']:
        out.append(f'<rect x="{x0:.1f}" y="{yy:.1f}" width="{x1 - x0:.1f}" height="{BAR}" rx="3" fill="none" '
                   f'stroke="{INK}" stroke-width="1.6"/>')
    blue = note is not None and note == b['start']
    # The attempt's name sits at the bar's start, or just after the note-ready line when that line crosses it there.
    label_x = x(ready) + 5 if b['start'] < ready < b['start'] + 1.2 else x0 + 4
    out.append(text(label_x, yy + BAR - 3.5, f"a{b['k']}", 9.5, SURFACE if blue else INK))
    if x1 - x0 > 30:
        mark = '&#10003;' if b['solved'] else '&#215;'
        out.append(text(x1 - 4, yy + BAR - 3.5, mark, 10, SURFACE if blue else INK, 'end', 'bold'))
    return out


def svg():
    parts, y = [], 18
    legend = [(NONE_FILL, NONE_EDGE, 'working without the note'), (BLUE, None, 'started with the note'),
              (ORANGE, None, 'got the note while working')]
    lx = LEFT
    for fill, edge, label in legend:
        parts.append(rect(lx, y - 11, 22, fill, edge))
        parts.append(text(lx + 28, y, label, 11, INK2))
        lx += 44 + 6.2 * len(label)
    y += 22
    parts.append(f'<rect x="{LEFT:.1f}" y="{y - 11}" width="22" height="{BAR}" rx="3" fill="none" stroke="{INK}" '
                 f'stroke-width="1.6"/>')
    parts.append(text(LEFT + 28, y, 'the source (first accepted attempt)', 11, INK2))
    parts.append(f'<line x1="{LEFT + 250}" y1="{y - 12}" x2="{LEFT + 250}" y2="{y + 4}" stroke="{INK}" '
                 f'stroke-width="1.4" stroke-dasharray="3 3"/>')
    parts.append(text(LEFT + 258, y, 'note ready', 11, INK2))
    parts.append(text(LEFT + 346, y, '&#10003; solved   &#215; not solved', 11, INK2))
    y += 26
    axis_top = y
    tops = []
    for name, sub, (bars, ready) in PANELS:
        lanes = 1 + max(b['lane'] for b in bars)
        tops.append((y, lanes))
        mid = y + lanes * ROW / 2
        parts.append(text(12, mid - 2, name, 11.5, INK, weight='bold'))
        parts.append(text(12, mid + 13, sub, 10, INK2))
        y += lanes * ROW + GAP
    axis_y = y - GAP + 10
    for t in range(0, int(X_MAX) + 1, 5):
        parts.append(f'<line x1="{x(t):.1f}" y1="{axis_top - 4}" x2="{x(t):.1f}" y2="{axis_y}" stroke="{GRID}" '
                     f'stroke-width="1"/>')
        parts.append(text(x(t), axis_y + 14, str(t), 10.5, INK2, 'middle'))
    parts.append(text(x(X_MAX / 2), axis_y + 30, 'minutes since the group started (made-up lengths)', 11, INK2, 'middle'))
    for (name, sub, (bars, ready)), (top, lanes) in zip(PANELS, tops):
        for b in bars:
            parts += bar(b, top, ready)
        parts.append(f'<line x1="{x(ready):.1f}" y1="{top - 5}" x2="{x(ready):.1f}" y2="{top + lanes * ROW + 5}" '
                     f'stroke="{INK}" stroke-width="1.4" stroke-dasharray="3 3"/>')
        end = max(b['end'] for b in bars)
        parts.append(text(x(end) + 6, top + lanes * ROW / 2 + 4, f'{end:.0f} min', 11, INK, weight='bold'))
    height = axis_y + 42
    head = (f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{height:.0f}" viewBox="0 0 {W} {height:.0f}" '
            f'font-family="Helvetica, Arial, sans-serif">\n<rect width="100%" height="100%" fill="{SURFACE}"/>\n')
    return head + '\n'.join(parts) + '\n</svg>\n'


if __name__ == '__main__':
    out = Path(__file__).with_name('fig1_timelines.svg')
    out.write_text(svg())
    for name, _, (bars, ready) in PANELS:
        print(name, 'note ready', round(ready, 2), 'ends', round(max(b['end'] for b in bars), 2),
              'solved', sum(b['solved'] for b in bars))
