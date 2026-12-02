"""Continuous read-only pressure sampling; request guards read only fresh cached state."""
import json
import threading
import time
from pathlib import Path
from capacity_validation_v1.telemetry import host_snapshot, guest_snapshot, host_delta
from .common import save, utc
from .shutdown import StopRequested

INTERVAL_SECONDS=5
MAX_AGE_SECONDS=35  # includes bounded read-only VM probe latency

class PressurePolicy:
    def __init__(self):
        self.previous=None; self.invalid=0; self.critical=0; self.swap=0
        self.oom={}; self.guest_oom=None; self.pause_since=None; self.hard_reason=None

    def update(self, frame):
        host,guest=frame.get('host',{}),frame.get('guest',{})
        valid=bool(host.get('valid') and guest.get('valid'))
        reasons=[]; soft=[]
        if valid:
            try:
                avail=guest['meminfo_kB']['MemAvailable']*1024
                psi=guest['memory_psi']['full']['avg10']
                pressure=host['pressure_level']
                guest_oom=guest['vmstat']['oom_kill']
                if any(r.get('missing') or not isinstance(r.get('memory.events'),dict) for r in guest.get('containers',[])):
                    raise ValueError('Incomplete container cgroup evidence')
            except (KeyError,TypeError,ValueError):valid=False
        if not valid:
            self.invalid+=1; self.critical=0;self.swap=0
            if self.invalid>=3:reasons.append('three_invalid_pressure_samples')
            soft.append('invalid_pressure_sample')
        else:
            self.invalid=0
            self.critical=self.critical+1 if pressure>=4 else 0
            delta=host_delta(self.previous,frame) if self.previous else None
            rate=delta['swap_IO_MiB_per_s'] if delta else None
            self.swap=self.swap+1 if rate is not None and rate>32 else 0
            if avail<1024**3:reasons.append('guest_available_below_1GiB')
            if psi>10:reasons.append('guest_full_PSI_above_10')
            if self.critical>=2:reasons.append('sustained_host_critical')
            if self.swap>=3:reasons.append('sustained_swap_IO_above_32MiBps')
            guest_delta=max(0,guest_oom-self.guest_oom) if self.guest_oom is not None else 0
            local_oom=[];local_kills=0;unattributed=False
            for row in guest.get('containers',[]):
                events=row['memory.events']; counters=(events.get('oom',0),events.get('oom_kill',0))
                old=self.oom.get(row['id'],(0,0))
                if any(a>b for a,b in zip(counters,old)):
                    limit=row.get('memory.max');peak=row.get('memory.peak')
                    bounded=(str(row.get('name','')).startswith('rsi-opus-')
                             and type(limit) is int and limit==2048*1024**2
                             and type(peak) is int and peak==limit
                             and counters[0]>old[0])
                    if bounded:
                        local_oom.append(row['id']);local_kills+=max(0,counters[1]-old[1])
                    else:unattributed=True
                self.oom[row['id']]=counters
            # Linux vmstat includes memory-cgroup kills. A task that exhausted
            # its unchanged 2 GiB limit is local evidence, not a VM OOM, only
            # when fresh cgroup deltas explain every guest kill and pressure is
            # healthy. Never suppress unaccounted or system-wide OOM.
            prior_host=(self.previous or {}).get('host',{})
            prior_guest=(self.previous or {}).get('guest',{})
            previous_healthy=(prior_host.get('valid') and prior_guest.get('valid')
                and prior_host.get('pressure_level',4)<4
                and prior_guest.get('meminfo_kB',{}).get('MemAvailable',0)*1024>=1.5*1024**3
                and prior_guest.get('memory_psi',{}).get('full',{}).get('avg10',11)<=1)
            local_only=(bool(local_oom) and not unattributed and self.guest_oom is not None and previous_healthy
                        and guest_delta==local_kills and avail>=1.5*1024**3
                        and psi<=1 and pressure<4)
            if guest_delta and not local_only:reasons.append('new_guest_OOM')
            if (local_oom or unattributed) and not local_only:reasons.append('new_container_OOM')
            self.guest_oom=guest_oom
            frame['task_cgroup_oom']={'local_only':local_only,'container_ids':local_oom,
                                      'guest_kill_delta':guest_delta,'cgroup_kill_delta':local_kills}
            if avail<1.5*1024**3:soft.append('guest_available_below_1.5GiB')
            if psi>1:soft.append('guest_full_PSI_above_1')
            if pressure>=4:soft.append('host_critical')
            # One swap peak is retained as evidence; no single-peak stop/pause.
        self.previous=frame
        if reasons and self.hard_reason is None:self.hard_reason=','.join(reasons)
        if soft and self.pause_since is None:self.pause_since=time.time()
        if not soft:self.pause_since=None
        if self.pause_since is not None and time.time()-self.pause_since>=120 and not self.hard_reason:
            self.hard_reason='pressure_pause_exceeded_120_seconds'
        return {'pause_since':self.pause_since,'mode':'hard' if self.hard_reason else ('pause' if soft else 'ok'),
                'reason':self.hard_reason or ','.join(soft), 'valid':valid,
                'invalid_streak':self.invalid,'critical_streak':self.critical,'swap_streak':self.swap}

