"""Durable shared admission; no network, credentials, old ledger or VM access.

Each admitted request permanently consumes its run's *committed cap* budget,
even after known usage or proven-not-sent. Actual charge is a separate view.
Unknown dispatches permanently occupy their route slot, context and output cap.
Recovery is explicit and must be called once by the sole broker after acquiring
its process lock, never by arbitrary Ledger readers/connections.
"""
from __future__ import annotations

from contextlib import contextmanager, closing
import hashlib
import hmac
import json
import math
import os
import stat
from pathlib import Path
import sqlite3
import time

GLOBAL_SLOTS = 8
ROUTE_SLOTS = 4
CONTEXT_LIMIT = 367001
OUTPUT_LIMIT = 200000
WINDOW_SECONDS = 60
LIVE_PHASES = ('reserved', 'dispatched', 'unknown')


class LedgerError(RuntimeError): pass
class ReplayError(LedgerError): pass
class StateError(LedgerError): pass
class AdmissionError(LedgerError): pass


def _integer(value, name, *, positive=False):
    if type(value) is not int or value < (1 if positive else 0):
        raise ValueError(name + ' must be a ' + ('positive' if positive else 'nonnegative') + ' integer')
    return value


def _identity(value, name):
    if not isinstance(value, str) or not value or len(value) > 256 or '\x00' in value:
        raise ValueError('Invalid ' + name)
    return value


