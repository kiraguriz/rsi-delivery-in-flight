"""Cross-process container leases; no Docker actions and no automatic lease expiry."""
from __future__ import annotations
import json
import sqlite3
import time
import uuid
from contextlib import contextmanager
from pathlib import Path

class Resources:
    def __init__(self,path,session_id):
        self.path=Path(path);self.path.parent.mkdir(parents=True,exist_ok=True)
        self.session_id=session_id
        with self._db() as db:
            db.executescript('''CREATE TABLE IF NOT EXISTS meta(k TEXT PRIMARY KEY,v TEXT);
            CREATE TABLE IF NOT EXISTS runs(id TEXT PRIMARY KEY,route TEXT,max_mb INTEGER,active INTEGER);
            CREATE TABLE IF NOT EXISTS leases(id TEXT PRIMARY KEY,run_id TEXT,name TEXT UNIQUE,
            memory_mb INTEGER,cpu REAL,state TEXT,created REAL);''')
            row=db.execute('SELECT v FROM meta WHERE k="session"').fetchone()
            if row and row[0]!=session_id:raise RuntimeError('Resource session mismatch')
            db.execute('INSERT OR IGNORE INTO meta VALUES("session",?)',(session_id,))
        self.path.chmod(0o600)
    @contextmanager
    def _db(self):
        db=sqlite3.connect(self.path,timeout=30)
        db.execute('PRAGMA busy_timeout=30000');db.execute('PRAGMA synchronous=FULL')
        try:
            with db:yield db
        finally:db.close()
    def register(self,run_id,route):
        if route not in ('codex','opus'):raise ValueError('Unknown route')
        with self._db() as db:
            db.execute('BEGIN IMMEDIATE')
            if db.execute('SELECT 1 FROM runs WHERE route=? AND active=1',(route,)).fetchone():
                raise RuntimeError('Route already registered')
            db.execute('INSERT INTO runs VALUES(?,?,?,1)',(run_id,route,256 if route=='codex' else 2048))
    def acquire(self,run_id,container_name,memory_mb,cpu=1,timeout=3600):
        if not isinstance(container_name,str) or not container_name or len(container_name)>200:
            raise ValueError('Invalid container identity')
        if type(memory_mb) is not int or memory_mb<=0 or cpu!=1:raise ValueError('Invalid resource size')
        deadline=time.monotonic()+timeout
        while True:
            with self._db() as db:
                db.execute('BEGIN IMMEDIATE')
                run=db.execute('SELECT route,max_mb,active FROM runs WHERE id=?',(run_id,)).fetchone()
                if not run or not run[2] or memory_mb!=run[1]:raise RuntimeError('Unregistered run or altered container limit')
                if db.execute('SELECT 1 FROM leases WHERE name=? AND state="held"',(container_name,)).fetchone():
                    raise RuntimeError('Container identity already leased')
                count,mem=db.execute('SELECT COUNT(*),COALESCE(SUM(memory_mb),0) FROM leases WHERE state="held"').fetchone()
                own=db.execute('SELECT COUNT(*) FROM leases l JOIN runs r ON l.run_id=r.id WHERE l.state="held" AND r.route=?',(run[0],)).fetchone()[0]
                if count<8 and own<4 and mem+memory_mb<=9216:
                    lease=uuid.uuid4().hex
                    db.execute('INSERT INTO leases VALUES(?,?,?,?,?,?,?)',(lease,run_id,container_name,memory_mb,cpu,'held',time.time()))
                    return lease
            if time.monotonic()>=deadline:raise TimeoutError('Container capacity wait expired; no environment started')
            time.sleep(min(.05,max(0,deadline-time.monotonic())))
    def release(self,lease_id):
        with self._db() as db:
            db.execute('BEGIN IMMEDIATE')
            row=db.execute('SELECT state FROM leases WHERE id=?',(lease_id,)).fetchone()
            if not row or row[0]!='held':raise RuntimeError('Unknown/already released lease')
            # Delete identity constraint with finished row preserved under a unique historical name.
            db.execute('UPDATE leases SET state="released",name=name||"#"||id WHERE id=?',(lease_id,))
    def finish(self,run_id):
        with self._db() as db:
            db.execute('BEGIN IMMEDIATE')
            if db.execute('SELECT 1 FROM leases WHERE run_id=? AND state="held"',(run_id,)).fetchone():
                raise RuntimeError('Cannot finish while containers remain leased')
            db.execute('UPDATE runs SET active=0 WHERE id=?',(run_id,))
    def snapshot(self):
        with self._db() as db:
            db.row_factory=sqlite3.Row
            rows=[dict(x) for x in db.execute('SELECT l.*,r.route FROM leases l JOIN runs r ON l.run_id=r.id WHERE l.state="held"')]
            runs=[dict(x) for x in db.execute('SELECT * FROM runs WHERE active=1')]
            return {'session':self.session_id,'leases':rows,'runs':runs,'containers':len(rows),
                    'memory_mb':sum(r['memory_mb'] for r in rows),'container_cap':8,'task_memory_cap_mb':9216}
    def recognize(self,row):
        """Exact/predictable Docker Compose environment identity, backed by a held lease."""
        labels=row.get('Labels',{})
        if isinstance(labels,str):labels=dict(x.split('=',1) for x in labels.split(',') if '=' in x)
        name=row.get('Names',row.get('name','')).lstrip('/')
        for lease in self.snapshot()['leases']:
            n=lease['name']
            if name==n:return lease
            if n.endswith('__env') and labels.get('com.docker.compose.project')==n and name.startswith((n+'-',n+'_')):
                return lease
        return None
