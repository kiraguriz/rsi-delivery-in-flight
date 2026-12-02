"""Release, while a run is going, the capacity of its unknown Luna requests once they are old enough.

One pass: every row of the run on the Luna ledger that is 'unknown' and older than --age seconds is released
(release(): it stays unknown, is never resent, keeps its reservation) and the release is recorded in the run's
directory as LEDGER_RELEASE_<utc>.json. Run it in a loop beside the run; it touches no file the run writes and no
row that is pending. Each release is Claude's, under the user's words of 2026-11-10, and is reported in 当前进度.md.
"""
import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import sqlite3
import time

from . import release

LEDGER = Path('/Volumes/Apple/ResearchRuntime/cpa-platform-v1/usage.sqlite3')
WHY = ('用户 2026-11-10："交给你来办"。按 AGENTS.md"授权与安全"：释放未知请求占的名额由 Claude 来办；'
       '这些请求仍记未知、不重发、花费按预留照记，只是不再占并发名额。运行仍在进行中，只动它自己的未知行。')


def once(run, root, *, age=600., ledger=LEDGER, clock=time.time):
    with sqlite3.connect(Path(ledger).as_uri() + '?mode=ro', uri=True) as db:
        ids = [r[0] for r in db.execute("SELECT id FROM calls WHERE run_id=? AND state='unknown' AND created<=?",
                                        (run, clock() - age))]
    if not ids:
        return []
    now = datetime.now(timezone.utc).isoformat()
    out = release(ledger, ids, WHY, now)
    name = 'LEDGER_RELEASE_' + now[:19].replace(':', '') + 'Z.json'
    (Path(root) / name).write_text(json.dumps(dict(utc=now, authorization=WHY, released=dict(luna=out),
                                                   during_the_run=True, by='watch.py'), ensure_ascii=False, indent=1))
    return out


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--run', required=True)
    parser.add_argument('--root', type=Path, required=True)
    parser.add_argument('--age', type=float, default=600.)
    args = parser.parse_args()
    released = once(args.run, args.root, age=args.age)
    if released:
        print(json.dumps(dict(utc=datetime.now(timezone.utc).isoformat(), released=[r['id'] for r in released])), flush=True)
