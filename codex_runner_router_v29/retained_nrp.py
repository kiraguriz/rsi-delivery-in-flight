"""Read-only proof of closed historical NRP unknowns; never retire or replay them."""
import math
import json
import shutil
import tempfile
import sqlite3
from contextlib import closing
from datetime import datetime
from pathlib import Path
from rsiagent_return_v3.records import sha


def _source_snapshot(path):
    result={'db':sha(path)}
    for suffix in ('-wal','-shm','-journal'):
        side=Path(str(path)+suffix)
        if not side.exists():continue
        if side.is_symlink() or not side.is_file():raise RuntimeError('Unsafe ledger sidecar')
        if suffix=='-journal':raise RuntimeError('Rollback journal cannot be proven as a WAL snapshot')
        result[suffix]=sha(side)
    return result


def _copy_snapshot(path,target):
    # Never open a source SQLite connection: only the private copy can build a
    # SHM file or perform WAL recovery. SHA checks bracket all source reads.
    shutil.copyfile(path,target)
    wal=Path(str(path)+'-wal')
    if wal.exists():shutil.copyfile(wal,Path(str(target)+'-wal'))


def prove(cfg,status):
    """Stable source DB/WAL copy, read transaction on a private temporary snapshot."""
    if cfg.get('direct_model_provider_allowed') is not True:
        raise RuntimeError('Direct-provider permission required for retained NRP slots')
    runtime=Path(cfg['runtime']);path=runtime/'requests.sqlite'
    if runtime.is_symlink() or path.is_symlink() or not path.is_file():raise RuntimeError('No regular ledger evidence')
    status_path=runtime/'STATUS.json'
    if json.loads(status_path.read_text())!=status:raise RuntimeError('STATUS changed before ledger proof')
    status_digest=sha(status_path)
    source_before=_source_snapshot(path)
    before=source_before['db']
    try:
        with tempfile.TemporaryDirectory(prefix='skill-readonly-ledger-') as temporary:
            snapshot=Path(temporary)/'requests.sqlite'
            _copy_snapshot(path,snapshot)
            if _source_snapshot(path)!=source_before:raise RuntimeError('Ledger changed while copying DB/WAL')
            with closing(sqlite3.connect(snapshot)) as connection:
                connection.row_factory=sqlite3.Row
                connection.execute('PRAGMA query_only=ON')
                if connection.execute('PRAGMA integrity_check').fetchone()[0]!='ok':raise RuntimeError('Invalid copied ledger snapshot')
                connection.execute('BEGIN')
                tables={r[0] for r in connection.execute("SELECT name FROM sqlite_master WHERE type='table'")}
                if not {'requests','runs','resource_retired_requests'}<=tables:raise RuntimeError('Missing shared ledger schema')
                for table,required in [('runs',{'run_id','state','route','model_route','finished_at'}),
                        ('requests',{'request_id','run_id','route','phase','input_tokens','output_cap','finished_at'})]:
                    names={row['name'] for row in connection.execute('PRAGMA table_info('+table+')')}
                    if not required<=names:raise RuntimeError('Incomplete shared ledger columns')
                if connection.execute("SELECT 1 FROM runs WHERE state IN ('active','registered') LIMIT 1").fetchone():
                    raise RuntimeError('Ledger still has an active or registered run')
                if connection.execute("SELECT 1 FROM requests WHERE phase IN ('queued','reserved','dispatched') LIMIT 1").fetchone():
                    raise RuntimeError('Ledger has pending model work')
                rows=[dict(row) for row in connection.execute('''SELECT q.request_id,q.run_id,q.route,q.phase,
                    q.input_tokens,q.output_cap,q.finished_at,r.state,r.model_route,r.route AS run_route,
                    r.finished_at AS run_finished,rr.request_id AS retired
                    FROM requests q LEFT JOIN runs r ON r.run_id=q.run_id
                    LEFT JOIN resource_retired_requests rr ON rr.request_id=q.request_id WHERE q.phase='unknown' ''')]
    except sqlite3.Error as exc:raise RuntimeError('Unreadable shared ledger evidence') from exc
    stamp=datetime.fromisoformat(status['updated_utc']).timestamp()
    for row in rows:
        if row['model_route']!='nrp' or row['state'] not in ('stopped','finished'):
            raise RuntimeError('Unknown occupancy is not a closed historical NRP request')
        if row['route'] not in ('codex','opus') or row['route']!=row['run_route']:
            raise RuntimeError('Unknown occupancy route mismatch')
        for field in ('input_tokens','output_cap'):
            if type(row[field]) is not int or row[field]<0:raise RuntimeError('Invalid unknown cost evidence')
        if row['output_cap']<1:raise RuntimeError('Invalid unknown output reservation')
        for field in ('finished_at','run_finished'):
            value=row[field]
            if type(value) not in (int,float) or not math.isfinite(value) or value<=0 or value>stamp:
                raise RuntimeError('Unknown occupancy has no prior terminal timestamp')
    retained=[row for row in rows if row['retired'] is None]
    resources=status['request_resources']
    expected=dict(slots=len(retained),context_tokens=sum(r['input_tokens']+r['output_cap'] for r in retained),
        output_reserved=sum(r['output_cap'] for r in retained),
        routes={route:sum(r['route']==route for r in retained) for route in ('codex','opus')})
    for key,value in expected.items():
        if key!='routes' and type(resources.get(key)) is not int:raise RuntimeError('Noninteger occupancy count')
        if key=='routes' and (not isinstance(resources.get(key),dict) or any(type(v) is not int for v in resources[key].values())):
            raise RuntimeError('Invalid route occupancy counts')
        if resources.get(key)!=value:raise RuntimeError('Ledger occupancy differs from STATUS: '+key)
    if resources.get('retired_unknown_excluded')!=len(rows)-len(retained):
        raise RuntimeError('Retired-unknown count differs from STATUS')
    if sha(status_path)!=status_digest or _source_snapshot(path)!=source_before:raise RuntimeError('Ledger changed during read-only proof')
    return dict(read_only=True,source_open_mode='file_reads_only_stable_db_wal_copy',ledger_sha256=before,
        source_hashes=source_before,request_ids=sorted(r['request_id'] for r in retained),
        nrp_slots_retained=len(retained),unknown_reservations_retained=expected['context_tokens'],
        outcomes_still_unknown=True,replay_forbidden=True,no_resource_release=True)
