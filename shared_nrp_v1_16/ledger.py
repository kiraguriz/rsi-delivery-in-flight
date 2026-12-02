"""One explicit gate01 resource retirement; v1 request/cost rows remain immutable.

This is a human resource-risk decision, not proof of remote termination. There
is no TTL, automatic retirement, client RPC, or generic unknown-release API.

v1.13 (Claude, 2026-10-26; the user, via Codex: no cumulative reply/request/token or per-task/run time
stops in normal solving): a run may be registered with budget_mode 'unbounded'. Its max_requests,
max_input_tokens and max_output_tokens are NULL, not a large number, and admission never checks them.
Per-request caps, route and global slots, context and output-window limits, authentication and the
replay ban are unchanged. The v1 runs table declares those columns NOT NULL, so it is rebuilt once:
every existing row is copied unchanged and marked 'bounded'.
"""
from __future__ import annotations

from contextlib import closing
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import stat

from shared_nrp_v1.ledger import (Ledger as BaseLedger, LedgerError, ReplayError, StateError,
                                  AdmissionError, _identity, _integer, ROUTE_SLOTS, GLOBAL_SLOTS,
                                  CONTEXT_LIMIT, OUTPUT_LIMIT)

ELIGIBLE_REQUESTS = {
    'legacy-opus-gate1:t01-g01-none-r3:actor:25': ('opus', 12799, 8192),
    'legacy-opus-gate1:t01-g01-none-r2:actor:24': ('opus', 12698, 8192),
}
ACKNOWLEDGEMENTS = ('remote_end_unproven', 'outcome_stays_unknown', 'cost_retained', 'replay_forbidden')
BUDGET_MODES = ('bounded', 'unbounded')
# The v1 runs columns, in their original order.
RUN_COLUMNS = ('run_id,route,state,max_requests,max_input_tokens,max_output_tokens,input_cap,output_cap,'
               'nonce_sha256,registered_at,activated_at,finished_at,historical')
RUNS_V1_13 = """CREATE TABLE runs_v1_13 (
 run_id TEXT PRIMARY KEY, route TEXT NOT NULL CHECK(route IN ('codex','opus')),
 state TEXT NOT NULL CHECK(state IN ('registered','active','finished','stopped')),
 max_requests INTEGER, max_input_tokens INTEGER, max_output_tokens INTEGER,
 input_cap INTEGER NOT NULL, output_cap INTEGER NOT NULL, nonce_sha256 TEXT,
 registered_at REAL NOT NULL, activated_at REAL, finished_at REAL, historical INTEGER NOT NULL DEFAULT 0,
 budget_mode TEXT NOT NULL DEFAULT 'bounded' CHECK(budget_mode IN ('bounded','unbounded')),
 CHECK(CASE budget_mode WHEN 'bounded'
       THEN max_requests IS NOT NULL AND max_input_tokens IS NOT NULL AND max_output_tokens IS NOT NULL
       ELSE max_requests IS NULL AND max_input_tokens IS NULL AND max_output_tokens IS NULL END))"""


def canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'), allow_nan=False)


def decision_hash(decision):
    return hashlib.sha256(canonical(decision).encode('utf-8')).hexdigest()


def _file_hash(path):
    result = hashlib.sha256()
    with Path(path).open('rb') as stream:
        while block := stream.read(1024 * 1024):
            result.update(block)
    return result.hexdigest()


def _private_parent(path):
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    info = path.parent.stat()
    if info.st_uid != os.getuid() or stat.S_IMODE(info.st_mode) != 0o700:
        raise LedgerError('A dedicated owned 0700 destination directory is required')

def quiescent_sidecars(source):
    """An empty stale WAL has no frames; preserve it and SHM without opening RW."""
    result={}
    for suffix in ('-wal','-shm','-journal'):
        path=Path(str(source)+suffix)
        if not path.exists() and not path.is_symlink():continue
        if path.is_symlink() or not path.is_file():raise LedgerError('Unsafe source side file')
        if suffix=='-journal' or (suffix=='-wal' and path.stat().st_size):
            raise LedgerError('Source has an active/nonempty journal; preserve and reconcile it')
        result[suffix]=_file_hash(path)
    return result


