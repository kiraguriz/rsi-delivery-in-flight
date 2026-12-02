import json
import time
from opus_resource_recovery_20261103.admission import (
    PressureMonitor as ParentMonitor, host_baseline, quiet_window)
from shared_nrp_v1_49.pressure import MAX_AGE_SECONDS


def warm_window(rows, now, seconds=60):
    selected=list(rows)
    if not selected:return []
    while len(selected)>2 and selected[-1]['frame']['monotonic']-selected[1]['frame']['monotonic']>=seconds:
        selected.pop(0)
    if any(r['state']['mode']!='ok' or not r['state']['valid'] for r in selected):return []
    if not 0<=now-selected[-1]['state']['epoch']<=MAX_AGE_SECONDS:return []
    frames=[r['frame'] for r in selected]
    if any(b['monotonic']-a['monotonic']>MAX_AGE_SECONDS for a,b in zip(frames,frames[1:])):return []
    return selected if quiet_window(frames,seconds) else []


class PressureMonitor(ParentMonitor):
    def settle(self, allowance, seconds=60, maximum=180):
        """Wait for a full stable minute; do not discard bursts or reset the clock."""
        start=time.monotonic()
        while True:
            allowance(1)
            state=json.loads((self.runtime/'PRESSURE.json').read_text())
            if state['mode']=='hard':raise RuntimeError('VM baseline hard stop: '+state['reason'])
            rows=[json.loads(s) for s in (self.runtime/'PRESSURE_EVENTS.jsonl').read_text().splitlines()]
            accepted=warm_window(rows,time.time(),seconds)
            if accepted:
                return dict(passed=True,seconds=seconds,samples=len(accepted),
                    actual_quiet_seconds=accepted[-1]['frame']['monotonic']-accepted[0]['frame']['monotonic'],
                    total_wait_seconds=time.monotonic()-start,maximum_wait_seconds=maximum,
                    earlier_samples_preserved=True)
            if time.monotonic()-start>=maximum:raise RuntimeError('VM baseline did not recover within bounded wait')
            time.sleep(min(5,allowance(5)))
