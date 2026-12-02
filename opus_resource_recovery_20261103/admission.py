"""Host baseline and stricter admission, preserving every previous hard stop."""
import json
import time
from pathlib import Path
from capacity_validation_v1.telemetry import host_snapshot, host_delta
from shared_nrp_v1_49.pressure import PressurePolicy as ParentPolicy, PressureMonitor as ParentMonitor

PRESSURE_LABELS = {1: 'normal', 2: 'warning', 4: 'critical'}
BASELINE_SECONDS = 120
BASELINE_RATE_MIBPS = 8


def quiet_window(frames, seconds=BASELINE_SECONDS):
    if len(frames) < 2 or frames[-1]['monotonic']-frames[0]['monotonic'] < seconds:
        return False
    if any(not f.get('host', {}).get('valid') or f['host'].get('pressure_level') not in (1, 2) for f in frames):
        return False
    rates = [host_delta(a, b) for a, b in zip(frames, frames[1:])]
    return all(d is not None and d['swap_IO_MiB_per_s'] <= BASELINE_RATE_MIBPS for d in rates)


def host_baseline(path, allowance, *, seconds=BASELINE_SECONDS, maximum=180, sample=host_snapshot):
    """Admission observes the actual host; warning requires a quiet full window."""
    start = time.monotonic(); frames = []
    with Path(path).open('x') as out:
        while True:
            allowance(1)
            frame = dict(monotonic=time.monotonic(), epoch=time.time(), host=sample())
            frame['host']['pressure_label'] = PRESSURE_LABELS.get(frame['host'].get('pressure_level'), 'unknown')
            out.write(json.dumps(frame)+'\n'); out.flush(); frames.append(frame)
            while len(frames) > 2 and frames[-1]['monotonic']-frames[1]['monotonic'] >= seconds:
                frames.pop(0)
            if quiet_window(frames, seconds):
                return dict(passed=True, seconds=frames[-1]['monotonic']-frames[0]['monotonic'],
                    maximum_rate_MiBps=max(host_delta(a,b)['swap_IO_MiB_per_s'] for a,b in zip(frames,frames[1:])),
                    pressure_levels=sorted({f['host']['pressure_level'] for f in frames}))
            if time.monotonic()-start >= maximum:
                raise RuntimeError('Host baseline not quiet within bounded admission window; no guests admitted')
            time.sleep(min(5, allowance(5)))


class PressurePolicy(ParentPolicy):
    def __init__(self):
        super().__init__(); self.busy = 0; self.busy_since = None

    def update(self, frame):
        previous = self.previous
        state = super().update(frame)
        level = frame.get('host', {}).get('pressure_level')
        state['host_pressure_label'] = PRESSURE_LABELS.get(level, 'unknown')
        delta = host_delta(previous, frame) if previous else None
        rate = delta['swap_IO_MiB_per_s'] if delta else None
        state['swap_IO_MiB_per_s'] = rate
        self.busy = self.busy+1 if rate is not None and rate > BASELINE_RATE_MIBPS else 0
        if level not in PRESSURE_LABELS and frame.get('host', {}).get('valid'):
            self.hard_reason = 'unknown_host_pressure_level'
        if self.busy >= 2:
            self.busy_since = self.busy_since or time.time()
        elif rate is not None and rate <= BASELINE_RATE_MIBPS:
            self.busy_since = None
        if self.busy_since and time.time()-self.busy_since >= 120:
            self.hard_reason = self.hard_reason or 'sustained_admission_swap_pause_120s'
        if self.hard_reason:
            state.update(mode='hard', reason=self.hard_reason)
        elif self.busy_since:
            state.update(mode='pause', reason='swap_IO_above_8MiBps_twice',
                pause_since=min(x for x in (state.get('pause_since'), self.busy_since) if x is not None))
        return state


class PressureMonitor(ParentMonitor):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs); self.policy = PressurePolicy()

    def settle(self, allowance, seconds=60):
        start = time.monotonic(); frames = []
        while time.monotonic()-start < seconds:
            allowance(1)
            state = json.loads((self.runtime/'PRESSURE.json').read_text())
            if state['mode'] != 'ok':
                raise RuntimeError('VM warm baseline did not admit work: '+state['reason'])
            time.sleep(min(5, allowance(5)))
        rows = [json.loads(s) for s in (self.runtime/'PRESSURE_EVENTS.jsonl').read_text().splitlines()]
        frames = [r['frame'] for r in rows if r['frame']['monotonic'] >= start-6]
        if not quiet_window(frames, seconds-10):
            raise RuntimeError('VM warm baseline lacked continuous quiet evidence')
        return dict(passed=True, seconds=seconds, samples=len(frames))
