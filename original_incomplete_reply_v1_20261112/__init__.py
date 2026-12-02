"""A Luna reply of one of the original's own roles that came back incomplete ends the original's part at that phase,
as a known interruption, instead of stopping the leg.

What happened (rsi-ladder-xhigh-sched1, block 1, 2026-11-12 16:58): in Phase 1 the original's memory role got a reply
whose status was 'incomplete' (the provider's reason: max_messages; 2,051 output tokens, about a hundred reasoning
items and two short messages, no tool call). Its usage was booked on the ledger as known. The shared client
(rsi_share_v33.client) raises KnownIncompleteAssessment for such a reply only in the target role at phase 'assessment',
that is in exams and in our attempts, where the position then ends known (rsi_ladder_v1_20261109.campaign.known_ending).
In every other role it raises CPAError('known_unusable_response'). The original's practice loop reported the phase as
an infrastructure stop, the phase-ending rule (rsi_ladder_v1_phase2_20261110.phases.ending) found no locked ending in
it, and the leg stopped with the block's other three parts not run.

The lock's rule for the original: an unknown request, a known interruption or a Docker failure inside a phase ends the
block's original part there. This package lets the phase-ending rule see such a reply as a known interruption: a
CPAError 'known_unusable_response' whose request has a known row on the Luna ledger with response_status 'incomplete'.
It is recorded as kind 'position_incomplete', as for an exam. Nothing is resent; the request's tokens, cost and time
stay booked as they are. A reply unusable for another reason (another model, an error) still stops the leg.

Before this one, the Luna ledger held 8 incomplete replies, all of them in the target role at 'assessment'.
"""
import json
from pathlib import Path
import sqlite3

from rsi_share_v33.client import CPAError
from rsi_ladder_v1_phase2_20261110 import phases

OUTCOME = 'known_unusable_response'
LEDGER = None                           # the Luna ledger, set by adopt()


def incomplete_reply(exc, ledger=None):
    """The request id of a known incomplete Luna reply behind an exception, through any wrapping, or None."""
    ledger = ledger or LEDGER
    seen = set()
    while exc is not None and id(exc) not in seen:
        if isinstance(exc, CPAError) and exc.outcome == OUTCOME and exc.request_id and ledger:
            with sqlite3.connect(Path(ledger).as_uri() + '?mode=ro', uri=True) as db:
                row = db.execute('SELECT state, receipt FROM calls WHERE id=?', (exc.request_id,)).fetchone()
            if row and row[0] == 'known' and json.loads(row[1]).get('response_status') == 'incomplete':
                return exc.request_id
        seen.add(id(exc))
        exc = exc.__cause__ or exc.__context__
    return None


def adopt(ledger):
    """Wraps the phase-ending rule once; ledger: the Luna ledger's path."""
    global LEDGER
    LEDGER = ledger
    if getattr(phases.ending, 'incomplete_reply', False):
        return phases.ending
    locked = phases.ending

    def ending(excs):
        excs = list(excs)
        lost, known, docker = locked(excs)
        if lost is None and known is None and docker is None:
            for exc in excs:
                request_id = incomplete_reply(exc)
                if request_id:
                    known = dict(kind='position_incomplete', request_ids=[request_id])
                    break
        return lost, known, docker
    ending.incomplete_reply = True
    phases.ending = ending
    return ending
