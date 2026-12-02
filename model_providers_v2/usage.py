"""Usage in common fields and cash from the frozen price table (rsi_share_v7/SPEC.zh-CN.md A, E; user, relaying
Astra: "账本需要记录完整 usage、缓存和推理用量，不能只数返回文字").

normalize(): input (cache hits included), cached_input, output (reasoning included), reasoning, cache_write. A field
the provider did not report is None, never 0; input and output must be reported.
cash(): one request at the frozen prices. A request whose input exceeds the long-context threshold is priced at the
long tier in full. A price that is unknown and needed, or a report whose parts exceed the input, makes the cash
None, never 0; cash() never raises for a well-formed report.
"""

FIELDS = ('input', 'cached_input', 'output', 'reasoning', 'cache_write')


class UsageError(ValueError):
    pass


def pick(obj, path):
    """The value at a dotted path, or None when the path is empty or absent."""
    if not path:
        return None
    for part in path.split('.'):
        if not isinstance(obj, dict) or part not in obj:
            return None
        obj = obj[part]
    return obj


def normalize(raw, paths, *, strict=True, cache_write_in_input=None):
    """Common usage. Missing or malformed input/output always raises; parts that do not fit their whole raise only
    when strict (strict=False keeps the report as it is, for problems() to flag; a known result is never lost).
    cache_write_in_input=False (the provider counts cache writes apart from its input) adds them to input, so input
    always holds every input token; True or "unknown" take input as reported."""
    if not isinstance(raw, dict):
        raise UsageError('usage missing')
    out = {}
    for field in FIELDS:
        value = pick(raw, paths.get(field, ''))
        if value is not None and (type(value) is not int or value < 0):
            raise UsageError(f'usage field {field} is not a non-negative integer')
        out[field] = value
    if out['input'] is None or out['output'] is None:
        raise UsageError('usage lacks input or output tokens')
    if cache_write_in_input is False and out['cache_write']:
        out['input'] += out['cache_write']
    if strict and problems(out):
        raise UsageError('usage ' + '; '.join(problems(out)))
    return out


def problems(usage):
    """Parts reported larger than their whole (cache hits, cache writes, both together, reasoning)."""
    found = []
    for part, whole in (('cached_input', 'input'), ('cache_write', 'input'), ('reasoning', 'output')):
        if usage.get(part) is not None and usage[part] > usage[whole]:
            found.append(f'{part} exceeds {whole}')
    if (usage.get('cached_input') or 0) + (usage.get('cache_write') or 0) > usage['input']:
        found.append('cached_input + cache_write exceed input')
    return found


def tier(input_tokens, prices):
    above = prices.get('long_context_above')
    return 'long' if above is not None and input_tokens > above else 'short'


def cash(usage, prices):
    """dict(amount, currency, tier, assumptions, missing): amount None when a needed price is unknown."""
    name = tier(usage['input'], prices)
    rates = prices.get(name)
    result = dict(amount=None, currency=prices['currency'], tier=name, assumptions=[], missing=[])
    if rates is None:
        result['missing'].append(f'{name} tier')
        return result
    cached = usage.get('cached_input')
    if cached is None:
        cached = 0
        result['assumptions'].append('cached_input not reported: all input priced as uncached')
    written = usage.get('cache_write')
    if written is None:
        written = 0
        result['assumptions'].append('cache_write not reported: no input priced as a cache write')
    parts = dict(input=usage['input'] - cached - written, cached_input=cached, cache_write=written,
                 output=usage['output'])
    if parts['input'] < 0:                       # an inconsistent report: no amount, never a guess
        result['missing'].append('consistent usage (cached + written input exceed the input)')
        result['tokens'] = parts
        return result
    total = 0.0
    for field, tokens in parts.items():
        if not tokens:
            continue
        rate = rates.get(field)
        if rate is None:
            result['missing'].append(f'{name}.{field}')
            continue
        total += tokens * rate
    if not result['missing']:
        result['amount'] = round(total / prices['per_tokens'], 9)
    result['tokens'] = parts
    return result


def reserved_cash(input_tokens, output_tokens, prices):
    """An upper bound for a request without a known result: all input uncached at its tier, the full output cap."""
    return cash(dict(input=input_tokens, cached_input=0, cache_write=0, output=output_tokens), prices)
