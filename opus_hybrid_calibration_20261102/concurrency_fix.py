"""Future live successor: sibling pending requests are not unknown outcomes."""
import sqlite3


def failed_requests(runtime):
    failures=[]
    if runtime.combined:
        for provider,path in runtime.combined.paths.items():
            with sqlite3.connect(path.resolve().as_uri()+'?mode=ro',uri=True) as db:
                failures.extend(dict(provider=provider,id=r[0],state=r[1]) for r in db.execute(
                    "SELECT id,state FROM calls WHERE run_id=? AND state IN ('unknown','known_missing_usage')",(runtime.run_id,)))
    return failures


def install_for_future_live():
    # No running/old experiment is modified, no model is started. Call only from
    # a separately frozen future entry. Final drain still checks pending rows.
    from . import live
    live.own_unsettled=failed_requests