def backup_database(source_path, destination_path):
    """SQLite snapshot from an immutable/read-only source into a brand-new DB.

    Source must be quiescent and checkpointed: any nonempty WAL/journal is
    refused. Empty stale WAL/SHM is retained byte-for-byte and never opened RW.
    The caller records original-file hashes separately; this function never
    constructs BaseLedger on the source and never opens it read/write.
    """
    source = Path(source_path).expanduser().absolute()
    destination = Path(destination_path).expanduser().absolute()
    if source.is_symlink() or not source.is_file():
        raise LedgerError('Source must be a regular existing database')
    source = source.resolve()
    destination = destination.parent.resolve() / destination.name
    if source == destination or destination.exists() or destination.is_symlink():
        raise FileExistsError('Migration requires a different, completely new destination')
    sidecars_before=quiescent_sidecars(source)
    source_before = _file_hash(source)
    _private_parent(destination)
    fd = os.open(destination, os.O_CREAT | os.O_EXCL | os.O_RDWR | os.O_NOFOLLOW, 0o600)
    os.close(fd)
    try:
        # immutable=1 prohibits journal/SHM writes as well as database writes.
        uri = source.as_uri() + '?mode=ro&immutable=1'
        with closing(sqlite3.connect(uri, uri=True)) as old, closing(sqlite3.connect(destination)) as new:
            new.execute('PRAGMA synchronous=FULL')
            old.backup(new)
            if new.execute('PRAGMA integrity_check').fetchone()[0] != 'ok':
                raise LedgerError('Backup integrity check failed')
        if source_before != _file_hash(source) or sidecars_before!=quiescent_sidecars(source):
            raise LedgerError('Source changed or acquired active side files during backup; do not activate this copy')
        os.chmod(destination, 0o600)
        with destination.open('rb') as stream:
            os.fsync(stream.fileno())
        return {'source': str(source), 'destination': str(destination),
                'source_open_mode': 'readonly_immutable', 'source_sha256_unchanged': source_before,
                'source_sidecar_hashes_unchanged':sidecars_before,
                'backup_verified': True}
    except BaseException:
        # A partial destination is retained for review; never retry over it.
        raise


