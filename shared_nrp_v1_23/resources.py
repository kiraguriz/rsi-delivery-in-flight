"""Reuse immutable v1 implementation; all mutable state is injected.

v1.8 (Claude, 2026-10-25): a Codex run may lease 2 GiB containers (Terminal-Bench 2 tasks declare at
least 2G). v1 fixed each run's container size by route (Codex 256 MB, Opus 2,048 MB) and acquire()
requires exactly that size. Now the approval may name the size, within each route's allowed sizes;
without it a run gets v1's size. Every pool rule stays v1's: fewer than 8 containers before a new
lease, at most 4 per route, at most 9,216 MB held in total.
"""
from shared_nrp_v1.resources import Resources as _V1Resources

ROUTE_MEMORY_MB = {'codex': (256, 2048), 'opus': (2048,)}   # first entry: v1's size, the default


def container_memory(route, requested=None):
    """The container size a run of this route registers with; refuses sizes the route may not use."""
    if route not in ROUTE_MEMORY_MB:
        raise ValueError('Unknown route')
    size = ROUTE_MEMORY_MB[route][0] if requested is None else requested
    if type(size) is not int or size not in ROUTE_MEMORY_MB[route]:
        raise ValueError('Container memory ' + repr(requested) + ' is not allowed for route ' + route)
    return size


class Resources(_V1Resources):
    def register(self, run_id, route, max_mb=None):
        size = container_memory(route, max_mb)
        with self._db() as db:
            db.execute('BEGIN IMMEDIATE')
            if db.execute('SELECT 1 FROM runs WHERE route=? AND active=1', (route,)).fetchone():
                raise RuntimeError('Route already registered')
            db.execute('INSERT INTO runs VALUES(?,?,?,1)', (run_id, route, size))
