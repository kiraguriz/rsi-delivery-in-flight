"""What a Muse reply cost. The ledger itself is the Haiku client's (claude_platform_v1.accounting.Ledger)."""


def usage_cost(raw, prices):
    """input_tokens excludes cache reads and writes; output_tokens includes thinking (output_tokens_details only
    splits it). A missing field is unknown, never zero. More than long_context_above input tokens puts the whole
    request on the long rates."""
    fields = ('input_tokens', 'output_tokens', 'cache_read_input_tokens', 'cache_creation_input_tokens')
    if not isinstance(raw, dict) or any(type(raw.get(k)) is not int or raw[k] < 0 for k in fields):
        return None
    uncached, output, cached, written = (raw[k] for k in fields)
    total_input = uncached + cached + written
    tier = 'long' if total_input > prices['long_context_above'] else 'short'
    rates = prices[tier]
    cash = (uncached * rates['input'] + output * rates['output'] + cached * rates['cache_read']
            + written * rates['cache_write']) / prices['per_tokens']
    return dict(input_tokens=total_input, output_tokens=output, total_tokens=total_input + output,
                estimated_usd=round(cash, 9), tier=tier)
