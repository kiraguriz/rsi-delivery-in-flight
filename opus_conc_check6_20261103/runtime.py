"""Six positions at once in an 8 GiB VM (option A); every container keeps its 2 GiB limit.

Admission counts measured use, not the nominal 2 GiB ceiling: real Git Actor containers
peaked at 558 MiB and verifier workspaces at 13 MiB across the 11/02-11/03 raw samples.
Live guest-memory guards (pause below 1.5 GiB available, stop below 1 GiB) stay unchanged.
"""
import math
import threading
import time
import uuid

from opus_git_probe_fix_20261102.runtime import Runtime as ParentRuntime, Factory, VM, Verifier
from opus_transfer_hybrid_20261102.resources import Resources as ParentResources, _ROLE

VM_GIB = 8
POSITIONS = 6
SYSTEM_MB = 2048
ACTORS = 6
VERIFIERS = 6
MEMORY_MB = 2048
RESERVATION_MB = {'actor': 896, 'verifier': 64}


class Resources(ParentResources):
    def acquire(self, run_id, container_name, memory_mb, cpu=1, timeout=3600, *, role=None):
        role = role or _ROLE.get()
        if (role not in ('actor', 'verifier') or type(memory_mb) is not int or memory_mb != MEMORY_MB
                or cpu != 1 or not container_name or len(container_name) > 200
                or type(timeout) not in (int, float) or not math.isfinite(timeout) or timeout < 0):
            raise ValueError('Exact 2 GiB/one CPU and explicit bounded role required')
        deadline = time.monotonic()+timeout
        while True:
            self.pressure_guard()
            with self._db() as db:
                db.execute('BEGIN IMMEDIATE')
                if db.execute('SELECT route,max_mb,active FROM runs WHERE id=?', (run_id,)).fetchone() != ('opus', MEMORY_MB, 1):
                    raise RuntimeError('Resource identity/limits changed')
                if db.execute("SELECT 1 FROM leases WHERE name=? AND state='held'", (container_name,)).fetchone():
                    raise RuntimeError('Container already leased')
                held = dict(db.execute("SELECT r.role,COUNT(*) FROM leases l JOIN hybrid_roles r ON l.id=r.lease_id "
                                       "WHERE l.state='held' GROUP BY r.role").fetchall())
                cap = ACTORS if role == 'actor' else VERIFIERS
                reserved = sum(RESERVATION_MB[k]*v for k, v in held.items())
                if held.get(role, 0) < cap and reserved+RESERVATION_MB[role] <= VM_GIB*1024-SYSTEM_MB:
                    lease = uuid.uuid4().hex
                    db.execute('INSERT INTO leases VALUES(?,?,?,?,?,?,?)', (lease,run_id,container_name,memory_mb,cpu,'held',time.time()))
                    db.execute('INSERT INTO hybrid_roles VALUES(?,?)', (lease,role))
                    return lease
            if time.monotonic() >= deadline:
                raise TimeoutError('Six-position capacity occupied; no guest started')
            time.sleep(min(.02, max(0, deadline-time.monotonic())))

    def snapshot(self):
        state = super().snapshot()
        state.update(role_caps={'actor': ACTORS, 'verifier': VERIFIERS}, vm_memory_gib=VM_GIB,
            system_memory_reserved_mb=SYSTEM_MB, container_limit_mb=MEMORY_MB,
            admission_reservation_mb=dict(RESERVATION_MB), nominal_limits_exceed_vm=True)
        return state


class Runtime(ParentRuntime):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # Same registered SQLite run; only the admission adapter changes.
        self.resources = Resources(self.root/'resources.sqlite', self.run_id,
            pressure_guard=kwargs.get('pressure_guard'))
        # One verifier per running position; queueing would spend that Actor's 900 s.
        self.verifier = threading.BoundedSemaphore(VERIFIERS)
        self.position_backends = {}

    def backend(self, position):
        lane = super().backend(position)
        with self.mutex:
            self.position_backends[position] = lane.backend
        return lane
