"""Prompt caching for one process's Haiku client; the shared client files are not edited.

Until 2026-11-10 every Haiku request was sent without a cache marker: the ledger's 11,944 generation requests read 0
cached tokens, although each position's Verifier and each phase's Curriculum resend their whole, append-only
conversation with every request.

adopt(client) makes that client's generation requests carry two markers, both 5-minute entries:
  the request's own cache_control   the provider places it on the last block, so a request reads the prompt of the
                                    one before it in its conversation and writes only what was appended
  the system text's                 tools and system are the same for every conversation of a role
Nothing else in a request changes: the same model, system text, tools, messages, thinking and effort. Token counts
(count_tokens) and compaction requests are sent as before. A reply does not depend on the cache; its price and its
latency do. The shared accounting already prices cache reads and writes and counts them as input tokens
(claude_platform_v1.accounting.usage_cost), so token totals stay comparable with the runs before.
"""
MARK = {'type': 'ephemeral'}                                  # 5 minutes; a read renews it


def cached(body):
    """The same generation request with the two cache markers; the given body is not changed."""
    out = dict(body, cache_control=dict(MARK))
    if isinstance(body.get('system'), str) and body['system']:
        out['system'] = [dict(type='text', text=body['system'], cache_control=dict(MARK))]
    return out


class Cached:
    prompt_cache = True

    def _request(self, path, body, *, stream=False):
        if path == '/messages' and 'compaction' not in body:
            body = cached(body)
        return super()._request(path, body, stream=stream)


def adopt(client):
    """Put Cached in front of this client's class; a client adopted before is left as it is."""
    base = type(client)
    if not getattr(base, 'prompt_cache', False):
        client.__class__ = type('Cached' + base.__name__, (Cached, base), {})
    return client
