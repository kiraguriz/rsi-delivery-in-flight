"""Samples shaped like the stopped leg's (rsi-dline1-d1-low-chess-1, 2026-11-26 09:03-09:04Z), read by the unchanged
policy and by the new one."""
import copy

import pytest

from opus_live_round_v1_20261109 import pressure as live
import task_limit_stall_v1_20261126 as fix

PREFIX = 'rsi-rsi-dline1-d1-low-chess-1-'
GIB = 1024**3
TASK = 'a'*64


def row(name=PREFIX + 'target-77cab11ff7bc', key=TASK, hits=0, oom=0, kills=0, limit=fix.LIMIT_BYTES, peak=None):
    return {'id': key, 'name': name, 'memory.max': limit, 'memory.peak': limit if peak is None else peak,
            'memory.current': limit - 4096, 'memory.stat': {},
            'memory.events': {'low': 0, 'high': 0, 'max': hits, 'oom': oom, 'oom_kill': kills, 'oom_group_kill': 0}}


def sample(t, psi, containers, *, available=7*GIB, guest_kills=0, level=1):
    return {'utc': 'x', 'monotonic': float(t),
            'host': {'valid': True, 'pressure_level': level, 'page_size': 16384, 'pages': {'Swapins': 0, 'Swapouts': 0}},
            'guest': {'valid': True, 'meminfo_kB': {'MemAvailable': available//1024},
                      'memory_psi': {'some': {'avg10': psi}, 'full': {'avg10': psi, 'avg60': 0.4}},
                      'vmstat': {'oom_kill': guest_kills}, 'containers': containers}}


def leg(**last):
    """Quiet; the container reclaims at its limit and the stall figure passes 1; one of its processes is killed."""
    return [sample(0, 0.0, [row()]),
            sample(5, 0.3, [row(hits=100)]),
            sample(10, 5.29, [row(hits=100)]),            # the figure rose again with no new hit, as at 09:03:37Z
            sample(15, 1.8, [row(hits=200)]),
            sample(20, 5.04, [row(hits=250, oom=3, kills=1)], **dict(dict(guest_kills=1), **last)),
            sample(25, 2.76, [row(hits=250, oom=3, kills=1)], **dict(dict(guest_kills=1), **last))]


def read(samples, policy):
    out = []
    for frame in samples:
        frame = copy.deepcopy(frame)
        state = policy.update(frame)
        out.append((state['mode'], state['reason'], frame))
    return out


@pytest.fixture
def unchanged(monkeypatch):
    monkeypatch.setattr(live, 'PREFIX', PREFIX)
    monkeypatch.setattr(live, 'at_limit', fix.AT_LIMIT)
    monkeypatch.setattr(live, 'Policy', fix.Policy.__mro__[1])
    return live.Policy


@pytest.fixture
def adopted(unchanged, monkeypatch):
    monkeypatch.setattr(fix, 'STALL', fix.STALL)
    fix.adopt()
    assert fix.adopted()
    return live.Policy


def test_the_unchanged_policy_stops_as_the_leg_did(unchanged):
    got = read(leg(), unchanged())
    assert [m for m, _, _ in got] == ['ok', 'ok', 'pause', 'pause', 'hard', 'hard']
    assert got[4][1] == 'new_guest_OOM,new_container_OOM'
    assert got[4][2]['task_cgroup_oom']['local_only'] is False


def test_the_containers_own_stall_and_kill_no_longer_pause_or_stop(adopted):
    got = read(leg(), adopted())
    assert [m for m, _, _ in got] == ['ok']*6
    oom = got[4][2]['task_cgroup_oom']
    assert oom == dict(local_only=True, container_ids=[TASK], guest_kill_delta=1, cgroup_kill_delta=1)
    note = got[2][2]['task_limit_stall']
    assert note == dict(containers=[TASK], full_avg10=5.29, read_as=0.0, seconds_since_limit=5.0)
    assert 'task_limit_stall' not in got[1][2]                       # a figure under the line is read as it is
    assert [f['guest']['memory_psi']['full']['avg10'] for _, _, f in got] == [0.0, 0.3, 5.29, 1.8, 5.04, 2.76]


def test_a_kill_the_counters_do_not_explain_still_stops(adopted):
    got = read(leg(guest_kills=2), adopted())
    assert got[4][:2] == ('hard', 'new_guest_OOM,new_container_OOM')


def test_a_vm_short_of_memory_still_pauses_and_stops(adopted):
    samples = leg()
    for frame in samples[2:]:
        frame['guest']['meminfo_kB']['MemAvailable'] = int(1.4*GIB)//1024
    got = read(samples, adopted())
    assert got[2][0] == 'pause' and 'guest_full_PSI_above_1' in got[2][1] and 'task_limit_stall' not in got[2][2]
    assert got[4][0] == 'hard'


def test_a_stall_without_a_container_at_its_limit_is_read_as_before(adopted):
    quiet = [sample(t, psi, [row()]) for t, psi in ((0, 0.0), (5, 1.5), (10, 11.0))]
    got = read(quiet, adopted())
    assert [m for m, _, _ in got] == ['ok', 'pause', 'hard'] and got[2][1] == 'guest_full_PSI_above_10'


def test_another_runs_container_or_another_limit_does_not_count(adopted):
    # (4 GiB is not used here: local_view reads this run's 4 GiB containers as the 2 GiB form, for an earlier round.)
    for other in (dict(name='rsi-someone-else-target-1', key='b'*64), dict(limit=3*GIB, peak=3*GIB, key='c'*64)):
        samples = [sample(0, 0.0, [row(**other)]), sample(5, 3.0, [row(hits=50, **other)])]
        got = read(samples, adopted())
        assert got[1][0] == 'pause' and 'task_limit_stall' not in got[1][2]


def test_the_reading_ends_a_minute_after_the_last_hit(adopted):
    samples = [sample(0, 0.0, [row()]), sample(5, 2.0, [row(hits=50)]),
               sample(5 + fix.WINDOW_SECONDS, 2.0, [row(hits=50)]), sample(6 + fix.WINDOW_SECONDS, 2.0, [row(hits=50)])]
    got = read(samples, adopted())
    assert [m for m, _, _ in got] == ['ok', 'ok', 'ok', 'pause']


def test_a_critical_host_is_read_as_before(adopted):
    samples = [sample(0, 0.0, [row()]), sample(5, 2.0, [row(hits=50)], level=4)]
    got = read(samples, adopted())
    assert got[1][0] == 'pause' and 'guest_full_PSI_above_1' in got[1][1]


def test_the_monitor_builds_the_new_policy(adopted, tmp_path):
    monitor = live.Monitor(tmp_path, 'session')
    assert type(monitor.policy) is fix.Policy
