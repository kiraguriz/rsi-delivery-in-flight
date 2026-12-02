"""A memory reading found stale waits up to GRACE_SECONDS for the next one before it stops the leg (2026-11-15).

The pressure monitor (shared_nrp_v1_49.pressure) writes PRESSURE.json about every 5 seconds. Before every container
lease the resource layer (opus_transfer_hybrid_20261102.resources.Resources.acquire) reads it through cached_guard,
which stops the leg ("Pressure evidence stale/session mismatch; no new operation") when the reading is older than 35
seconds. rsi-ladder-max-sparql4 (v3-max-sparql, leg 4) stopped this way on 2026-11-15: one frame came 35.1 seconds after
the one before (02:24:44Z), while the host was swapping after the morning's restart. The campaign then started nothing
new, let the six running attempts of block 2's on_finish group end and be graded, and the leg ended at 20:33. That was
the first such stop in every run on this machine; the monitor was alive and its next frames were on time.

What changes: when cached_guard reports the reading stale and the reading is this session's (its session id matches
and it is not from the future), the lease waits a second and reads again, for at most GRACE_SECONDS; a fresh reading
lets it go on, as before. A reading that stays stale, a missing or invalid one, another session's, a hard stop, a
pause past 120 seconds: all stop exactly as before. Each wait that ended with a fresh reading is written to
transport/PRESSURE_STALE_WAITS.jsonl beside the run. No model request, container or score is touched.
"""
from datetime import datetime, timezone
import json
from pathlib import Path
import time

from shared_nrp_v1_49 import pressure
from shared_nrp_v1_49.shutdown import StopRequested
import opus_transfer_hybrid_20261102.resources as resources

STALE = 'Pressure evidence stale/session mismatch'
GRACE_SECONDS = 30
POLL_SECONDS = 1
ORIGINAL = pressure.cached_guard


def own(path, session_id, now=time.time):
    """The reading is this session's and not from the future (only its age is wrong)."""
    try:
        state = json.loads(Path(path).read_text())
    except (OSError, ValueError):
        return False
    return state.get('session_id') == session_id and now() - state.get('epoch', 0) >= 0


def record(path, session_id, waited):
    folder = Path(path).parent / 'transport'
    folder.mkdir(parents=True, exist_ok=True)
    with (folder / 'PRESSURE_STALE_WAITS.jsonl').open('a') as f:
        f.write(json.dumps(dict(utc=datetime.now(timezone.utc).isoformat(), session_id=session_id,
                                waited_seconds=round(waited, 3), kind='pressure_stale_wait')) + '\n')


def patient(path, session_id, *, timeout=120, allow_pause=False, clock=time.monotonic, sleep=time.sleep):
    started = clock()
    while True:
        try:
            state = ORIGINAL(path, session_id, timeout=timeout, allow_pause=allow_pause)
        except StopRequested as exc:
            if not str(exc).startswith(STALE) or clock() - started >= GRACE_SECONDS or not own(path, session_id):
                raise
            sleep(POLL_SECONDS)
            continue
        if clock() > started:
            waited = clock() - started
            if waited >= POLL_SECONDS:
                record(path, session_id, waited)
        return state


def adopt():
    """The resource layer's lease guard reads through patient (its default lambda looks cached_guard up at call time)."""
    resources.cached_guard = patient
    return patient


def adopted():
    return resources.cached_guard is patient
