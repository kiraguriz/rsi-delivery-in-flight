"""A Luna request that was sent and ended without a result is booked as failed and sent again.

Until 2026-11-10 such a request ("unknown") was never resent: it ended its attempt, or its phase of the original, and
with it the block. The user's decisions (AGENTS.md, 研究底线): on 2026-11-10 "一般都允许重发吧" for a request the
provider answers with an error before any output of the model; on 2026-11-11 "那就重发" for the other two kinds, after
they had cost a third block. The kinds, told apart by what the reply stream carried (kind_of):

  upstream_error_before_output   the stream opened and at once carried the provider's own error; nothing of the model
  broke                          the stream ended without its terminal event (after the model began to answer, or
                                 before anything came), and not at the deadline
  cut_at_deadline                the request ran to its deadline (900 s): the client itself cut the stream

What happens to such a request:

  booked as failed      its cost is not known, so its row keeps its reservation; its slot is freed at once and its
                        audit row on the ledger (ledger_release_v1_20261110) says its kind and whether it was resent
  sent again            as a new request, after a wait: at most len(WAITS) times for one request, and at most
                        DEADLINE_RESENDS of them after a cut at the deadline (a reply that runs away twice ends there)
  recorded              every one, with its kind, in transport/LUNA_RESENDS.jsonl

Its time is not taken out: the seconds it ran, and the wait, are part of the position's time. A request whose last
resend fails the same way ends unknown as before. A request that was never sent, CPA's own refusals and the Haiku
client are not touched.
"""
from collections import Counter
from pathlib import Path
import time

from ledger_release_v1_20261110 import release
from rsi_share_v33.client import CPAError, ROUTE
from rsiagent_return_v3.records import event

OPENING = ('response.created', 'response.in_progress', 'keepalive')
EVENTS_MAX = 10                       # a stream with more events than this is not "an error before any output"
WAITS = (10, 30, 60)                  # seconds before each resend of one request
DEADLINE_RESENDS = 1                  # of them, after a cut at the deadline
BEFORE_OUTPUT, BROKE, DEADLINE = 'upstream_error_before_output', 'broke', 'cut_at_deadline'
WHY = ('用户 2026-11-10："一般都允许重发吧"；2026-11-11："那就重发"（AGENTS.md 研究底线的例外）：发出去后没有结果的 Luna 请求'
       '记为失败，花费仍按预留上限记，名额当场释放，然后可以重新发。')


def upstream_error(seen):
    """The provider's error of a stream that carried nothing of the model, or None: at least one error event, and
    besides it only the stream's opening events."""
    kinds = (seen or {}).get('kinds') or {}
    if not kinds.get('error') or sum(kinds.values()) > EVENTS_MAX or any(k not in OPENING + ('error',) for k in kinds):
        return None
    return (seen.get('errors') or [{}])[0]


def kind_of(seen, limit):
    """Which kind of request without a result this was. limit: the request's deadline in seconds."""
    if upstream_error(seen) is not None:
        return BEFORE_OUTPUT
    return DEADLINE if limit and ((seen or {}).get('seconds') or 0.) >= limit - 5 else BROKE


class Observed:
    """A reply stream; when it ends, the kinds of its events and how long it ran are left with the HTTP object for
    this thread."""
    def __init__(self, inner, http):
        self.inner, self.http = inner, http

    def __getattr__(self, key):
        return getattr(self.inner, key)

    def events(self):
        kinds, errors, started = Counter(), [], self.http.clock()
        try:
            for item in self.inner.events():
                kind = item.get('type') if isinstance(item, dict) else None
                kinds[str(kind)] += 1
                if kind == 'error':
                    errors.append({k: str(item[k])[:300] for k in ('code', 'message') if item.get(k) is not None})
                yield item
        finally:
            self.http.local.stream = dict(kinds=dict(kinds), errors=errors, seconds=self.http.clock() - started)


class Watching:
    """Mixed into the client's per-request HTTP object."""
    watches_streams = True

    def call(self, *args, **kwargs):
        reply = super().call(*args, **kwargs)
        return Observed(reply, self) if hasattr(reply, 'events') else reply

    def take_stream(self):
        seen, self.local.stream = getattr(self.local, 'stream', None), None
        return seen


class Resending:
    """Mixed into the Luna client."""
    resends = True

    def refusing(self, **kwargs):
        sent_again = cuts = 0
        limit = getattr(getattr(self, 'profile', None), 'request_deadline_seconds', None)
        while True:
            self.http.take_stream()
            try:
                return super().refusing(**kwargs)
            except CPAError as exc:
                if exc.outcome != 'unknown':
                    raise
                seen = self.http.take_stream()
                kind = kind_of(seen, limit)
                allowed = sent_again < len(WAITS) and (kind != DEADLINE or cuts < DEADLINE_RESENDS)
                wait = WAITS[sent_again] if allowed else None
                resend = allowed and self.clock() + wait < self.deadline
                route = dict(ROUTE.get() or {})
                fields = dict(request_id=exc.request_id, unknown_kind=kind, attempt=sent_again + 1,
                              events=sum(((seen or {}).get('kinds') or {}).values()),
                              stream_seconds=round((seen or {}).get('seconds') or 0., 1),
                              error=upstream_error(seen), epoch=time.time(),
                              **{k: route[k] for k in ('lane', 'phase', 'position', 'framework_role') if k in route})
                try:
                    release(self.ledger.path, [exc.request_id], WHY,
                            extra=dict(kind=kind, resent=resend, attempt=sent_again + 1, replay_prohibited=False))
                except Exception as failed:                      # not released: the request stays unknown, as before
                    event(Path(self.resend_log), 'luna_request_without_result', resent=False, released=False,
                          detail=f'{type(failed).__name__}: {failed}'[:300], **fields)
                    raise exc from None
                event(Path(self.resend_log), 'luna_request_without_result', resent=resend, released=True,
                      wait_seconds=wait if resend else None, **fields)
                if not resend:
                    raise
                sent_again, cuts = sent_again + 1, cuts + (kind == DEADLINE)
                self.pause(wait)


def adopt(client, log):
    """Make this Luna client send a request without a result again; returns the client."""
    http = client.http
    if not getattr(type(http), 'watches_streams', False):
        http.__class__ = type('Watching' + type(http).__name__, (Watching, type(http)), {})
    if not getattr(type(client), 'resends', False):
        client.__class__ = type('Resending' + type(client).__name__, (Resending, type(client)), {})
    client.resend_log = str(log)
    return client
