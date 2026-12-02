"""A Muse request the server answers with 500, 502, 503 or 529 is booked as failed and sent again, as Haiku's is.

Claude first had Muse wired without this: the exception of 2026-11-13 (haiku_error_resend_v1_20261113) named Haiku
only, and Claude told the user that Muse requests without a result would stay unknown and not be resent. The user,
2026-11-24: "Muse 也照 Haiku 的做法，遇到服务器报错（500/502/503/529）可以重发。" (AGENTS.md, 研究底线, 例外三.)

The rule is the one of haiku_error_resend_v1_20261113, word for word in what it does:

  which requests    the server answered with HTTP 500, 502, 503 or 529: an explicit error and no output of the model.
                    A request that got no answer (a dropped connection, our own deadline), a 504, or any other status
                    is not touched and stays unknown. 429 keeps the client's own wait-and-retry.
  booked as failed  its row keeps its reservation (for count_tokens that is $0); its slot is freed at once and its
                    audit row on the Muse ledger says the status and whether it was resent
  sent again        as a new request with the same body, after a wait: at most len(WAITS) times for one request
  recorded          every one in the log given to adopt (MUSE_ERROR_RESENDS.jsonl of the leg)

Its time is not taken out: the wait is part of the position's time. A request whose last resend fails the same way
ends unknown as before (and its slot is freed too); muse_unknown then ends only the attempt that sent it.
"""
from pathlib import Path
import time

from claude_platform_v1.client import ClaudeError
from ledger_release_v1_20261110 import release
from rsi_share_v33.client import ROUTE
from rsiagent_return_v3.records import event

STATUSES = (500, 502, 503, 529)
WAITS = (10, 30, 60)                  # seconds before each resend of one request, as for Haiku
WHY = ('用户 2026-11-24：“Muse 也照 Haiku 的做法，遇到服务器报错（500/502/503/529）可以重发。”照 Haiku 的办法'
       '（用户 2026-11-13）：记为失败，花费按预留上限记，名额当场释放，最多重发 3 次。')
RULE = ('Muse HTTP 500/502/503/529: booked as failed at its reservation, slot freed, at most three resends '
        '(user, 2026-11-24, as for Haiku). No answer, 504 and other statuses stay unknown without resend.')


class Resending:
    """Mixed in front of the Muse client's class: its _request is where every generation and count goes."""
    muse_error_resends = True

    def _request(self, path, body, *, stream=False):
        sent_again = 0
        while True:
            try:
                return super()._request(path, body, stream=stream)
            except ClaudeError as exc:
                if exc.outcome != 'unknown' or exc.status not in STATUSES or not exc.request_id:
                    raise
                allowed = sent_again < len(WAITS)
                wait = WAITS[sent_again] if allowed else None
                resend = allowed and self.clock() + wait < self.deadline
                route = dict(ROUTE.get() or {})
                fields = dict(request_id=exc.request_id, status=exc.status, operation=path, attempt=sent_again + 1,
                              epoch=time.time(),
                              **{k: route[k] for k in ('lane', 'phase', 'position', 'framework_role') if k in route})
                try:
                    release(self.ledger.path, [exc.request_id], WHY,
                            extra=dict(kind='muse_error_status', status=exc.status, resent=resend,
                                       attempt=sent_again + 1, replay_prohibited=False))
                except Exception as failed:                      # not released: the request stays unknown, as before
                    event(Path(self.error_resend_log), 'muse_error_status', resent=False, released=False,
                          detail=f'{type(failed).__name__}: {failed}'[:300], **fields)
                    raise exc from None
                event(Path(self.error_resend_log), 'muse_error_status', resent=resend, released=True,
                      wait_seconds=wait if resend else None, **fields)
                if not resend:
                    raise
                sent_again += 1
                self.sleep(wait)


def adopt(client, log):
    """Make this Muse client send a request again after an explicit error status; returns the client."""
    base = type(client)
    if not getattr(base, 'muse_error_resends', False):
        client.__class__ = type('Resending' + base.__name__, (Resending, base), {})
    client.error_resend_log = str(log)
    return client
