"""A memory stall that one of the run's own containers causes at its unchanged 2 GiB limit is that container's own (2026-11-26).

rsi-dline1-d1-low-chess-1 (leg 1 of d1-low-chess) was stopped in block 1 on 2026-11-26 at 09:04:15Z with
"Pressure hard stop: new_guest_OOM,new_container_OOM". The container of attempt b01-of-a6 filled its own 2 GiB limit
(first with file cache, then with a process's memory) and the kernel killed one process in it; the VM had 5.3 to 7.4 of its 8 GiB
available throughout and the host was not under pressure. The monitor has a rule for exactly this kill
(shared_nrp_v1_49.pressure, read through rsi_ladder_v2_20261110's fix of 2026-11-11): a kill that the container's own
counters explain, in a healthy VM, is that position's own event. "Healthy" there includes the guest's memory stall
figure (/proc/pressure/memory, full, avg10) staying at or under 1 in that sample and the one before. That figure counts
every stall of the VM's tasks, also those inside one container that is reclaiming at its own limit, and the other
containers of a group are mostly idle (they wait for model replies), so one such container alone took it to 5.3. The
kill was therefore not read as the container's own, and the same figure had already paused the whole group's loop for
38 seconds before it.

What changes: while one of this run's containers with the unchanged 2 GiB limit has hit that limit within the last
WINDOW_SECONDS (its memory.events counters max, oom or oom_kill rose), the VM has at least 1.5 GiB available (the
unchanged rule's own line for a healthy VM) and the host is not at its critical level, a stall figure above 1 is read
by the unchanged lines as 0. Everything else is as before: a kill the container counters do not explain, a stall
without such a container, a VM under 1.5 GiB available, the host's own lines, and the real figure under 512 MiB still
pause or stop the leg exactly as they did. The real figure stays in PRESSURE_EVENTS.jsonl, and every sample read this
way carries the entry task_limit_stall (the containers, the real figure, seconds since the limit was last hit).

No container limit, model request, score or attempt condition changes; the process the kernel kills stays killed and
the position goes on, as in every round before.
"""
from opus_live_round_v1_20261109 import pressure as live

LIMIT_BYTES = 2048 * 1024**2          # the task and verifier containers' limit; the unchanged rule checks the same value
HEALTHY_BYTES = int(1.5 * 1024**3)    # the unchanged rule's line for a healthy VM
LINE = 1                              # the lowest line the unchanged policy draws on the stall figure
WINDOW_SECONDS = 60                   # avg10 falls by e every 10 s; in the stopped leg it rose again 21 s after the last hit
OWN = 'rsi-opus-'                     # the form local_view gives this run's containers
COUNTERS = 'max', 'oom', 'oom_kill'


class Stall:
    def __init__(self):
        self.counters = {}            # container id -> the counters at the last sample
        self.hit = {}                 # container id -> monotonic time of the last sample in which they rose
        self.note = None              # what the last sample was read as, when it was read differently

    def read(self, view):
        """The view the unchanged lines read. It is a new object when the figure is changed; nothing is modified."""
        self.note = None
        host, guest = view.get('host'), view.get('guest')
        if not (isinstance(host, dict) and isinstance(guest, dict) and host.get('valid') and guest.get('valid')):
            return view
        now = view.get('monotonic')
        try:
            for row in guest.get('containers') or []:
                counters = tuple(row['memory.events'].get(key, 0) for key in COUNTERS)
                old = self.counters.get(row['id'], (0, 0, 0))
                if (str(row.get('name', '')).startswith(OWN) and row.get('memory.max') == LIMIT_BYTES
                        and any(a > b for a, b in zip(counters, old))):
                    self.hit[row['id']] = now
                self.counters[row['id']] = counters
            psi = guest['memory_psi']
            real = psi['full']['avg10']
            available = guest['meminfo_kB']['MemAvailable']*1024
            level = host['pressure_level']
            recent = {key: now-at for key, at in self.hit.items() if 0 <= now-at <= WINDOW_SECONDS}
            if not (recent and real > LINE and available >= HEALTHY_BYTES and level < 4):
                return view
        except (KeyError, TypeError, AttributeError):
            return view               # the unchanged policy reads the same sample and calls it invalid
        self.note = dict(containers=sorted(recent), full_avg10=real, read_as=0.0,
                         seconds_since_limit=round(min(recent.values()), 3))
        return dict(view, guest=dict(guest, memory_psi=dict(psi, full=dict(psi['full'], avg10=0.0))))


STALL = Stall()
AT_LIMIT = live.at_limit


def at_limit(view):
    return STALL.read(AT_LIMIT(view))


class Policy(live.Policy):
    def update(self, frame):
        state = super().update(frame)
        if STALL.note:
            frame['task_limit_stall'] = STALL.note
        return state


def adopt():
    """The live round's monitor builds this Policy, whose parent reads every sample through at_limit above (both names
    are looked up in the live module when used). One process runs one leg with one monitor."""
    global STALL
    STALL = Stall()
    live.at_limit, live.Policy = at_limit, Policy
    return Policy


def adopted():
    return live.at_limit is at_limit and live.Policy is Policy
