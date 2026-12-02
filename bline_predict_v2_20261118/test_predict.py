import hashlib
import json
import math
from pathlib import Path
from tempfile import TemporaryDirectory

import pytest

from . import predict


CANDIDATES = [
    ('s2-low-ptcli', 'pytorch-model-cli', 'low', 6),
    ('s2-medium-eig', 'largest-eigenval', 'medium', 3),
    ('s2-low-gitmb', 'git-multibranch', 'low', 4),
    ('s2-high-sparql', 'sparql-university', 'high', 5),
]


def selection(n):
    cells = CANDIDATES[:n]
    results = {}
    for cell, task, effort, right in cells:
        first = dict(started=12, graded=12, right=right, done=right, done_right=right,
                     statuses={'done': right, 'timeout': 12 - right}, median_active_seconds=504.)
        noted = dict(started=8, graded=7, right=7, done=7, done_right=7,
                     statuses={'done': 7, 'infra': 1}, median_active_seconds=97.)
        results[cell] = dict(task=task, effort=effort, first=first, with_note=noted, note_blocks=2)
    return json.dumps(dict(taken=list(results), results=results)).encode()


@pytest.fixture(scope='module')
def outputs():
    # Keep even the synthetic SELECTION.json and disposable output folders inside this package.
    with TemporaryDirectory(dir=Path(__file__).parent) as directory:
        root = Path(directory)
        output = {}
        for n in (3, 4):
            path = root / f'screen{n}' / 'SELECTION.json'
            path.parent.mkdir()
            path.write_bytes(selection(n))
            out = path.parent / 'locked'
            args = ['--selection', str(path), '--out', str(out), '--trials', '48']
            predict.main(args)
            target = out / 'PREDICTIONS.json'
            contents = target.read_bytes()
            output[n] = json.loads(contents)
            with pytest.raises(SystemExit) as exc:
                predict.main(args)
            assert exc.value.code == 1
            assert target.read_bytes() == contents
            if n == 3:
                predict.main([*args, '--out', str(root / 'repeated')])
                repeated = json.loads((root / 'repeated/PREDICTIONS.json').read_bytes())
                assert {k: v for k, v in repeated.items() if k != 'written_utc'} == {
                    k: v for k, v in output[n].items() if k != 'written_utc'}
        return output


def interval(x):
    assert set(x) == {'p05', 'median', 'p95'}
    assert x['p05'] <= x['median'] <= x['p95']


@pytest.mark.parametrize('n', [3, 4])
def test_prediction_structure(outputs, n):
    result = outputs[n]
    assert result['selection_sha256'] == hashlib.sha256(selection(n)).hexdigest()
    assert result['formal_scores_read'] is False
    assert result['trials'] == 48 and result['seed'] == predict.SEED
    assert result['written_utc'] and result['known_gap'] == predict.GAP
    assert result['taken'] == [c[0] for c in CANDIDATES[:n]]
    assert list(result['selected']) == [s.replace('s2-', 'b2-') for s in result['taken']]
    for cell, point in result['selected'].items():
        assert point['pool_effort'] == ('medium' if point['effort'] == 'high' else point['effort'])
        assert point['screen']['with_note']['share_right'] == 1
        assert point['screen']['note_blocks'] == 2
        for u in ('1', '0.5'):
            scenario = point['scenarios'][u]
            for comparison in ('primary', 'wave'):
                for metric in predict.METRICS:
                    interval(scenario[comparison][metric])
            for arm in ('new_only', 'on_finish'):
                for metric in ('seconds', 'calibrated', 'work'):
                    interval(scenario['sequential'][arm][metric])
            for arm in predict.power.ARMS:
                for metric in ('seconds', 'successes'):
                    interval(scenario['group_means'][arm][metric])
            interval(scenario['eight_blocks_hours'])
            for wave in ('first', 'with_note'):
                check = scenario['duration_check'][wave]
                assert check['model_median_seconds'] > 0
                assert check['screen_over_model'] == pytest.approx(
                    point['screen'][wave]['median_active_seconds'] / check['model_median_seconds'])
    for pools in result['pooled'].values():
        all_tasks = pools['all_selected']
        assert all_tasks['cells'] == list(result['selected'])
        assert all_tasks['pairs'] == 8 * n
        assert all_tasks['sufficient']
        for metric in predict.METRICS:
            interval(all_tasks['primary'][metric])
        for values in all_tasks['pass_probability'].values():
            assert set(values) == {'seconds', 'successes', 'tokens', 'time_and_successes'}
            assert all(0 <= p <= 1 for p in values.values())
            assert values['time_and_successes'] <= min(values['seconds'], values['successes'])


def test_posterior_and_usefulness(outputs):
    points = outputs[3]['selected']
    symmetric = points['b2-low-ptcli']
    lower = points['b2-medium-eig']
    assert symmetric['beta'] == [7, 7] and lower['beta'] == [4, 10]
    assert len(symmetric['p_midpoints']) == len(lower['p_midpoints']) == 20
    assert predict.statistics.median(symmetric['p_midpoints']) == pytest.approx(.5)
    assert predict.statistics.median(lower['p_midpoints']) < .3
    assert lower['p_midpoints'][0] < .2
    strong, weak = (outputs[3]['pooled'][u]['all_selected']['primary'] for u in ('1', '0.5'))
    assert strong['seconds']['median'] < weak['seconds']['median'] < 1
    assert strong['successes']['median'] > weak['successes']['median'] > 0


