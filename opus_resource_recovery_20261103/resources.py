"""This paired Git run reserves 6 GiB guests plus 2 GiB OS in an 8 GiB VM."""
import math
import time
import uuid
from opus_transfer_hybrid_20261102.resources import Resources as ParentResources, _ROLE

VM_GIB = 8
ACTORS = 2
VERIFIERS = 1
CAP = ACTORS+VERIFIERS
MEMORY_MB = 2048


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
                count, memory = db.execute("SELECT COUNT(*),COALESCE(SUM(memory_mb),0) FROM leases WHERE state='held'").fetchone()
                own = db.execute("SELECT COUNT(*) FROM leases l JOIN hybrid_roles r ON l.id=r.lease_id WHERE l.state='held' AND r.role=?", (role,)).fetchone()[0]
                if count < CAP and memory+memory_mb <= CAP*MEMORY_MB and own < (ACTORS if role == 'actor' else VERIFIERS):
                    lease = uuid.uuid4().hex
                    db.execute('INSERT INTO leases VALUES(?,?,?,?,?,?,?)', (lease,run_id,container_name,memory_mb,cpu,'held',time.time()))
                    db.execute('INSERT INTO hybrid_roles VALUES(?,?)', (lease,role))
                    return lease
            if time.monotonic() >= deadline:
                raise TimeoutError('Paired-run reserved capacity occupied; no guest started')
            time.sleep(min(.02,max(0,deadline-time.monotonic())))

    def snapshot(self):
        state = super().snapshot()
        state.update(container_cap=CAP, configured_container_cap=6, task_memory_cap_mb=CAP*MEMORY_MB,
            role_caps={'actor':ACTORS,'verifier':VERIFIERS}, vm_memory_gib=VM_GIB,
            system_memory_reserved_mb=2048, memory_overcommit=False)
        return state
