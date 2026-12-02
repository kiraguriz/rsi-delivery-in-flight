"""Predictions for the v3 low cell (v3-low-sched, scheduler x Luna low), written while it runs and before its record
is locked or any of its scores is read.

The model is filled from the v2 low cell only (same task, same effort; ATTEMPTS.json). The v3 cell differs in one
way the attempts can feel: Luna may end a reply without calling a tool (tool_choice auto).

For the ablation (on_finish against round, the blocks where both count) and for live against on_finish, with as
many pairs as the cell ends up with (6, 7 or 8):
  - the pooled time ratio (sum of on_finish seconds over sum of round seconds): median and 90% range
  - the extra successes per group (on_finish minus round, mean over pairs): median and 90% range
  - the chance that the ablation passes on time, on successes, on both (rsi_ladder_v2_20261110.protocol.judge)
  - live against on_finish: the model has no place for live's early items, so live = on_finish; the 90% range of the
    pooled time ratio live/on_finish under that

How it will be read, written down now:
  - within range: the model's account (independent attempts before the note, one speed per note, the note reaching
    running attempts) is enough for this cell
  - time ratio below the 5% bound (as the v2 low cell was, 0.326 at its 0.9th percentile of 6 pairs): round groups at
    low do worse than the model allows; the next thing to look at is how round's first-round attempts end without a
    note, against on_finish's attempts before their note
  - above the 95% bound: sharing on finish helps less than the model says

    python -m mechanism_model_v1_20261113.predict    # writes PREDICTIONS.v3-low-sched.json
"""
import hashlib
import json
import random
import statistics
import time
from pathlib import Path

from . import fit, model

HERE = Path(__file__).resolve().parent
PAIRS = (6, 7, 8)


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def spread(xs):
    q = statistics.quantiles(xs, n=20)
    return dict(p05=round(q[0], 3), median=round(statistics.median(xs), 3), p95=round(q[-1], 3))


def predict(runs=10000, trials=4000, seed=2026111302):
    table = json.loads((HERE / 'ATTEMPTS.json').read_text())
    pools = fit.pools(table, 'low')
    sim = model.simulate(pools, runs=runs, seed=seed, arms=('round', 'on_finish'))
    live = model.simulate(pools, runs=runs, seed=seed + 1, arms=('on_finish',))['on_finish']['draws']
    of, rd = sim['on_finish']['draws'], sim['round']['draws']
    rng = random.Random(seed)
    out = {}
    for n in PAIRS:
        ratios, gains, live_ratios = [], [], []
        for _ in range(trials):
            a, b, c = ([rng.choice(pool) for _ in range(n)] for pool in (of, rd, live))
            ratios.append(sum(x[0] for x in a) / sum(y[0] for y in b))
            gains.append((sum(x[1] for x in a) - sum(y[1] for y in b)) / n)
            live_ratios.append(sum(z[0] for z in c) / sum(x[0] for x in a))
        out[n] = dict(ablation_time_ratio=spread(ratios), ablation_extra_successes_per_group=spread(gains),
                      ablation_passes=model.power(sim, n, trials=trials, seed=seed + n),
                      live_over_on_finish_time_ratio=spread(live_ratios))
    return dict(
        cell='v3-low-sched', written_utc=time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime()),
        scores_of_this_cell_read=False,
        model_filled_from='v2 low cell (rsi_ladder_low_sched_first9_20261111), its whole groups only',
        pools=fit.describe(pools),
        means=dict(round=dict(seconds=round(sim['round']['seconds']), successes=round(sim['round']['successes'], 2)),
                   on_finish=dict(seconds=round(sim['on_finish']['seconds']),
                                  successes=round(sim['on_finish']['successes'], 2))),
        by_pairs=out,
        reading=dict(within='the model is enough for this cell',
                     below_p05='round groups at low do worse than the model allows: look at how round first-round '
                               'attempts end without a note against on_finish attempts before their note',
                     above_p95='sharing on finish helps less than the model says'),
        files={name: sha(HERE / name) for name in ('ATTEMPTS.json', 'data.py', 'model.py', 'fit.py', 'predict.py')})


if __name__ == '__main__':
    result = predict()
    (HERE / 'PREDICTIONS.v3-low-sched.json').write_text(json.dumps(result, indent=1) + '\n')
    for n, v in result['by_pairs'].items():
        print(n, json.dumps(v))
