"""Figure: the 2 x 2 of the second round on one made-up set of attempt lengths.

Rows of the design: can an attempt give up (the stop tool) or not; is the note given only to later starts or also to
peers that are working. Illustrative only: the lengths below are chosen by hand to show the mechanism, they are not
measurements. Colors mean the same as in fig_note_reach.svg and in Figure 1 (paper_draft_v2_20261118/figures).
Standard library only; writes fig_stop_timelines.svg beside this file.

    python3 fig_stop_timelines.py
"""
from pathlib import Path

STAGGER, WRITER, SLOTS, LIMIT = 40 / 60, .5, 4, 12.
SOLVES_ALONE = {2: 5.}                                                   # minutes; only a2 solves without the note
GIVES_UP = {1: 4., 3: 4.5, 4: 3.2, 5: 4., 6: 4.5, 7: 3.5, 8: 4.}         # minutes until a stuck attempt gives up
WITH_NOTE = [2., 2.4, 1.8, 2.2]                                          # minutes when started with the note
AFTER_NOTE = {1: 2., 3: 2.6, 4: 1.6, 5: 2.2, 6: 2., 7: 2.4, 8: 1.8}      # minutes left once the note arrives

SURFACE, INK, INK2, GRID = '#fcfcfb', '#0b0b0b', '#52514e', '#d9d8d2'
NONE_FILL, NONE_EDGE, BLUE, ORANGE, MAGENTA, DARK = '#e4e3dd', '#8f8e87', '#2a78d6', '#eb6834', '#a8408a', '#3d3c3a'


def group(can_stop, in_flight):
    """Eight attempts, at most four at once, a free slot refilled at once, starts at least STAGGER apart."""
    bars, running, free, ready, k, last, t, noted_starts = [], [], list(range(SLOTS)), None, 1, -9., 0., 0
    while k <= 8 or running:
        start_at = max(t, last + STAGGER) if k <= 8 and free else float('inf')
        end_at = min(b['end'] for b in running) if running else float('inf')
        waiting = ready is not None and in_flight and any(b['note_from'] is None for b in running)
        note_at = max(t, ready) if waiting else float('inf')
        if note_at <= min(start_at, end_at):
            t = note_at
            for b in running:
                if b['note_from'] is None:
                    b.update(note_from=t, end=t + AFTER_NOTE[b['k']], ending='solved')
            continue
        if start_at <= end_at:
            t = start_at
            if ready is not None and t >= ready:
                b = dict(end=t + WITH_NOTE[noted_starts % len(WITH_NOTE)], note_from=t, ending='solved')
                noted_starts += 1
            elif k in SOLVES_ALONE:
                b = dict(end=t + SOLVES_ALONE[k], note_from=None, ending='solved')
            else:
                b = dict(end=t + (GIVES_UP[k] if can_stop else LIMIT), note_from=None,
                         ending='gave_up' if can_stop else 'limit')
            b.update(k=k, lane=free.pop(0), start=t, source=False)
            running.append(b)
            bars.append(b)
            last, k = t, k + 1
            continue
        t = end_at
        b = min(running, key=lambda b: b['end'])
        running.remove(b)
        free.append(b['lane'])
        free.sort()
        if ready is None and b['ending'] == 'solved':
            b['source'], ready = True, t + WRITER
    return bars, ready


PANELS = [('(A) can stop, new only', 'note only to later starts', group(True, False)),
          ('(B) can stop, in flight', 'note also to working peers', group(True, True)),
          ('(C) cannot stop, new only', 'note only to later starts', group(False, False)),
          ('(D) cannot stop, in flight', 'note also to working peers', group(False, True))]

