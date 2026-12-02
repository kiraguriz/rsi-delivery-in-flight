import copy
import pytest
from .admission import quiet_window,PressurePolicy
from .resources import Resources


def frame(t, swap=0, pressure=2):
    return dict(monotonic=t,host=dict(valid=True,pressure_level=pressure,page_size=16384,pages={'Swapins':swap,'Swapouts':0}),
        guest=dict(valid=True,meminfo_kB={'MemAvailable':6*1024**2},memory_psi={'full':{'avg10':0}},vmstat={'oom_kill':0},containers=[]))


def test_baseline_requires_full_window_and_rejects_swap_or_bad_evidence():
    rows=[frame(0),frame(60),frame(120)]
    assert quiet_window(rows)
    assert not quiet_window(rows[:2])
    for changed in (frame(120,pressure=4),frame(120,pressure=3),frame(120,swap=60000)):
        assert not quiet_window(rows[:2]+[changed])
    bad=copy.deepcopy(rows);bad[1]['host']['valid']=False
    assert not quiet_window(bad)


def test_old_hard_swap_limit_is_preserved_and_new_pause_precedes_it():
    policy=PressurePolicy();assert policy.update(frame(0))['mode']=='ok'
    assert policy.update(frame(5,swap=12800))['mode']=='ok'
    assert policy.update(frame(10,swap=25600))['mode']=='pause'
    state=policy.update(frame(15,swap=38400))
    assert state['mode']=='hard' and state['reason']=='sustained_swap_IO_above_32MiBps'


def test_warning_is_named_and_unknown_level_fails_closed():
    assert PressurePolicy().update(frame(0))['host_pressure_label']=='warning'
    assert PressurePolicy().update(frame(0,pressure=3))['mode']=='hard'


def test_two_actors_cannot_consume_verifier_reservation(tmp_path):
    r=Resources(tmp_path/'resources.sqlite','test',pressure_guard=lambda:None);r.register('test','opus')
    a=r.acquire('test','a',2048,role='actor',timeout=0);b=r.acquire('test','b',2048,role='actor',timeout=0)
    with pytest.raises(TimeoutError):r.acquire('test','c',2048,role='actor',timeout=0)
    v=r.acquire('test','v',2048,role='verifier',timeout=0)
    with pytest.raises(TimeoutError):r.acquire('test','w',2048,role='verifier',timeout=0)
    s=r.snapshot();assert len(s['leases'])==3 and s['task_memory_cap_mb']==6144 and not s['memory_overcommit']
    assert s['vm_memory_gib']==8 and s['system_memory_reserved_mb']==2048
    for lease in (a,b,v):r.release(lease)
    r.finish('test');assert not r.snapshot()['leases']


def test_actual_runtime_uses_scoped_allocator_before_any_guest(tmp_path):
    from .run import Runtime,ZERO
    r=Runtime(tmp_path,'test',limits=ZERO,deadline=10000000000,clients=(None,None),pressure_guard=lambda:None)
    assert isinstance(r.resources,Resources)
    assert r.resources.snapshot()['role_caps']=={'actor':2,'verifier':1}
    assert len(r.resources.snapshot()['runs'])==1
    r.close()