def cached_guard(path, session_id, *, timeout=120, allow_pause=False):
    deadline=time.monotonic()+timeout
    while True:
        try:state=json.loads(Path(path).read_text())
        except (OSError,ValueError) as exc:raise StopRequested('Pressure evidence missing/invalid; no new operation') from exc
        age=time.time()-state.get('epoch',0)
        if state.get('session_id')!=session_id or age<0 or age>MAX_AGE_SECONDS:
            raise StopRequested('Pressure evidence stale/session mismatch; no new operation')
        if state.get('mode')=='hard':raise StopRequested('Pressure hard stop: '+state.get('reason',''))
        if state.get('mode')=='ok':return state
        if state.get('mode')!='pause':raise StopRequested('Unknown pressure mode')
        if time.time()-state.get('pause_since',0)>=120:raise StopRequested('Pressure pause exceeded 120 seconds')
        if allow_pause:return state
        if time.monotonic()>=deadline:raise TimeoutError('Pressure admission temporarily paused; no environment started')
        time.sleep(min(.1,max(0,deadline-time.monotonic())))

class PressureMonitor:
    def __init__(self,runtime,session_id,*,sampler=None):
        self.runtime=Path(runtime);self.session_id=session_id;self.policy=PressurePolicy()
        self.sampler=sampler or self.sample;self.closed=threading.Event();self.thread=None
    @staticmethod
    def sample():
        frame={'utc':utc(),'monotonic':time.monotonic()}
        for key,fn in [('host',host_snapshot),('guest',lambda:guest_snapshot(prefixes=('',)))]:
            try:frame[key]=fn()
            except Exception as exc:frame[key]={'valid':False,'error':type(exc).__name__,'detail':str(exc)}
        return frame
    def tick(self):
        try:frame=self.sampler()
        except Exception as exc:frame={'monotonic':time.monotonic(),'error':str(exc)}
        state={**self.policy.update(frame),'session_id':self.session_id,'epoch':time.time(),'utc':utc()}
        with (self.runtime/'PRESSURE_EVENTS.jsonl').open('a') as f:
            f.write(json.dumps({'state':state,'frame':frame})+'\n')
        save(self.runtime/'PRESSURE.json',state)
        return state
    def start(self):
        # Require valid evidence before even the zero-model smoke may create guests.
        state=self.tick()
        if state['mode']!='ok':raise RuntimeError('Initial pressure evidence does not admit guests: '+state['reason'])
        self.thread=threading.Thread(target=self.run,name='core49-pressure',daemon=True);self.thread.start()
    def run(self):
        while not self.closed.wait(INTERVAL_SECONDS):
            try:self.tick()
            except Exception:
                # A failed write leaves stale state; manager/request guard then stops admission.
                return
    def close(self):
        self.closed.set()
        if self.thread:self.thread.join(timeout=35)