class Ledger:
    def __init__(self, path, *, clock=time.time):
        candidate = Path(path).expanduser().absolute()
        self.path = candidate.parent.resolve() / candidate.name
        self.clock = clock
        self.path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        parent = self.path.parent.stat()
        if parent.st_uid != os.getuid() or stat.S_IMODE(parent.st_mode) != 0o700:
            raise LedgerError('Ledger requires a dedicated owner-only 0700 directory')
        try:
            fd = os.open(self.path, os.O_CREAT | os.O_EXCL | os.O_RDWR | os.O_NOFOLLOW, 0o600)
        except FileExistsError:
            info = self.path.lstat()
            if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or stat.S_IMODE(info.st_mode) != 0o600:
                raise LedgerError('Ledger must be an owned regular 0600 file')
        else:
            os.close(fd)
        with closing(self._connect()) as conn:
            conn.execute('PRAGMA journal_mode=WAL')
            conn.executescript('''
CREATE TABLE IF NOT EXISTS runs (
 run_id TEXT PRIMARY KEY, route TEXT NOT NULL CHECK(route IN ('codex','opus')),
 state TEXT NOT NULL CHECK(state IN ('registered','active','finished','stopped')),
 max_requests INTEGER NOT NULL, max_input_tokens INTEGER NOT NULL, max_output_tokens INTEGER NOT NULL,
 input_cap INTEGER NOT NULL, output_cap INTEGER NOT NULL, nonce_sha256 TEXT,
 registered_at REAL NOT NULL, activated_at REAL, finished_at REAL, historical INTEGER NOT NULL DEFAULT 0);
CREATE UNIQUE INDEX IF NOT EXISTS one_active_route ON runs(route) WHERE state='active';
CREATE TABLE IF NOT EXISTS requests (
 sequence INTEGER PRIMARY KEY AUTOINCREMENT, request_id TEXT UNIQUE NOT NULL,
 run_id TEXT NOT NULL REFERENCES runs(run_id), route TEXT NOT NULL,
 phase TEXT NOT NULL CHECK(phase IN ('queued','reserved','dispatched','known','known_error','unknown','not_sent')),
 input_tokens INTEGER NOT NULL, output_cap INTEGER NOT NULL, body_sha256 TEXT,
 queued_at REAL NOT NULL, admitted_at REAL, dispatched_at REAL, finished_at REAL,
 prompt_tokens INTEGER, completion_tokens INTEGER, reason TEXT, receipt_json TEXT,
 usage_exceeded_reservation INTEGER NOT NULL DEFAULT 0, source_evidence_sha256 TEXT);
CREATE INDEX IF NOT EXISTS queued_route ON requests(route,phase,sequence);
CREATE INDEX IF NOT EXISTS live_run ON requests(run_id,phase);
CREATE TABLE IF NOT EXISTS metadata (key TEXT PRIMARY KEY, value REAL NOT NULL);
''')

    def _connect(self):
        conn = sqlite3.connect(str(self.path), timeout=30, isolation_level=None)
        conn.row_factory = sqlite3.Row
        conn.execute('PRAGMA foreign_keys=ON')
        conn.execute('PRAGMA busy_timeout=30000')
        conn.execute('PRAGMA synchronous=FULL')
        # SQLite inherits database permissions for WAL/SHM; additionally enforce
        # owner-only modes without changing the process-wide umask in threads.
        for suffix in ('', '-wal', '-shm'):
            side = Path(str(self.path) + suffix)
            try:
                info = side.lstat()
                if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid():
                    conn.close(); raise LedgerError('Unsafe ledger side file')
                # Never open/close an extra descriptor for SQLite DB/WAL/SHM:
                # closing it could release this process's POSIX SQLite locks.
                os.chmod(side, 0o600, follow_symlinks=False)
            except FileNotFoundError:
                continue  # Another closing connection can remove WAL/SHM.
        return conn

    @contextmanager
    def _tx(self):
        conn = self._connect()
        try:
            conn.execute('BEGIN IMMEDIATE')
            yield conn
            conn.commit()
        except BaseException:
            conn.rollback()
            raise
        finally:
            conn.close()

    def _now(self, conn):
        now = float(self.clock())
        if not math.isfinite(now):
            raise ValueError('Clock must be finite')
        row = conn.execute("SELECT value FROM metadata WHERE key='last_clock'").fetchone()
        now = max(now, row['value']) if row else now
        conn.execute("INSERT INTO metadata(key,value) VALUES('last_clock',?) ON CONFLICT(key) DO UPDATE SET value=excluded.value", (now,))
        return now

    @staticmethod
    def _run(conn, run_id):
        row = conn.execute('SELECT * FROM runs WHERE run_id=?', (run_id,)).fetchone()
        if row is None:
            raise StateError('Run identity is not allowlisted')
        return dict(row)

    @staticmethod
    def _request(conn, request_id, *, include_receipt=True):
        columns = '*' if include_receipt else ('sequence,request_id,run_id,route,phase,input_tokens,output_cap,body_sha256,'
                  'queued_at,admitted_at,dispatched_at,finished_at,prompt_tokens,completion_tokens,reason,'
                  'usage_exceeded_reservation,source_evidence_sha256')
        row = conn.execute('SELECT ' + columns + ' FROM requests WHERE request_id=?', (request_id,)).fetchone()
        if row is None:
            raise StateError('Unknown request ID')
        result = dict(row)
        if include_receipt:
            encoded = result.pop('receipt_json')
            result['receipt'] = json.loads(encoded) if encoded is not None else None
        return result

    def register_run(self, run_id, route, *, max_requests, max_input_tokens, max_output_tokens,
                     input_cap, output_cap, nonce_sha256=None, connection_nonce_hash=None):
        _identity(run_id, 'run ID')
        if route not in ('codex', 'opus'):
            raise ValueError('Route must be codex or opus')
        for name, value in [('max_requests',max_requests),('max_input_tokens',max_input_tokens),
                            ('max_output_tokens',max_output_tokens),('input_cap',input_cap),('output_cap',output_cap)]:
            _integer(value, name, positive=True)
        if input_cap + output_cap > CONTEXT_LIMIT or output_cap > OUTPUT_LIMIT:
            raise ValueError('Per-request cap cannot fit shared limits')
        if nonce_sha256 is not None and connection_nonce_hash is not None and nonce_sha256 != connection_nonce_hash:
            raise ValueError('Conflicting nonce hashes')
        nonce_sha256 = nonce_sha256 or connection_nonce_hash
        if nonce_sha256 is not None and (not isinstance(nonce_sha256,str) or len(nonce_sha256)!=64 or any(c not in '0123456789abcdef' for c in nonce_sha256)):
            raise ValueError('Nonce hash must be lowercase SHA256')
        with self._tx() as conn:
            if conn.execute('SELECT 1 FROM runs WHERE run_id=?',(run_id,)).fetchone():
                raise ReplayError('Run identities cannot be replaced')
            now = self._now(conn)
            conn.execute('INSERT INTO runs(run_id,route,state,max_requests,max_input_tokens,max_output_tokens,input_cap,output_cap,nonce_sha256,registered_at) VALUES(?,?,?,?,?,?,?,?,?,?)',
                         (run_id,route,'registered',max_requests,max_input_tokens,max_output_tokens,input_cap,output_cap,nonce_sha256,now))
            return self._run(conn,run_id)

    def authenticate_run(self, run_id, nonce):
        if not isinstance(nonce, str):
            return False
        conn = self._connect()
        try:
            row = conn.execute('SELECT nonce_sha256 FROM runs WHERE run_id=?',(run_id,)).fetchone()
            return bool(row and row['nonce_sha256'] and hmac.compare_digest(row['nonce_sha256'], hashlib.sha256(nonce.encode()).hexdigest()))
        finally:
            conn.close()

    def activate_run(self, run_id):
        with self._tx() as conn:
            run = self._run(conn,run_id)
            if run['state'] != 'registered':
                raise StateError('Only a registered run can activate once')
            if conn.execute("SELECT 1 FROM runs WHERE route=? AND state='active'",(run['route'],)).fetchone():
                raise StateError('Route already has an active run')
            conn.execute("UPDATE runs SET state='active',activated_at=? WHERE run_id=?",(self._now(conn),run_id))
            return self._run(conn,run_id)

    def enqueue(self, run_id, request_id, input_tokens, output_cap, *, body_sha256=None):
        _identity(request_id,'request ID')
        _integer(input_tokens,'input_tokens')
        _integer(output_cap,'output_cap',positive=True)
        if body_sha256 is not None and (not isinstance(body_sha256,str) or len(body_sha256)!=64 or any(c not in '0123456789abcdef' for c in body_sha256)):
            raise ValueError('Body hash must be lowercase SHA256')
        with self._tx() as conn:
            if conn.execute('SELECT 1 FROM requests WHERE request_id=?',(request_id,)).fetchone():
                raise ReplayError('Request ID already accepted; never resubmit')
            run = self._run(conn,run_id)
            if run['state'] != 'active':
                raise StateError('Run is not active')
            if input_tokens > run['input_cap'] or output_cap > run['output_cap']:
                raise AdmissionError('Request exceeds registered per-request caps')
            conn.execute('INSERT INTO requests(request_id,run_id,route,phase,input_tokens,output_cap,body_sha256,queued_at) VALUES(?,?,?,?,?,?,?,?)',
                         (request_id,run_id,run['route'],'queued',input_tokens,output_cap,body_sha256,self._now(conn)))
            return self._request(conn,request_id)

    @staticmethod
    def _committed(conn,run_id):
        row = conn.execute('SELECT COUNT(*) AS requests,COALESCE(SUM(MAX(input_tokens,COALESCE(prompt_tokens,0))),0) AS input_tokens,COALESCE(SUM(MAX(output_cap,COALESCE(completion_tokens,0))),0) AS output_tokens FROM requests WHERE run_id=? AND admitted_at IS NOT NULL',(run_id,)).fetchone()
        return dict(row)

    @staticmethod
    def _resources(conn,now):
        live = conn.execute("SELECT route,input_tokens,output_cap FROM requests WHERE phase IN ('reserved','dispatched','unknown')").fetchall()
        routes = {route:sum(r['route']==route for r in live) for route in ('codex','opus')}
        window = conn.execute("SELECT COALESCE(SUM(completion_tokens),0) FROM requests WHERE phase='known' AND finished_at>?",(now-WINDOW_SECONDS,)).fetchone()[0]
        return {'slots':len(live),'routes':routes,'context_tokens':sum(r['input_tokens']+r['output_cap'] for r in live),
                'output_reserved':sum(r['output_cap'] for r in live),'output_actual_window':window,
                'output_window_total':window+sum(r['output_cap'] for r in live)}

    def admit(self,request_id):
        with self._tx() as conn:
            now = self._now(conn)
            row = self._request(conn,request_id)
            if row['phase'] == 'reserved':
                return {'admitted':True,'phase':'reserved','reason':None,'request':row,'now':now}
            if row['phase'] != 'queued':
                raise StateError('Only queued requests may be admitted')
            run = self._run(conn,row['run_id'])
            reason = None
            if run['state'] != 'active':reason='run_not_active'
            first = conn.execute("SELECT request_id FROM requests WHERE route=? AND phase='queued' ORDER BY sequence LIMIT 1",(row['route'],)).fetchone()
            if reason is None and first['request_id'] != request_id:reason='route_fifo'
            budget = self._committed(conn,row['run_id'])
            if reason is None and (budget['requests']+1>run['max_requests'] or budget['input_tokens']+row['input_tokens']>run['max_input_tokens'] or budget['output_tokens']+row['output_cap']>run['max_output_tokens']):reason='run_budget'
            resources = self._resources(conn,now)
            if reason is None and resources['routes'][row['route']]>=ROUTE_SLOTS:reason='route_slots'
            if reason is None and resources['slots']>=GLOBAL_SLOTS:reason='global_slots'
            if reason is None and resources['context_tokens']+row['input_tokens']+row['output_cap']>CONTEXT_LIMIT:reason='context_limit'
            if reason is None and resources['output_window_total']+row['output_cap']>OUTPUT_LIMIT:reason='output_limit'
            if reason is not None:return {'admitted':False,'phase':'queued','reason':reason,'now':now}
            conn.execute("UPDATE requests SET phase='reserved',admitted_at=? WHERE request_id=?",(now,request_id))
            return {'admitted':True,'phase':'reserved','reason':None,'request':self._request(conn,request_id),'now':now}

    def mark_dispatched(self,request_id):
        with self._tx() as conn:
            row=self._request(conn,request_id)
            if row['phase']!='reserved':raise StateError('Dispatch requires a unique durable reservation')
            if self._run(conn,row['run_id'])['state']!='active':raise StateError('Run is no longer active')
            conn.execute("UPDATE requests SET phase='dispatched',dispatched_at=? WHERE request_id=?",(self._now(conn),request_id))
            return self._request(conn,request_id)

    def settle_known(self,request_id,prompt_tokens,completion_tokens,*,receipt=None):
        _integer(prompt_tokens,'prompt_tokens');_integer(completion_tokens,'completion_tokens')
        encoded=json.dumps(receipt,ensure_ascii=False,allow_nan=False) if receipt is not None else None
        with self._tx() as conn:
            row=self._request(conn,request_id)
            if row['phase']!='dispatched':raise StateError('Known usage requires an unresolved dispatch')
            exceeded=prompt_tokens>row['input_tokens'] or completion_tokens>row['output_cap']
            conn.execute("UPDATE requests SET phase='known',finished_at=?,prompt_tokens=?,completion_tokens=?,receipt_json=?,usage_exceeded_reservation=? WHERE request_id=?",
                         (self._now(conn),prompt_tokens,completion_tokens,encoded,int(exceeded),request_id))
            return self._request(conn,request_id)

    def mark_unknown(self,request_id,reason='dispatch outcome unknown',*,receipt=None):
        with self._tx() as conn:
            row=self._request(conn,request_id)
            if row['phase']!='dispatched':raise StateError('Unknown outcome requires dispatched request')
            conn.execute("UPDATE requests SET phase='unknown',reason=?,finished_at=?,receipt_json=? WHERE request_id=?",(str(reason),self._now(conn),json.dumps(receipt,ensure_ascii=False,allow_nan=False) if receipt is not None else None,request_id))
            return self._request(conn,request_id)

    def mark_not_sent(self,request_id,reason='proven not sent',*,receipt=None):
        with self._tx() as conn:
            row=self._request(conn,request_id)
            if row['phase'] not in ('reserved','dispatched'):raise StateError('Cannot release this request')
            conn.execute("UPDATE requests SET phase='not_sent',reason=?,finished_at=?,receipt_json=? WHERE request_id=?",(str(reason),self._now(conn),json.dumps(receipt,ensure_ascii=False,allow_nan=False) if receipt is not None else None,request_id))
            return self._request(conn,request_id)

    def settle_rejected(self,request_id,reason,receipt=None):
        """A confirmed rejected dispatch: release execution, retain unknown cost cap."""
        encoded=json.dumps(receipt,ensure_ascii=False,allow_nan=False) if receipt is not None else None
        with self._tx() as conn:
            if self._request(conn,request_id)['phase']!='dispatched':
                raise StateError('Rejection requires dispatched request')
            conn.execute("UPDATE requests SET phase='known_error',reason=?,finished_at=?,receipt_json=? WHERE request_id=?",
                         (str(reason),self._now(conn),encoded,request_id))
            return self._request(conn,request_id)

    def import_external_unknown(self,request_id,route,input_tokens,output_cap,source_evidence_sha256):
        """Import immutable legacy unknown metadata; never touch an old ledger."""
        _identity(request_id,'request ID')
        _integer(input_tokens,'input_tokens');_integer(output_cap,'output_cap',positive=True)
        if route not in ('codex','opus'):raise ValueError('Invalid route')
        if not isinstance(source_evidence_sha256,str) or len(source_evidence_sha256)!=64 or any(c not in '0123456789abcdef' for c in source_evidence_sha256):
            raise ValueError('Evidence hash must be lowercase SHA256')
        with self._tx() as conn:
            now=self._now(conn)
            existing=conn.execute('SELECT * FROM requests WHERE request_id=?',(request_id,)).fetchone()
            if existing:
                run=self._run(conn,existing['run_id'])
                if run['historical'] and existing['phase']=='unknown' and (existing['route'],existing['input_tokens'],existing['output_cap'],existing['source_evidence_sha256'])==(route,input_tokens,output_cap,source_evidence_sha256):
                    return self._request(conn,request_id)
                raise ReplayError('Conflicting external unknown identity/evidence')
            run_id='historical:'+route+':'+source_evidence_sha256
            conn.execute("INSERT OR IGNORE INTO runs(run_id,route,state,max_requests,max_input_tokens,max_output_tokens,input_cap,output_cap,registered_at,finished_at,historical) VALUES(?,?,?,?,?,?,?,?,?,?,1)",
                         (run_id,route,'stopped',0,0,0,0,0,now,now))
            conn.execute("INSERT INTO requests(request_id,run_id,route,phase,input_tokens,output_cap,queued_at,admitted_at,dispatched_at,finished_at,reason,source_evidence_sha256) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
                         (request_id,run_id,route,'unknown',input_tokens,output_cap,now,now,now,now,'imported_external_unknown',source_evidence_sha256))
            return self._request(conn,request_id)

    def cancel_queued(self,request_id,reason='queued request cancelled'):
        with self._tx() as conn:
            if self._request(conn,request_id)['phase']!='queued':raise StateError('Only queued requests may cancel')
            conn.execute("UPDATE requests SET phase='not_sent',reason=?,finished_at=? WHERE request_id=?",(str(reason),self._now(conn),request_id))
            return self._request(conn,request_id)

    def recover(self):
        with self._tx() as conn:
            now=self._now(conn)
            dispatched=conn.execute("SELECT request_id FROM requests WHERE phase='dispatched'").fetchall()
            reserved=conn.execute("SELECT request_id FROM requests WHERE phase IN ('reserved','queued')").fetchall()
            conn.execute("UPDATE requests SET phase='unknown',reason='broker_crash_after_dispatch',finished_at=? WHERE phase='dispatched'",(now,))
            conn.execute("UPDATE requests SET phase='not_sent',reason='broker_crash_before_dispatch',finished_at=? WHERE phase IN ('reserved','queued')",(now,))
            return {'unknown':[r[0] for r in dispatched],'not_sent':[r[0] for r in reserved],'now':now}

    def finish_run(self,run_id):
        with self._tx() as conn:
            run=self._run(conn,run_id)
            if run['state'] in ('finished','stopped'):return run
            if conn.execute("SELECT 1 FROM requests WHERE run_id=? AND phase IN ('reserved','dispatched')",(run_id,)).fetchone():
                raise StateError('Run still owns unresolved live reservations')
            now=self._now(conn)
            conn.execute("UPDATE requests SET phase='not_sent',reason='run_finished_before_admission',finished_at=? WHERE run_id=? AND phase='queued'",(now,run_id))
            unknown=conn.execute("SELECT 1 FROM requests WHERE run_id=? AND phase='unknown'",(run_id,)).fetchone()
            conn.execute('UPDATE runs SET state=?,finished_at=? WHERE run_id=?',('stopped' if unknown else 'finished',now,run_id))
            return self._run(conn,run_id)

    def request(self,request_id):
        conn=self._connect()
        try:
            if not conn.execute('SELECT 1 FROM requests WHERE request_id=?',(request_id,)).fetchone():return None
            return self._request(conn,request_id)
        finally:conn.close()

    def snapshot(self):
        with self._tx() as conn:
            now=self._now(conn)
            runs=[dict(r) for r in conn.execute('SELECT * FROM runs ORDER BY registered_at,run_id')]
            requests=[self._request(conn,r[0],include_receipt=False) for r in conn.execute('SELECT request_id FROM requests ORDER BY sequence').fetchall()]
            for row in runs:
                row.pop('nonce_sha256',None)
                row['committed']=self._committed(conn,row['run_id'])
                own=[r for r in requests if r['run_id']==row['run_id']]
                row['charged_input_tokens']=sum(r['prompt_tokens'] if r['phase']=='known' else r['input_tokens'] if r['phase'] in ('unknown','known_error') else 0 for r in own)
                row['charged_output_tokens']=sum(r['completion_tokens'] if r['phase']=='known' else r['output_cap'] if r['phase'] in ('unknown','known_error') else 0 for r in own)
                row['unsettled_input_reservation']=sum(r['input_tokens'] for r in own if r['phase'] in ('reserved','dispatched'))
                row['unsettled_output_reservation']=sum(r['output_cap'] for r in own if r['phase'] in ('reserved','dispatched'))
            historical=[r for r in requests if r['source_evidence_sha256'] and r['phase']=='unknown']
            historical_summary={'count':len(historical),'input_tokens':sum(r['input_tokens'] for r in historical),
                                'output_tokens':sum(r['output_cap'] for r in historical),
                                'charged_tokens':sum(r['input_tokens']+r['output_cap'] for r in historical),
                                'by_route':{route:sum(r['route']==route for r in historical) for route in ('codex','opus')}}
            return {'now':now,'limits':{'global_slots':GLOBAL_SLOTS,'route_slots':ROUTE_SLOTS,'context_tokens':CONTEXT_LIMIT,'output_window_tokens':OUTPUT_LIMIT,'window_seconds':WINDOW_SECONDS},
                    'resources':self._resources(conn,now),'runs':runs,'requests':requests,'historical_unknown':historical_summary}


SQLiteLedger = Ledger
