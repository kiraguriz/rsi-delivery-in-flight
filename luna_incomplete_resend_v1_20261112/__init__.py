"""A Luna reply the provider cut short is sent again: status 'incomplete' with its usage known, at most RESENDS times.

What happened (rsi-ladder-xhigh-sched1, block 1, 2026-11-12 16:58): in Phase 1 the original's memory role got a reply
with status 'incomplete' (the provider's reason: max_messages). It held 101 output items, 99 of them short reasoning
items, and no tool call; the other 321 replies of that leg held at most 22 (median 2 to 4). The shared client books
such a reply in full and then raises: KnownIncompleteAssessment in exams and our attempts (the position ends without a
score), CPAError('known_unusable_response') in the original's roles (the phase reported an infrastructure stop and the
leg stopped). Either way the block lost data to one runaway reply.

What this layer does, for every Luna request (the original's roles, exams, our attempts and the writer alike):

  sent again    the identical request, at once, as a new request; at most RESENDS times for one request
  booked        the cut reply stays booked as it is (known tokens, cost and time); it is never decoded, executed or put
                into any history. Its tokens and seconds count in its part's practice like any other request's
  recorded      every one in transport/LUNA_INCOMPLETE_RESENDS.jsonl
  last          when the last resend is cut short too, the exception goes on as before

This is the rule Haiku has had since 2026-11-03 for a reply cut at its output cap (opus_git_stagger_v1_20261103:
identical request again, at most twice). Until now a cut Luna reply was never sent again. A reply unusable for another
reason (another model, an error, missing usage) is not touched, nor are requests without a result (luna_resend).
"""
import json
from pathlib import Path
import sqlite3
import time

from rsi_share_v33.client import CPAError, ROUTE
from rsiagent_return_v3.records import event

RESENDS = 2
OUTCOMES = ('known_unusable_response', 'known_incomplete_assessment')


def cut_short(ledger, request_id):
    """Whether this request's row on the Luna ledger is a known reply with status 'incomplete'."""
    if not (ledger and request_id):
        return False
    with sqlite3.connect(Path(ledger).as_uri() + '?mode=ro', uri=True) as db:
        row = db.execute('SELECT state, receipt FROM calls WHERE id=?', (request_id,)).fetchone()
    return bool(row) and row[0] == 'known' and json.loads(row[1]).get('response_status') == 'incomplete'


class Resending:
    """Mixed into the Luna client, around its refusing() (every Luna request passes through it)."""
    incomplete_resends = True

    def refusing(self, **kwargs):
        cut = 0
        while True:
            try:
                return super().refusing(**kwargs)
            except CPAError as exc:
                if exc.outcome not in OUTCOMES or not cut_short(self.ledger.path, exc.request_id):
                    raise
                resend = cut < RESENDS
                route = dict(ROUTE.get() or {})
                event(Path(self.incomplete_log), 'luna_reply_cut_short', request_id=exc.request_id,
                      outcome=exc.outcome, attempt=cut + 1, resent=resend, epoch=time.time(),
                      **{k: route[k] for k in ('lane', 'phase', 'position', 'framework_role') if k in route})
                if not resend:
                    raise
                cut += 1


def adopt(client, log):
    """Make this Luna client send a reply cut short again; returns the client."""
    if not getattr(type(client), 'incomplete_resends', False):
        client.__class__ = type('IncompleteResending' + type(client).__name__, (Resending, type(client)), {})
    client.incomplete_log = str(log)
    return client
