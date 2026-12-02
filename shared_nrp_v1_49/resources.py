"""Exclusive Opus six-guest leases; role/flow limits are serialized in SQLite."""
import math
import time
import uuid
from contextlib import contextmanager
from contextvars import ContextVar
from shared_nrp_v1.resources import Resources as _Base
from .pressure import cached_guard

ROUTE_MEMORY_MB = {'opus': (2048,)}
GLOBAL_CONTAINER_CAP = ROUTE_CONTAINER_CAP = 6
TASK_MEMORY_CAP_MB = 12288
_SCOPE = ContextVar('core43_resource_scope', default=(None, None))

@contextmanager
def resource_scope(role, flow=None):
    token = _SCOPE.set((role, flow))
    try:
        yield
    finally:
        _SCOPE.reset(token)

def container_memory(route, requested=None):
    if route != 'opus' or (requested is not None and (type(requested) is not int or requested != 2048)):
        raise ValueError('core43 permits only Opus 2048 MiB guests')
    return 2048

class Resources(_Base):
    def __init__(self, path, session_id):
        super().__init__(path, session_id)
        with self._db() as db:
            db.execute('CREATE TABLE IF NOT EXISTS lease_roles(lease_id TEXT PRIMARY KEY, role TEXT NOT NULL, flow TEXT)')
        self.pressure_path = self.path.parent / 'PRESSURE.json'

    def guard(self, timeout=120):
        return cached_guard(self.pressure_path, self.session_id, timeout=timeout)

    def register(self, run_id, route, max_mb=None):
        size = container_memory(route, max_mb)
        with self._db() as db:
            db.execute('BEGIN IMMEDIATE')
            if db.execute('SELECT 1 FROM runs WHERE active=1').fetchone():
                raise RuntimeError('core43 is exclusive: one active Opus run')
            db.execute('INSERT INTO runs VALUES(?,?,?,1)', (run_id, route, size))

    def acquire(self, run_id, container_name, memory_mb, cpu=1, timeout=3600, *, role=None, flow=None):
        scoped_role, scoped_flow = _SCOPE.get()
        role = scoped_role if role is None else role
        flow = scoped_flow if flow is None else flow
        if role not in ('actor', 'writer', 'verifier'):
            raise ValueError('Explicit actor/writer/verifier role required')
        if role == 'actor' and (not isinstance(flow, str) or not flow.strip() or len(flow) > 128):
            raise ValueError('Actor requires a concrete flow identity')
        if role != 'actor': flow = None
        if not isinstance(container_name, str) or not container_name or len(container_name)>200:
            raise ValueError('Invalid container identity')
        if (type(memory_mb) is not int or memory_mb != 2048 or type(cpu) not in (int,float) or cpu != 1
                or type(timeout) not in (int,float) or not math.isfinite(timeout) or timeout < 0):
            raise ValueError('Exact 2048 MiB / one CPU and bounded wait required')
        deadline = time.monotonic()+timeout
        while True:
            self.guard(timeout=max(0, min(120, deadline-time.monotonic())))
            with self._db() as db:
                db.execute('BEGIN IMMEDIATE')
                run=db.execute('SELECT route,max_mb,active FROM runs WHERE id=?',(run_id,)).fetchone()
                if not run or run != ('opus',2048,1):
                    raise RuntimeError('Unregistered run or altered container limit')
                if db.execute('SELECT 1 FROM leases WHERE name=? AND state="held"',(container_name,)).fetchone():
                    raise RuntimeError('Container identity already leased')
                count,memory=db.execute('SELECT COUNT(*),COALESCE(SUM(memory_mb),0) FROM leases WHERE state="held"').fetchone()
                same=db.execute('SELECT COUNT(*) FROM leases l JOIN lease_roles r ON r.lease_id=l.id '
                                'WHERE l.state="held" AND r.role=?',(role,)).fetchone()[0]
                per_flow=db.execute('SELECT COUNT(*) FROM leases l JOIN lease_roles r ON r.lease_id=l.id '
                                   'WHERE l.state="held" AND r.role="actor" AND r.flow=?',(flow,)).fetchone()[0]
                if count < 6 and memory+memory_mb<=12288 and same < (4 if role=='actor' else 1) and (role!='actor' or per_flow<2):
                    lease=uuid.uuid4().hex
                    db.execute('INSERT INTO leases VALUES(?,?,?,?,?,?,?)',(lease,run_id,container_name,memory_mb,cpu,'held',time.time()))
                    db.execute('INSERT INTO lease_roles VALUES(?,?,?)',(lease,role,flow))
                    return lease
            if time.monotonic()>=deadline:
                raise TimeoutError('Container capacity wait expired; no environment started')
            time.sleep(min(.05,max(0,deadline-time.monotonic())))

    def snapshot(self):
        result=super().snapshot()
        with self._db() as db:
            roles={x[0]:(x[1],x[2]) for x in db.execute('SELECT * FROM lease_roles')}
        for row in result['leases']:
            row['role'],row['flow']=roles.get(row['id'],(None,None))
        result.update(container_cap=6,task_memory_cap_mb=12288,role_caps={'actor':4,'writer':1,'verifier':1},actor_per_flow_cap=2,
                      vm_cpu=6,vm_memory_gib=10,exclusive_route='opus')
        return result