W, LEFT, RIGHT, X_MAX = 860, 196, 28, 22.
ROW, BAR, GAP, CAP = 20, 14, 30, 5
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
    cap = {'gave_up': MAGENTA, 'limit': DARK}.get(b['ending'])
    body_end = x1 - CAP - 2 if cap else x1
    out, note = [], b['note_from']
    if note is None:
        out.append(rect(x0, yy, body_end - x0, NONE_FILL, NONE_EDGE))
    elif note == b['start']:
        out.append(rect(x0, yy, body_end - x0, BLUE))
    else:
        xn = x(note)
        out.append(rect(x0, yy, xn - x0 - 1, NONE_FILL, NONE_EDGE))
        out.append(rect(xn + 1, yy, body_end - xn - 1, ORANGE))
    if cap:
        out.append(rect(x1 - CAP, yy, CAP, cap, r=1.5))
    if b['source']:
        out.append(f'<rect x="{x0:.1f}" y="{yy:.1f}" width="{x1 - x0:.1f}" height="{BAR}" rx="3" fill="none" '
                   f'stroke="{INK}" stroke-width="1.6"/>')
    blue = note is not None and note == b['start']
    # The attempt's name sits at the bar's start, or just after the note-ready line when that line crosses it there.
    crossed = ready is not None and b['start'] < ready < b['start'] + 1.2
    out.append(text(x(ready) + 5 if crossed else x0 + 4, yy + BAR - 3.5, f"a{b['k']}", 9.5, SURFACE if blue else INK))
    if b['ending'] == 'solved' and body_end - x0 > 30:
        out.append(text(x1 - 4, yy + BAR - 3.5, '&#10003;', 10, SURFACE if blue else INK, 'end', 'bold'))
    return out


def svg():
    parts, y = [], 18
    lx = LEFT
    for fill, edge, label in [(NONE_FILL, NONE_EDGE, 'working without the note'), (BLUE, None, 'started with the note'),
                              (ORANGE, None, 'got the note while working')]:
        parts.append(rect(lx, y - 11, 22, fill, edge))
        parts.append(text(lx + 28, y, label, 11, INK2))
        lx += 44 + 6.2 * len(label)
    y += 22
    parts.append(f'<rect x="{LEFT:.1f}" y="{y - 11}" width="22" height="{BAR}" rx="3" fill="none" stroke="{INK}" '
                 f'stroke-width="1.6"/>')
    parts.append(text(LEFT + 28, y, 'the source', 11, INK2))
    parts.append(f'<line x1="{LEFT + 104}" y1="{y - 12}" x2="{LEFT + 104}" y2="{y + 4}" stroke="{INK}" '
                 f'stroke-width="1.4" stroke-dasharray="3 3"/>')
    parts.append(text(LEFT + 112, y, 'note ready', 11, INK2))
    parts.append(text(LEFT + 190, y, '&#10003; solved', 11, INK2))
    parts.append(rect(LEFT + 258, y - 11, CAP, MAGENTA, r=1.5))
    parts.append(text(LEFT + 258 + CAP + 6, y, 'gave up', 11, INK2))
    parts.append(rect(LEFT + 332, y - 11, CAP, DARK, r=1.5))
    parts.append(text(LEFT + 332 + CAP + 6, y, 'ran to the time limit', 11, INK2))
    y += 26
    axis_top, tops = y, []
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
        solved = sum(b['ending'] == 'solved' for b in bars)
        parts.append(text(x(end) + 6, top + lanes * ROW / 2 + 4, f'{end:.0f} min, {solved} solved', 11, INK,
                          weight='bold'))
    height = axis_y + 42
    head = (f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{height:.0f}" viewBox="0 0 {W} {height:.0f}" '
            f'font-family="Helvetica, Arial, sans-serif">\n<rect width="100%" height="100%" fill="{SURFACE}"/>\n')
    return head + '\n'.join(parts) + '\n</svg>\n'


if __name__ == '__main__':
    out = Path(__file__).with_name('fig_stop_timelines.svg')
    out.write_text(svg())
    for name, _, (bars, ready) in PANELS:
        held = sum(b['note_from'] is not None for b in bars)
        print(f"{name:28} note ready {ready:5.2f}  ends {max(b['end'] for b in bars):5.2f}  "
              f"solved {sum(b['ending'] == 'solved' for b in bars)}/8  held the note {held}/8")
    print('wrote', out.name)