def test_development_and_filtered_pool(outputs):
    three, four = outputs[3], outputs[4]
    assert four['development'] == three['development']
    dev = four['development']['b2-low-sched']
    assert dev['beta'] == [31, 41] and dev['limit_seconds'] == 1800
    assert set(dev['scenarios']) == {'1'}
    for u in ('1', '0.5'):
        assert four['pooled'][u]['without_previously_used'] == three['pooled'][u]['all_selected']


def test_insufficient_and_empty_pool():
    data = json.loads(selection(2))
    # Both previously used tasks, exercising an empty filtered aggregate.
    for old, cell, task, effort in [
        ('s2-low-ptcli', 's2-low-mjcf', 'tune-mjcf', 'low'),
        ('s2-medium-eig', 's2-high-sparql', 'sparql-university', 'high'),
    ]:
        data['results'][cell] = dict(data['results'].pop(old), task=task, effort=effort)
    data['taken'] = list(data['results'])
    data['results'][data['taken'][0]]['with_note']['median_active_seconds'] = None
    result = predict.predict(json.dumps(data).encode(), trials=1)
    for scenario in result['pooled'].values():
        for name, pairs in [('all_selected', 16), ('without_previously_used', 0)]:
            bucket = scenario[name]
            assert bucket['pairs'] == pairs and not bucket['sufficient']
            assert (bucket['primary'] is None) == (pairs == 0)
            assert all(p == 0 for proxy in bucket['pass_probability'].values() for p in proxy.values())
    check = result['selected']['b2-low-mjcf']['scenarios']['1']['duration_check']['with_note']
    assert check['screen_over_model'] is None


def test_pairing_hours_and_shared_p(monkeypatch):
    draws = []

    def group(p, rng, arm, usefulness):
        draws.append((p, arm))
        n = sum(arm == a for _, a in draws)
        seconds = n if arm == 'on_finish' else 16
        return dict(seconds=seconds, work=seconds * 2, successes=int(arm == 'on_finish'))

    monkeypatch.setattr(predict.power, 'group', group)
    orders = predict.plan.ORDERS
    row, main = predict.simulate_point(range(20), 5, orders, 1, predict.random.Random(13), 3)
    ps = []
    for i in range(3):
        batch = draws[28*i:28*(i+1)]
        assert len({p for p, _ in batch}) == 1
        assert sum(arm == 'sequential' for _, arm in batch) == 4
        ps.append(batch[0][0])
    assert len(set(ps)) > 1
    assert main[0]['seconds'] == pytest.approx([math.log(16/n) for n in range(1, 9)])
    assert main[0]['calibrated'] == pytest.approx([math.log(37/(2*n+5)) for n in range(1, 9)])
    mid = range(9, 17)
    assert row['primary']['seconds']['median'] == pytest.approx(math.prod(n/16 for n in mid)**(1/8))
    assert row['primary']['successes']['median'] == 1
    assert row['sequential']['on_finish']['seconds']['median'] == pytest.approx(
        math.prod(n/16 for n in range(9, 13))**.25)
    assert row['eight_blocks_hours']['median'] == pytest.approx((20*16 + sum(mid))/3600)


def test_task_weighted_effects_and_holm_families():
    # Two trials. Time and successes pass both times. The raw-work proxy passes once.
    # The calibrated proxy runs in the opposite direction in both trials.
    cells = ['a', 'b', 'c']
    data = {}
    for i, cell in enumerate(cells, start=1):
        common = dict(seconds=[math.log(i + 1)] * 8, successes=[i] * 8, calibrated=[-1.] * 8)
        data[cell] = [dict(common, work=[1.] * 8), dict(common, work=[0.] * 8)]
    pooled = predict.pool(data, cells, 2)
    assert pooled['primary']['seconds']['median'] == pytest.approx(24**(-1/3))
    assert pooled['primary']['successes']['median'] == 2
    for proxy, expected in [('work', .5), ('calibrated', 0.)]:
        assert pooled['pass_probability'][proxy] == dict(seconds=1., successes=1., tokens=expected,
                                                        time_and_successes=1.)


def test_two_screen_batches_effort_none_and_build_pmars():
    # 2026-11-19: the second batch's SELECTION.json names both batches' cells in all_taken, its results only its own.
    first = json.loads(selection(4))
    keep = ['s2-medium-eig', 's2-high-sparql']
    first['results'] = {k: first['results'][k] for k in keep}
    first['taken'] = keep
    second_results = {}
    for cell, task, effort in (('s3-low-pmars', 'build-pmars', 'low'), ('s3-none-ptcli', 'pytorch-model-cli', 'none')):
        tally = json.loads(selection(1))['results']['s2-low-ptcli']
        second_results[cell] = dict(tally, task=task, effort=effort)
    second = dict(taken=list(second_results), all_taken=keep + list(second_results), results=second_results)
    batches = [json.dumps(first).encode(), json.dumps(second).encode()]
    result = predict.predict(batches, trials=2)
    assert result['taken'] == second['all_taken']
    assert result['selection_sha256'] == [hashlib.sha256(b).hexdigest() for b in batches]
    assert result['selected']['b2-none-ptcli']['pool_effort'] == 'low'
    assert result['selected']['b2-low-pmars']['limit_seconds'] == 900
    assert result['pooled']['1']['all_selected']['sufficient']
    with pytest.raises(ValueError, match='one screen cell'):
        predict.predict([batches[0], batches[0]], trials=1)
