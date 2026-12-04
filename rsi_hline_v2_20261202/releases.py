"""Release only settled unknown Muse requests for a completed H group and publish its ledger audits."""
import json
import sqlite3
from . import records
from .accounting import LANE
from ledger_release_v1_20261110 import release

WHY = '用户 11/10 把释放账本上未知请求占的名额交给 Claude：“交给你来办”'


def after_group(path, run, group, root):
    # GROUP.json is written after the last actor and writer. The ordinary caller also
    # joins every attempt future before entering here.
    record = records.read(root / 'groups' / group / 'GROUP.json')
    if record['group'] != group or root.name != run:
        raise ValueError('Release scope differs from completed group')
    reconcile(path, run, root, group)


def after_leg(path, cell, leg, root):
    from . import drive, plan
    if root.name != plan.run_id(cell, leg) or not drive.ended(root, cell)['secured']:
        raise ValueError('Release requires a secured leg of the named unit')
    reconcile(path, root.name, root, None)


def reconcile(path, run, root, completed_group):
    with sqlite3.connect(path.as_uri() + '?mode=ro', uri=True) as db:
        rows = db.execute("SELECT id,state,receipt FROM calls WHERE run_id=? AND state IN ('unknown','unknown_released')",
                          (run,)).fetchall()
    for rid, state, receipt in rows:
        lane = json.loads(receipt or '{}').get('lane') or ''
        match = LANE.fullmatch(lane)
        group = (match[1] or match[2]) if match else None
        if completed_group is not None and group != completed_group:
            continue
        out = root / 'capacity_releases' / (rid + '.json')
        if state == 'unknown':
            release(path, [rid], WHY, extra=dict(kind='muse_group_end' if completed_group else 'muse_leg_end',
                                                 group=group, lane=lane))
        with sqlite3.connect(path.as_uri() + '?mode=ro', uri=True) as db:
            audit = json.loads(db.execute('SELECT audit_json FROM capacity_releases WHERE request_id=?',
                                          (rid,)).fetchone()[0])
        if audit.get('kind') in ('muse_group_end', 'muse_leg_end'):
            if out.exists():
                if records.read(out) != audit:
                    raise ValueError('Muse release receipt differs from ledger')
            else:
                records.once(out, audit)
