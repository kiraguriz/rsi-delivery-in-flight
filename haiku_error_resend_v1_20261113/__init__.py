"""A Haiku request the server answers with an explicit error status of the 503/529 kind is booked as failed and sent again.

Until 2026-11-13 such a request was booked unknown and never resent (AGENTS.md, 研究底线: "Haiku 的请求不在此列"). In
the xhigh trial one count_tokens request of the Verifier got HTTP 503 and stopped a leg; with the fix of that day it
would still have ended the original's part, and two such losses in a cell of eight blocks leave the primary comparison
short of its seven pairs. Claude asked: "Haiku 的请求收到服务器明确回的 503、529 这类错误时，能不能重发？" proposing to
treat it as Luna's first kind (the provider's error before any output): at most three resends, the failed one booked.
The user, 2026-11-13: "能".

Which requests: the server answered with HTTP status in STATUSES (500 internal error, 502 bad gateway, 503
unavailable, 529 overloaded): an explicit error and, for these requests, no output of the model. A request that got no
answer (a dropped connection, our own deadline), a 504, or any other status is not touched and stays unknown, as
before. 429 keeps the client's own wait-and-retry.

What happens to such a request:

  booked as failed  its row keeps its reservation (for count_tokens that is $0); its slot is freed at once and its audit
                    row on the ledger (ledger_release_v1_20261110) says the status and whether it was resent
  sent again        as a new request with the same body, after a wait: at most len(WAITS) times for one request
  recorded          every one in the log given to adopt (transport/HAIKU_ERROR_RESENDS.jsonl)

Its time is not taken out: the wait is part of the position's or the phase's time. A request whose last resend fails
the same way ends unknown as before (and its slot is freed too). The Luna client is not touched.
"""
from pathlib import Path
import time

from claude_platform_v1.client import ClaudeError
from ledger_release_v1_20261110 import release
from rsi_share_v33.client import ROUTE
from rsiagent_return_v3.records import event

STATUSES = (500, 502, 503, 529)
WAITS = (10, 30, 60)                  # seconds before each resend of one request
WHY = ('用户 2026-11-13 回答“Haiku 的请求收到服务器明确回的 503、529 这类错误时，能不能重发？”：“能”。照 Luna 第一种'
       '（上游一开头就明确报错、没有任何输出）办：记为失败，花费按预留上限记，名额当场释放，最多重发 3 次。')


class Resending:
    """Mixed in front of the Haiku client's class: its _request is where every generation and count goes."""
    error_resends = True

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
                            extra=dict(kind='haiku_error_status', status=exc.status, resent=resend,
                                       attempt=sent_again + 1, replay_prohibited=False))
                except Exception as failed:                      # not released: the request stays unknown, as before
                    event(Path(self.error_resend_log), 'haiku_error_status', resent=False, released=False,
                          detail=f'{type(failed).__name__}: {failed}'[:300], **fields)
                    raise exc from None
                event(Path(self.error_resend_log), 'haiku_error_status', resent=resend, released=True,
                      wait_seconds=wait if resend else None, **fields)
                if not resend:
                    raise
                sent_again += 1
                self.sleep(wait)


def adopt(client, log):
    """Make this Haiku client send a request again after an explicit error status; returns the client."""
    base = type(client)
    if not getattr(base, 'error_resends', False):
        client.__class__ = type('Resending' + base.__name__, (Resending, base), {})
    client.error_resend_log = str(log)
    return client
