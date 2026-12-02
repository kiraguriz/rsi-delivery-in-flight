"""Recounts three finished cells from their locked ANALYSIS.json, over every started position. Zero models.

The cells' summaries describe exams and practice only over the blocks that ran to their end (rsi_ladder_v2_20261110
analyze.entries skips a block cut by the end of its leg). AGENTS.md's rule is that every started position counts. This
writes, per cell and part, what the rows hold for every started block, beside what the summary described, and two
checks that need no new run:

  refilled   on_finish's Actor seconds against the round group's own attempts laid out with a free slot refilled at
             once (the summaries' "scheduling share"): how many blocks on_finish is still faster, one-sided exact
             signed-rank p
  note       seconds from a group's first start to its note being ready, on_finish against round; and inside each
             group, the seconds between its source ending and its note being ready

Nothing here is a judgment of a cell; the locked judgments stay as they are. Run from 10_rsiagent_self_improvement:
  python3 -B astra_review_check_v1_20261117/recount.py
"""
from collections import defaultdict
import itertools
import json
import math
from pathlib import Path

HERE = Path(__file__).resolve().parent
CELLS = {'v2-low-sched': 'rsi_ladder_low_sched_first9_20261111', 'xhigh-trial': 'rsi_ladder_xhigh_trial_result_v2_20261113',
         'v3-low-sched': 'rsi_ladder_v3_low_sched_result_v1_20261115'}
NAMES = dict(none='none', phase1='original_phase1', phase2='original', of='on_finish', lv='live', rd='round')


def signed_rank_p(d):
    """One-sided exact signed-rank p that the differences are below zero (no ties among these values)."""
    n = len(d)
    rank = {i: r for r, i in enumerate(sorted(range(n), key=lambda i: abs(d[i])), 1)}
    seen = sum(rank[i] for i in range(n) if d[i] < 0)
    return sum(sum(r for r, s in zip(range(1, n + 1), signs) if s) >= seen
               for signs in itertools.product((0, 1), repeat=n)) / 2 ** n


def ratio(blocks, a, b, key):
    d = [math.log(x[a][key] / x[b][key]) for x in blocks]
    return dict(pairs=len(d), blocks=[x['block'] for x in blocks], first_smaller=sum(v < 0 for v in d),
                pooled_ratio=round(sum(x[a][key] for x in blocks) / sum(x[b][key] for x in blocks), 3),
                p=signed_rank_p(d) if d else None)


def recount(analysis):
    exams, attempts = defaultdict(lambda: defaultdict(int)), defaultdict(lambda: defaultdict(int))
    for r in analysis['rows']:
        t = (exams if r['kind'] == 'exam' else attempts)[NAMES[r['part']]]
        t['started'] += 1
        t['scored'] += r['reward'] is not None
        t['successes'] += r['reward'] == 1
        if r['kind'] == 'attempt' and r.get('note_delivered'):
            t['got_note'] += 1
            t['successes_with_note'] += r['reward'] == 1
    described = analysis['descriptive']
    out = dict(started_blocks=len(analysis['blocks']), finished_blocks=sum(b['finished'] for b in analysis['blocks']),
               exams={k: dict(all_started=dict(v), summary=f"{described['exams'][k]['successes']}/{described['exams'][k]['exams']}")
                      for k, v in exams.items()},
               attempts={k: dict(all_started=dict(v), summary=f"{described['practice'][k]['successes']}/"
                                                              f"{described['practice'][k]['attempts']}")
                         for k, v in attempts.items()})
    both = [b for b in analysis['blocks'] if 'round' in b and 'on_finish' in b]
    laid = [dict(block=b['block'], on_finish=dict(s=b['on_finish']['actor_seconds']),
                 round=dict(s=b['round']['refilled_seconds'])) for b in both]
    out['refilled'] = ratio(laid, 'on_finish', 'round', 's')
    noted = [b for b in both if b['round']['note_ready_seconds'] and b['on_finish']['note_ready_seconds']]
    out['note'] = dict(
        ready=ratio(noted, 'on_finish', 'round', 'note_ready_seconds'),
        source=ratio(noted, 'on_finish', 'round', 'source_seconds'),
        source_to_ready_seconds={name: [round(b[name]['note_ready_seconds'] - b[name]['source_seconds']) for b in noted]
                                 for name in ('on_finish', 'round')})
    return out


if __name__ == '__main__':
    value = {cell: recount(json.loads((HERE.parent / folder / 'ANALYSIS.json').read_text())) for cell, folder in CELLS.items()}
    (HERE / 'RECOUNT.json').write_text(json.dumps(value, ensure_ascii=False, indent=1) + '\n')
    print(json.dumps(value, ensure_ascii=False, indent=1))