class Ledger(BaseLedger):
    def __init__(self, path, **kwargs):
        super().__init__(path, **kwargs)
        with self._tx() as conn:
            conn.execute('''CREATE TABLE IF NOT EXISTS resource_retirement_decisions (
 decision_id TEXT PRIMARY KEY, decision_sha256 TEXT UNIQUE NOT NULL,
 decision_json TEXT NOT NULL, recorded_at REAL NOT NULL)''')
            conn.execute('''CREATE TABLE IF NOT EXISTS resource_retired_requests (
 request_id TEXT PRIMARY KEY REFERENCES requests(request_id),
 decision_id TEXT NOT NULL REFERENCES resource_retirement_decisions(decision_id),
 original_metadata_json TEXT NOT NULL, retired_at REAL NOT NULL)''')
            conn.execute('''CREATE TABLE IF NOT EXISTS coordinator_stops (
 run_id TEXT PRIMARY KEY REFERENCES runs(run_id),reason TEXT NOT NULL,recorded_at REAL NOT NULL)''')
        self._allow_unbounded_runs()

    def _allow_unbounded_runs(self):
        """v1.13: rebuild the NOT NULL budget runs table once; every row is copied unchanged as 'bounded'."""
        conn=self._connect()
        try:
            conn.execute('PRAGMA foreign_keys=OFF')   # dropping runs must not check the rows that reference it
            conn.execute('BEGIN IMMEDIATE')
            try:
                if not any(row['name']=='budget_mode' for row in conn.execute('PRAGMA table_info(runs)')):
                    before=[tuple(r) for r in conn.execute('SELECT '+RUN_COLUMNS+' FROM runs ORDER BY run_id')]
                    conn.execute(RUNS_V1_13)
                    conn.execute('INSERT INTO runs_v1_13('+RUN_COLUMNS+') SELECT '+RUN_COLUMNS+' FROM runs')
                    conn.execute('DROP TABLE runs')
                    conn.execute('ALTER TABLE runs_v1_13 RENAME TO runs')
                    conn.execute("CREATE UNIQUE INDEX one_active_route ON runs(route) WHERE state='active'")
                    after=[tuple(r) for r in conn.execute('SELECT '+RUN_COLUMNS+' FROM runs ORDER BY run_id')]
                    if before!=after or conn.execute('PRAGMA foreign_key_check').fetchall():
                        raise LedgerError('Runs table rebuild changed a row or a reference')
                conn.execute('COMMIT')
            except BaseException:
                conn.execute('ROLLBACK')
                raise
        finally:
            conn.close()

    def register_run(self,run_id,route,*,max_requests,max_input_tokens,max_output_tokens,input_cap,output_cap,
                     nonce_sha256=None,connection_nonce_hash=None,budget_mode='bounded'):
        """v1.13: 'unbounded' records no cumulative request/token budget (all three None); 'bounded' is v1's."""
        if budget_mode=='bounded':
            return super().register_run(run_id,route,max_requests=max_requests,max_input_tokens=max_input_tokens,
                max_output_tokens=max_output_tokens,input_cap=input_cap,output_cap=output_cap,
                nonce_sha256=nonce_sha256,connection_nonce_hash=connection_nonce_hash)
        if budget_mode!='unbounded':raise ValueError('budget_mode must be bounded or unbounded')
        if (max_requests,max_input_tokens,max_output_tokens)!=(None,None,None):
            raise ValueError('An unbounded run has no cumulative request or token budget')
        _identity(run_id,'run ID')
        if route not in ('codex','opus'):raise ValueError('Route must be codex or opus')
        _integer(input_cap,'input_cap',positive=True);_integer(output_cap,'output_cap',positive=True)
        if input_cap+output_cap>CONTEXT_LIMIT or output_cap>OUTPUT_LIMIT:raise ValueError('Per-request cap cannot fit shared limits')
        if nonce_sha256 is not None and connection_nonce_hash is not None and nonce_sha256!=connection_nonce_hash:
            raise ValueError('Conflicting nonce hashes')
        nonce_sha256=nonce_sha256 or connection_nonce_hash
        if nonce_sha256 is not None and (not isinstance(nonce_sha256,str) or len(nonce_sha256)!=64 or any(c not in '0123456789abcdef' for c in nonce_sha256)):
            raise ValueError('Nonce hash must be lowercase SHA256')
        with self._tx() as conn:
            if conn.execute('SELECT 1 FROM runs WHERE run_id=?',(run_id,)).fetchone():
                raise ReplayError('Run identities cannot be replaced')
            conn.execute('INSERT INTO runs(run_id,route,state,input_cap,output_cap,nonce_sha256,registered_at,budget_mode) VALUES(?,?,?,?,?,?,?,?)',
                         (run_id,route,'registered',input_cap,output_cap,nonce_sha256,self._now(conn),'unbounded'))
            return self._run(conn,run_id)

    def stop_admission(self,run_id,reason):
        """Durable stop for new/queued work only; issued requests still settle."""
        with self._tx() as conn:
            self._run(conn,run_id)
            conn.execute('INSERT OR IGNORE INTO coordinator_stops VALUES(?,?,?)',(run_id,reason,self._now(conn)))

    def enqueue(self,run_id,request_id,input_tokens,output_cap,*,body_sha256=None):
        _identity(request_id,'request ID')
        _integer(input_tokens,'input_tokens')
        _integer(output_cap,'output_cap',positive=True)
        if body_sha256 is not None and (not isinstance(body_sha256,str) or len(body_sha256)!=64 or any(c not in '0123456789abcdef' for c in body_sha256)):
            raise ValueError('Body hash must be lowercase SHA256')
        with self._tx() as conn:
            if conn.execute('SELECT 1 FROM requests WHERE request_id=?',(request_id,)).fetchone():
                raise ReplayError('Request ID already accepted; never resubmit')
            run=self._run(conn,run_id)
            if conn.execute('SELECT 1 FROM coordinator_stops WHERE run_id=?',(run_id,)).fetchone():
                raise StateError('Run stopped by coordinator before send')
            if run['state']!='active':raise StateError('Run is not active')
            if input_tokens>run['input_cap'] or output_cap>run['output_cap']:
                raise AdmissionError('Request exceeds registered per-request caps')
            conn.execute('INSERT INTO requests(request_id,run_id,route,phase,input_tokens,output_cap,body_sha256,queued_at) VALUES(?,?,?,?,?,?,?,?)',
                         (request_id,run_id,run['route'],'queued',input_tokens,output_cap,body_sha256,self._now(conn)))
            return self._request(conn,request_id)

    def admit(self,request_id):
        with self._tx() as conn:
            now=self._now(conn)
            row=self._request(conn,request_id)
            if row['phase'] not in ('queued','reserved'):
                raise StateError('Only queued requests may be admitted')
            if conn.execute('SELECT 1 FROM coordinator_stops WHERE run_id=?',(row['run_id'],)).fetchone():
                return {'admitted':False,'phase':row['phase'],'reason':'stopped_by_coordinator','now':now}
            if row['phase']=='reserved':
                return {'admitted':True,'phase':'reserved','reason':None,'request':row,'now':now}
            run=self._run(conn,row['run_id'])
            reason=None
            if run['state']!='active':reason='run_not_active'
            first=conn.execute("SELECT request_id FROM requests WHERE route=? AND phase='queued' ORDER BY sequence LIMIT 1",(row['route'],)).fetchone()
            if reason is None and first['request_id']!=request_id:reason='route_fifo'
            budget=self._committed(conn,row['run_id'])
            if reason is None and run['budget_mode']=='bounded' and (budget['requests']+1>run['max_requests'] or budget['input_tokens']+row['input_tokens']>run['max_input_tokens'] or budget['output_tokens']+row['output_cap']>run['max_output_tokens']):reason='run_budget'
            resources=self._resources(conn,now)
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
            if conn.execute('SELECT 1 FROM coordinator_stops WHERE run_id=?',(row['run_id'],)).fetchone():
                # Keep reserved until the existing broker proves not-sent and settles
                # it; do not rewrite or poison an already dispatched request.
                raise StateError('Run stopped by coordinator before dispatch')
            if self._run(conn,row['run_id'])['state']!='active':raise StateError('Run is no longer active')
            conn.execute("UPDATE requests SET phase='dispatched',dispatched_at=? WHERE request_id=?",(self._now(conn),request_id))
            return self._request(conn,request_id)

    def retire_unknowns(self, decision, *, expected_sha256):
        """Operator-only application of one exact externally bound human decision.

        expected_sha256 must originate in the frozen coordinator activation, not
        an experimental client. This API does not load keys or authenticate an
        arbitrary client-supplied digest; enrollment/activation is the trust root.
        """
        if not isinstance(decision, dict) or decision_hash(decision) != expected_sha256:
            raise StateError('Decision does not match the externally bound canonical hash')
        identity = decision.get('decision_id')
        if not isinstance(identity, str) or not identity or len(identity) > 256:
            raise StateError('Explicit decision identity required')
        ids = decision.get('request_ids')
        if not isinstance(ids, list) or len(ids) != 2 or set(ids) != set(ELIGIBLE_REQUESTS):
            raise StateError('Only the complete, exact gate01 historical pair is eligible')
        for key in ('authority', 'user_delegation', 'reason'):
            if not isinstance(decision.get(key), str) or not decision[key].strip():
                raise StateError('Concrete operator authority, delegation and rationale required')
        ack = decision.get('acknowledgements', {})
        if not isinstance(ack, dict) or any(ack.get(key) is not True for key in ACKNOWLEDGEMENTS):
            raise StateError('Unknown outcome, full cost, no replay and unproven remote end must be acknowledged')
        text = canonical(decision)
        with self._tx() as conn:
            existing = conn.execute('SELECT * FROM resource_retirement_decisions WHERE decision_id=?', (identity,)).fetchone()
            if existing:
                if existing['decision_sha256'] != expected_sha256 or existing['decision_json'] != text:
                    raise ReplayError('Decision identity cannot be replaced')
                return {'decision_id': identity, 'decision_sha256': expected_sha256, 'retired_count': 2, 'already_applied': True}
            if conn.execute('SELECT 1 FROM resource_retired_requests LIMIT 1').fetchone():
                raise ReplayError('This one-time historical pair already has a resource decision')
            rows = []
            for request_id in sorted(ids):
                row = self._request(conn, request_id, include_receipt=False)
                run = self._run(conn, row['run_id'])
                if row['phase'] != 'unknown' or not run['historical'] or run['state'] != 'stopped':
                    raise StateError('Only stopped historical unknowns are eligible')
                if (row['route'], row['input_tokens'], row['output_cap']) != ELIGIBLE_REQUESTS[request_id]:
                    raise StateError('Original historical request metadata differs')
                if not row['source_evidence_sha256']:
                    raise StateError('Historical source evidence hash required')
                rows.append(row)
            now = self._now(conn)
            conn.execute('INSERT INTO resource_retirement_decisions VALUES(?,?,?,?)', (identity, expected_sha256, text, now))
            for row in rows:
                conn.execute('INSERT INTO resource_retired_requests VALUES(?,?,?,?)', (row['request_id'], identity, canonical(row), now))
            return {'decision_id': identity, 'decision_sha256': expected_sha256, 'retired_count': 2, 'already_applied': False}

    def retire_listed_unknowns(self, decision, *, expected_sha256, minimum_age_floor=900):
        """v1.5: one recorded human decision releasing the slots of listed unknowns (Claude, 2026-10-25).

        Same effect and safeguards as the gate01 decision, for request IDs named in the decision:
        each must be an unknown of a run that is no longer active, marked unknown at least
        minimum_age_seconds ago (never below minimum_age_floor), and not retired before. Only the
        route slot, context and output reservations are released: the unknown outcome, its full
        cost and the replay ban stay. Never automatic: future unknowns keep their slots.
        """
        if not isinstance(decision, dict) or decision_hash(decision) != expected_sha256:
            raise StateError('Decision does not match the externally bound canonical hash')
        identity = decision.get('decision_id')
        if not isinstance(identity, str) or not identity or len(identity) > 256:
            raise StateError('Explicit decision identity required')
        ids = decision.get('request_ids')
        if (not isinstance(ids, list) or not ids or len(set(ids)) != len(ids)
                or any(not isinstance(i, str) or not i for i in ids) or set(ids) & set(ELIGIBLE_REQUESTS)):
            raise StateError('A non-empty list of distinct, not yet decided request IDs is required')
        age = decision.get('minimum_age_seconds')
        if type(age) is not int or age < minimum_age_floor:
            raise StateError('Minimum age since the unknown outcome is below the floor')
        for key in ('authority', 'user_delegation', 'reason'):
            if not isinstance(decision.get(key), str) or not decision[key].strip():
                raise StateError('Concrete operator authority, delegation and rationale required')
        ack = decision.get('acknowledgements', {})
        if not isinstance(ack, dict) or any(ack.get(key) is not True for key in ACKNOWLEDGEMENTS):
            raise StateError('Unknown outcome, full cost, no replay and unproven remote end must be acknowledged')
        text = canonical(decision)
        with self._tx() as conn:
            existing = conn.execute('SELECT * FROM resource_retirement_decisions WHERE decision_id=?', (identity,)).fetchone()
            if existing:
                if existing['decision_sha256'] != expected_sha256 or existing['decision_json'] != text:
                    raise ReplayError('Decision identity cannot be replaced')
                return {'decision_id': identity, 'decision_sha256': expected_sha256, 'retired_count': len(ids), 'already_applied': True}
            now = self._now(conn)
            rows = []
            for request_id in sorted(ids):
                row = self._request(conn, request_id, include_receipt=False)
                run = self._run(conn, row['run_id'])
                if row['phase'] != 'unknown' or run['state'] == 'active':
                    raise StateError('Only unknowns of runs that are no longer active are eligible: ' + request_id)
                if conn.execute('SELECT 1 FROM resource_retired_requests WHERE request_id=?', (request_id,)).fetchone():
                    raise ReplayError('Request already has a resource decision: ' + request_id)
                if not row['finished_at'] or now - row['finished_at'] < age:
                    raise StateError('Unknown outcome is too recent to release its slot: ' + request_id)
                rows.append(row)
            conn.execute('INSERT INTO resource_retirement_decisions VALUES(?,?,?,?)', (identity, expected_sha256, text, now))
            for row in rows:
                conn.execute('INSERT INTO resource_retired_requests VALUES(?,?,?,?)', (row['request_id'], identity, canonical(row), now))
            return {'decision_id': identity, 'decision_sha256': expected_sha256, 'retired_count': len(rows), 'already_applied': False}

    @staticmethod
    def _resources(conn, now):
        resources = BaseLedger._resources(conn, now)
        rows = conn.execute("SELECT q.route,q.input_tokens,q.output_cap FROM resource_retired_requests r JOIN requests q ON r.request_id=q.request_id WHERE q.phase='unknown'").fetchall()
        resources['slots'] -= len(rows)
        for route in resources['routes']:
            resources['routes'][route] -= sum(row['route'] == route for row in rows)
        resources['context_tokens'] -= sum(row['input_tokens'] + row['output_cap'] for row in rows)
        resources['output_reserved'] -= sum(row['output_cap'] for row in rows)
        resources['output_window_total'] -= sum(row['output_cap'] for row in rows)
        resources['retired_unknown_excluded'] = len(rows)
        return resources

    def snapshot(self):
        result = super().snapshot()
        with self._tx() as conn:
            rows = [dict(r) for r in conn.execute('SELECT q.request_id,q.input_tokens,q.output_cap,r.decision_id FROM resource_retired_requests r JOIN requests q ON r.request_id=q.request_id ORDER BY q.request_id')]
            decisions = [dict(r) for r in conn.execute('SELECT decision_id,decision_sha256,recorded_at FROM resource_retirement_decisions ORDER BY recorded_at')]
        if result['resources']['retired_unknown_excluded'] != len(rows):
            # There is exactly one immutable 0 -> 2 transition; retry if its
            # transaction fell between the base snapshot and decision read.
            return self.snapshot()
        result['retired_count'] = len(rows)
        result['retired_unknown'] = {'count': len(rows), 'charged_tokens_retained': sum(r['input_tokens'] + r['output_cap'] for r in rows),
            'request_ids': [r['request_id'] for r in rows], 'decisions': decisions,
            'remote_end_proven': False, 'unknown_outcomes_unchanged': True, 'automatic_ttl': False}
        return result


SQLiteLedger = Ledger
