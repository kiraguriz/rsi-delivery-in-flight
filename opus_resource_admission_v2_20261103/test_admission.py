from .admission import warm_window
from opus_resource_recovery_20261103.test_resources import frame


def row(t,swap=0,mode='ok'):
    return dict(frame=frame(t,swap),state=dict(mode=mode,valid=True,epoch=t))


def test_burst_is_retained_but_a_later_full_minute_can_qualify():
    rows=[row(0),row(5,12800)]+[row(t,12800) for t in range(10,61,5)]
    assert not warm_window(rows,60)
    rows.append(row(65,12800))
    accepted=warm_window(rows,65)
    assert accepted and accepted[-1]['frame']['monotonic']-accepted[0]['frame']['monotonic']>=60
    assert len(rows)==14  # Input, including the burst, is unchanged.


def test_stale_gapped_invalid_or_paused_evidence_does_not_qualify():
    rows=[row(t) for t in range(0,61,5)]
    assert warm_window(rows,60)
    assert not warm_window(rows,96)
    assert not warm_window([row(0),row(60)],60)
    rows[-1]['state']['mode']='pause';assert not warm_window(rows,60)
    rows[-1]['state'].update(mode='ok',valid=False);assert not warm_window(rows,60)
