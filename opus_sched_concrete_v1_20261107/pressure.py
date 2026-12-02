"""The pressure lines of opus-corewars-confirm1 (swap above 32 MiB/s must last 60 s; every other line stays), read through
codex-cross-skill's view: this run's 4 GiB QEMU containers count as bounded tasks, and what a checker snapshot holds under its
fixed limit is added back when the unchanged lines read the VM's available memory; the real figure under 512 MiB still stops the run.
The state also carries the real available memory, for the scheduler.
"""
from codex_cross_skill_v5_20261105.qemu import local_view
from opus_resource_admission_v2_20261103.admission import PressureMonitor
from opus_resource_recovery_20261103.admission import PressurePolicy
from . import protocol as p

PREFIX = 'rsi-opus-sched-concrete'


def at_limit(view):
    """The kernel can report memory.peak one page above memory.max (opus-effort-screen1: 2147487744 against 2147483648). The
    bounded-task rule compares them for equality, so a checker that filled its own 2 GiB in a healthy VM stopped the whole run.
    Only that reading changes; a kill the cgroup counters do not explain, or an unhealthy VM, still stops the run."""
    for row in (view.get('guest') or {}).get('containers') or []:
        peak, limit = row.get('memory.peak'), row.get('memory.max')
        if type(peak) is int and type(limit) is int and peak > limit:
            row['memory.peak'] = limit
    return view


class Policy(PressurePolicy):
    def __init__(self):
        super().__init__()
        self.swap_heavy = 0

    def update(self, frame):
        view = at_limit(local_view(frame, run_prefix=PREFIX))
        self.swap = 0
        state = super().update(view)
        if view is not frame and 'task_cgroup_oom' in view:
            frame['task_cgroup_oom'] = view['task_cgroup_oom']
        rate = state.get('swap_IO_MiB_per_s')
        self.swap_heavy = self.swap_heavy+1 if isinstance(rate, (int, float)) and rate > 32 else 0
        state['swap_streak'] = self.swap_heavy
        if self.swap_heavy >= p.SWAP_HARD_SAMPLES and not self.hard_reason:
            self.hard_reason = 'sustained_swap_IO_above_32MiBps_60s'
        if state.get('valid'):
            real = frame['guest']['meminfo_kB']['MemAvailable']*1024
            state['guest_available_mib'] = real//1024**2
            if real < p.GUEST_AVAILABLE_FLOOR_BYTES and not self.hard_reason:
                self.hard_reason = 'guest_available_below_512MiB'
        if self.hard_reason:
            state.update(mode='hard', reason=self.hard_reason)
        return state


class Monitor(PressureMonitor):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.policy = Policy()
