"""One table of practice groups from runs whose public record was locked and whose scores were read before 11/13.

Sources (all scheduler, 8 attempts per group, at most 4 at once, 40 s between two starts, attempt limit 1,800 s):
  medium  opus-live-round1 (11/09): 20 blocks x arms L (= on_finish) and R (= round)
  low     the v2 low cell (11/10-11/12), blocks whose groups ran whole (rsi_ladder_low_sched_first9_20261111)
  xhigh   the xhigh trial (11/12-11/13), blocks whose groups ran whole (rsi_ladder_xhigh_trial_result_v2_20261113)

Nothing from the running v3 cell is read: its record is not locked.

Per attempt: start and end (seconds from the group's first start), how the Actor ended, the native score, and when
the note first became visible to it (None if never). Per group: when the note was ready, which attempt was its source.

    python -m mechanism_model_v1_20261113.data      # writes ATTEMPTS.json next to this file
"""
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
RESEARCH = HERE.parent
RUNTIME = Path('/Volumes/Apple/ResearchRuntime')
MEDIUM = RUNTIME / 'live-round-v1' / 'opus-live-round1'
LADDER = RUNTIME / 'effort-ladder-v1'
LADDER_CELLS = dict(low=RESEARCH / 'rsi_ladder_low_sched_first9_20261111' / 'ANALYSIS.json',
                    xhigh=RESEARCH / 'rsi_ladder_xhigh_trial_result_v2_20261113' / 'ANALYSIS.json')
ARMS = dict(L='on_finish', R='round', of='on_finish', lv='live', rd='round')
LIMIT_SECONDS = 1800


def first_note_seen(position_dir):
    """Epoch of the first request in which the attempt could see a note, or None."""
    path = position_dir / 'DELIVERY.jsonl'
    if not path.exists():
        return None
    for line in path.read_text().splitlines():
        row = json.loads(line)
        if row.get('kind') == 'request_input' and row.get('visible_note_hashes'):
            return row['epoch']
    return None


def group_table(run_dir, name, effort, rewards, extra=None):
    g = json.loads((run_dir / 'groups' / name / 'GROUP.json').read_text())
    t0 = g['first_start_epoch']
    note = g.get('note')
    source = g.get('source')
    attempts = []
    for k, pid in enumerate(g['positions'], 1):
        end = g['actor_ends'][pid]
        seen = first_note_seen(run_dir / 'positions' / pid)
        attempts.append(dict(id=pid, k=k, start=g['starts'][pid] - t0, end=end['epoch'] - t0, status=end['status'],
                             success=rewards.get(pid), note_seen=None if seen is None else seen - t0))
    arm = ARMS[name.rsplit('-', 1)[-1]]
    return dict(effort=effort, run=run_dir.name, group=name, block=g['block'], arm=arm, seconds=g['seconds'],
                note_ready=None if not note else note['ready_epoch'] - t0,
                source=None if not source else source['position'],
                source_end=None if not source else source['epoch'] - t0,
                writer_seconds=(g.get('writer') or {}).get('seconds'),
                attempts=attempts, **(extra or {}))


def medium():
    out = []
    for block in range(1, 21):
        for arm in 'LR':
            name = f'lr-b{block}-{arm}'
            ids = json.loads((MEDIUM / 'groups' / name / 'GROUP.json').read_text())['positions']
            rewards = {}
            for pid in ids:
                result = MEDIUM / 'positions' / pid / 'RESULT.json'
                rewards[pid] = json.loads(result.read_text())['reward'] if result.exists() else None
            out.append(group_table(MEDIUM, name, 'medium', rewards))
    return out


def ladder(effort):
    analysis = json.loads(LADDER_CELLS[effort].read_text())
    rows = [r for r in analysis['rows'] if r['kind'] == 'attempt']
    rewards = {r['id']: r['reward'] for r in rows}
    runs = {r['id'].rsplit('-', 1)[0]: r['process'] for r in rows}
    out = []
    for b in analysis['blocks']:
        for mode, short in (('on_finish', 'of'), ('live', 'lv'), ('round', 'rd')):
            if mode in b.get('left_out', {}) or 'seconds' not in b.get(mode, {}):
                continue
            name = f"b{b['block']:02d}-{short}"
            out.append(group_table(LADDER / runs[name], name, effort, rewards, extra=dict(block_whole=b['whole'])))
    return out


def build():
    groups = medium() + ladder('low') + ladder('xhigh')
    for g in groups:
        g['whole'] = all(a['success'] is not None for a in g['attempts'])
    return dict(sources=dict(medium=str(MEDIUM), low=str(LADDER_CELLS['low'].relative_to(RESEARCH)),
                             xhigh=str(LADDER_CELLS['xhigh'].relative_to(RESEARCH))),
                limit_seconds=LIMIT_SECONDS, groups=groups)


if __name__ == '__main__':
    table = build()
    (HERE / 'ATTEMPTS.json').write_text(json.dumps(table, indent=1) + '\n')
    from collections import Counter
    print(Counter((g['effort'], g['arm'], g['whole']) for g in table['groups']))
