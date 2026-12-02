"""Six real leases, five Actor slots, one reserved read-only Verifier slot."""
import contextlib
import contextvars
import math
import time
import uuid

from shared_nrp_v1.resources import Resources as BaseResources
from shared_nrp_v1_49.pressure import cached_guard

CAP = 6
ACTORS = 5
VERIFIERS = 1
MEMORY_MB = 2048
RESERVATION_MB = CAP * MEMORY_MB
_ROLE = contextvars.ContextVar('hybrid_container_role', default=None)


@contextlib.contextmanager
def resource_role(role):
    if role not in ('actor', 'verifier'):
        raise ValueError('Explicit Actor/Verifier resource role required')
    token = _ROLE.set(role)
    try:
        yield
    finally:
        _ROLE.reset(token)


class Resources(BaseResources):
    def __init__(self, path, session_id, *, pressure_guard=None):
        super().__init__(path, session_id)
        self.pressure_guard = pressure_guard or (lambda: cached_guard(self.path.parent / 'PRESSURE.json', session_id))
        with self._db() as db:
            db.execute('CREATE TABLE IF NOT EXISTS hybrid_roles(lease_id TEXT PRIMARY KEY, role TEXT NOT NULL)')

    def register(self, run_id, route):
        if route != 'opus':
            raise ValueError('This successor owns one exclusive Opus session')
        with self._db() as db:
            db.execute('BEGIN IMMEDIATE')
            if db.execute('SELECT 1 FROM runs WHERE active=1').fetchone():
                raise RuntimeError('An active run already owns this resource session')
            db.execute('INSERT INTO runs VALUES(?,?,?,1)', (run_id, route, MEMORY_MB))

    def acquire(self, run_id, container_name, memory_mb, cpu=1, timeout=3600, *, role=None):
        role = role or _ROLE.get()
        if (role not in ('actor', 'verifier') or type(memory_mb) is not int or memory_mb != MEMORY_MB
                or cpu != 1 or not container_name or len(container_name) > 200
                or type(timeout) not in (int, float) or not math.isfinite(timeout) or timeout < 0):
            raise ValueError('Exact two GiB/one CPU and explicit bounded role admission required')
        deadline = time.monotonic() + timeout
        while True:
            self.pressure_guard()
            with self._db() as db:
                db.execute('BEGIN IMMEDIATE')
                run = db.execute('SELECT route,max_mb,active FROM runs WHERE id=?', (run_id,)).fetchone()
                if run != ('opus', MEMORY_MB, 1):
                    raise RuntimeError('Resource identity/limits changed')
                if db.execute("SELECT 1 FROM leases WHERE name=? AND state='held'", (container_name,)).fetchone():
                    raise RuntimeError('Container already leased')
                count, memory = db.execute("SELECT COUNT(*),COALESCE(SUM(memory_mb),0) FROM leases WHERE state='held'").fetchone()
                own = db.execute("SELECT COUNT(*) FROM leases l JOIN hybrid_roles r ON l.id=r.lease_id "
                                 "WHERE l.state='held' AND r.role=?", (role,)).fetchone()[0]
                if count < CAP and memory + memory_mb <= RESERVATION_MB and own < (ACTORS if role == 'actor' else VERIFIERS):
                    lease = uuid.uuid4().hex
                    db.execute('INSERT INTO leases VALUES(?,?,?,?,?,?,?)',
                               (lease, run_id, container_name, memory_mb, cpu, 'held', time.time()))
                    db.execute('INSERT INTO hybrid_roles VALUES(?,?)', (lease, role))
                    return lease
            if time.monotonic() >= deadline:
                raise TimeoutError('Six-container/role capacity occupied; no container started')
            time.sleep(min(.02, max(0, deadline-time.monotonic())))

    def snapshot(self):
        s = super().snapshot()
        with self._db() as db:
            roles = dict(db.execute('SELECT lease_id,role FROM hybrid_roles'))
        for row in s['leases']:
            row['role'] = roles[row['id']]
        s.update(container_cap=CAP, task_memory_cap_mb=RESERVATION_MB,
                 role_caps={'actor': ACTORS, 'verifier': VERIFIERS},
                 vm_cpu=6, vm_memory_gib=10, memory_overcommit=True)
        return s
