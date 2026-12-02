"""Provider profiles: one TOML file per model, validated before use; the core code reads only these.

TOML has no null, so a price the provider does not list is the string "unknown" and becomes None here; it is never
read as 0. The key comes from the environment variable the profile names or from its private file (mode 0600),
as nrp_api_v1/nrp_client.py load_key does; it is never printed, recorded or put in an exception.
"""
import dataclasses
import hashlib
import json
import os
import stat
import tomllib
from pathlib import Path

HERE = Path(__file__).resolve().parent
# v2 changes code only. The profiles stay in model_providers_v1/providers, the one directory coordinator v1.20 reads
# a direct-provider run's profile from (shared_nrp_v1_20/model_route.py); v2 never keeps copies of its own.
PROVIDERS = HERE.parent / 'model_providers_v1' / 'providers'
SCHEMA = 'model-provider/1'
DIALECTS = ('responses', 'chat')
COMPACTION = ('server', 'endpoint', 'framework')
USAGE_FIELDS = ('input', 'cached_input', 'output', 'reasoning', 'cache_write')
PRICE_FIELDS = ('input', 'cached_input', 'cache_write', 'output')
UNKNOWN = 'unknown'


class ProfileError(ValueError):
    pass


@dataclasses.dataclass(frozen=True)
class Profile:
    name: str
    path: str
    sha256: str
    status: str                    # 'verified-docs' or 'unverified'
    dialect: str
    base_url: str
    model: str
    model_prefix: str
    key_env: str
    key_file: str
    output_field: str
    output_cap: int
    send_temperature: bool
    send_top_p: bool
    send_seed: bool
    reasoning: dict                # merged into every request body as given
    params: dict                   # merged into every request body as given
    truncation_reasons: tuple      # incomplete reasons that mean "cut at the output cap"
    concurrency: int               # request lanes of one process (one route)
    token_pool: object             # in-flight input+output tokens admitted at once; None = no such limit
    context_window: int
    max_input: int
    input_hard_cap: int
    request_deadline_seconds: float  # generation time, from the moment the provider gives a response id
    idle_seconds: float
    poll_seconds: float
    resume_attempts: int
    poll_query: str
    resume_query: str
    retry_statuses: tuple
    retry_initial: float
    retry_factor: float
    retry_max: float
    retry_attempts: int
    retry_honor_after: bool
    retry_never_codes: tuple
    retry_wait_total_seconds: float  # the whole time a request may wait out rate limits, before its first id
    usage: dict                    # common field -> dotted path in the provider's usage ('' = not reported)
    cache_write_in_input: object   # True | False | 'unknown': are reported cache writes part of input_tokens?
    prices: dict                   # currency, per_tokens, checked, sources, long_context_above, short, long
    compaction_mode: str
    compaction_threshold: int
    compaction_pin_task: bool
    compaction_item_types: tuple
    raw: dict

    @property
    def background(self):
        return bool(self.params.get('background'))

    @property
    def stream(self):
        return bool(self.params.get('stream'))

    def summary(self):
        """What a freeze records about the provider (no key, no secret)."""
        return dict(name=self.name, sha256=self.sha256, status=self.status, dialect=self.dialect,
                    base_url=self.base_url, model=self.model, model_prefix=self.model_prefix,
                    reasoning=self.reasoning, params=self.params, output_field=self.output_field,
                    output_cap=self.output_cap, send_temperature=self.send_temperature, send_top_p=self.send_top_p,
                    send_seed=self.send_seed, concurrency=self.concurrency, token_pool=self.token_pool,
                    context_window=self.context_window,
                    max_input=self.max_input, input_hard_cap=self.input_hard_cap,
                    request_deadline_seconds=self.request_deadline_seconds,
                    retry=dict(statuses=list(self.retry_statuses), initial=self.retry_initial,
                               factor=self.retry_factor, max=self.retry_max, attempts=self.retry_attempts,
                               wait_total=self.retry_wait_total_seconds),
                    usage=self.usage, cache_write_in_input=self.cache_write_in_input, prices=self.prices,
                    compaction=dict(
                        mode=self.compaction_mode, threshold=self.compaction_threshold,
                        pin_task=self.compaction_pin_task))


def _need(table, key, kind, where):
    if key not in table:
        raise ProfileError(f'{where}.{key} is missing')
    value = table[key]
    if kind is int and (type(value) is not int or value < 0):
        raise ProfileError(f'{where}.{key} must be a non-negative integer')
    if kind is float and (type(value) not in (int, float) or value < 0):
        raise ProfileError(f'{where}.{key} must be a non-negative number')
    if kind is bool and type(value) is not bool:
        raise ProfileError(f'{where}.{key} must be true or false')
    if kind is str and not isinstance(value, str):
        raise ProfileError(f'{where}.{key} must be a string')
    if kind in (dict, list) and not isinstance(value, kind):
        raise ProfileError(f'{where}.{key} must be a {kind.__name__}')
    return value


def _price(value, where):
    if value == UNKNOWN:
        return None
    if type(value) not in (int, float) or value < 0:
        raise ProfileError(f'{where} must be a non-negative number or "unknown"')
    return float(value)


def _prices(table):
    where = 'prices'
    out = dict(currency=_need(table, 'currency', str, where), per_tokens=_need(table, 'per_tokens', int, where),
               checked=_need(table, 'checked', str, where), sources=_need(table, 'sources', list, where),
               long_context_above=table.get('long_context_above'))
    if out['per_tokens'] <= 0:
        raise ProfileError('prices.per_tokens must be positive')
    if out['long_context_above'] is not None and type(out['long_context_above']) is not int:
        raise ProfileError('prices.long_context_above must be an integer')
    for tier in ('short', 'long'):
        rates = table.get(tier)
        if rates is None and tier == 'short':
            raise ProfileError('prices.short is missing (write "unknown" for each unlisted price)')
        if rates is None:
            out[tier] = None
            continue
        if not isinstance(rates, dict):
            raise ProfileError(f'prices.{tier} must be a table')
        out[tier] = {name: _price(rates.get(name, UNKNOWN), f'prices.{tier}.{name}') for name in PRICE_FIELDS}
    if out['long'] is not None and out['long_context_above'] is None:
        raise ProfileError('A long-context tier needs prices.long_context_above')
    return out


def load_profile(name_or_path):
    """A validated Profile from providers/<name>.toml or a path."""
    path = Path(name_or_path)
    if not path.suffix:
        path = PROVIDERS / f'{name_or_path}.toml'
    data = path.read_bytes()
    raw = tomllib.loads(data.decode())
    if raw.get('schema') != SCHEMA:
        raise ProfileError(f'{path.name}: schema must be {SCHEMA}')
    request, limits, retry = (_need(raw, k, dict, path.name) for k in ('request', 'limits', 'retry'))
    usage, prices, compaction, key = (_need(raw, k, dict, path.name) for k in ('usage', 'prices', 'compaction', 'key'))
    dialect = _need(raw, 'dialect', str, 'profile')
    if dialect not in DIALECTS:
        raise ProfileError(f'dialect must be one of {DIALECTS}')
    mode = _need(compaction, 'mode', str, 'compaction')
    if mode not in COMPACTION or (dialect == 'chat' and mode != 'framework'):
        raise ProfileError(f'compaction.mode must be one of {COMPACTION}; a chat profile uses framework')
    paths = {}
    for field in USAGE_FIELDS:
        value = usage.get(field, '')
        if not isinstance(value, str):
            raise ProfileError(f'usage.{field} must be a dotted path or ""')
        paths[field] = value
    if not paths['input'] or not paths['output']:
        raise ProfileError('usage.input and usage.output are required')
    output_cap = _need(request, 'output_cap', int, 'request')
    hard_cap = _need(limits, 'input_hard_cap', int, 'limits')
    max_input = _need(limits, 'max_input', int, 'limits')
    if not 0 < hard_cap <= max_input or output_cap <= 0 or output_cap > _need(limits, 'max_output', int, 'limits'):
        raise ProfileError('Limits are inconsistent (input hard cap within max input; output cap within max output)')
    base_url = _need(raw, 'base_url', str, 'profile').rstrip('/')
    if not base_url.startswith(('https://', 'http://127.0.0.1', 'http://localhost')):
        raise ProfileError('base_url must use https (plain http only for a local fake server)')
    profile = Profile(
        name=_need(raw, 'name', str, 'profile'), path=str(path.resolve()), sha256=hashlib.sha256(data).hexdigest(),
        status=_need(raw, 'status', str, 'profile'), dialect=dialect, base_url=base_url,
        model=_need(raw, 'model', str, 'profile'), model_prefix=_need(raw, 'model_prefix', str, 'profile'),
        key_env=_need(key, 'env', str, 'key'), key_file=_need(key, 'file', str, 'key'),
        output_field=_need(request, 'output_field', str, 'request'), output_cap=output_cap,
        send_temperature=_need(request, 'send_temperature', bool, 'request'),
        send_top_p=_need(request, 'send_top_p', bool, 'request'), send_seed=_need(request, 'send_seed', bool, 'request'),
        reasoning=dict(request.get('reasoning', {})), params=dict(request.get('params', {})),
        truncation_reasons=tuple(_need(request, 'truncation_reasons', list, 'request')),
        concurrency=_need(limits, 'concurrency', int, 'limits'), token_pool=limits.get('token_pool'),
        context_window=_need(limits, 'context_window', int, 'limits'),
        max_input=max_input, input_hard_cap=hard_cap,
        request_deadline_seconds=float(_need(limits, 'request_deadline_seconds', float, 'limits')),
        idle_seconds=float(_need(limits, 'idle_seconds', float, 'limits')),
        poll_seconds=float(_need(limits, 'poll_seconds', float, 'limits')),
        resume_attempts=_need(limits, 'resume_attempts', int, 'limits'),
        poll_query=limits.get('poll_query', ''), resume_query=limits.get('resume_query', ''),
        retry_statuses=tuple(_need(retry, 'statuses', list, 'retry')),
        retry_initial=float(_need(retry, 'initial_seconds', float, 'retry')),
        retry_factor=float(_need(retry, 'factor', float, 'retry')),
        retry_max=float(_need(retry, 'max_seconds', float, 'retry')),
        retry_attempts=_need(retry, 'max_attempts', int, 'retry'),
        retry_honor_after=_need(retry, 'honor_retry_after', bool, 'retry'),
        retry_never_codes=tuple(retry.get('never_codes', [])),
        retry_wait_total_seconds=float(retry.get('wait_total_seconds',
                                                 _need(limits, 'request_deadline_seconds', float, 'limits'))),
        usage=paths, cache_write_in_input=usage.get('cache_write_in_input', UNKNOWN), prices=_prices(prices),
        compaction_mode=mode,
        compaction_threshold=_need(compaction, 'threshold', int, 'compaction'),
        compaction_pin_task=_need(compaction, 'pin_task', bool, 'compaction'),
        compaction_item_types=tuple(compaction.get('item_types', ['compaction'])), raw=raw)
    if (profile.concurrency < 1 or profile.retry_attempts < 1 or profile.request_deadline_seconds <= 0
            or profile.retry_wait_total_seconds < 0):
        raise ProfileError('concurrency, retry attempts and the request deadline must be positive')
    if profile.cache_write_in_input not in (True, False, UNKNOWN):
        raise ProfileError('usage.cache_write_in_input must be true, false or "unknown"')
    context = profile.reasoning.get('reasoning', {}).get('context') if isinstance(profile.reasoning.get('reasoning'),
                                                                                  dict) else None
    if context not in (None, 'auto', 'current_turn', 'all_turns'):
        raise ProfileError('reasoning.context must be auto, current_turn or all_turns when given')
    if profile.compaction_mode != 'framework' and not 0 < profile.compaction_threshold < profile.input_hard_cap:
        raise ProfileError('compaction.threshold must be positive and below limits.input_hard_cap')
    if profile.token_pool is not None and (type(profile.token_pool) is not int
                                           or profile.token_pool < profile.input_hard_cap + profile.output_cap):
        raise ProfileError('limits.token_pool, when given, must admit at least one full request')
    if any(k in profile.params for k in ('model', 'input', 'messages', 'instructions', profile.output_field)):
        raise ProfileError('request.params may not set the model, the input or the output cap')
    return profile


def load_key(profile):
    """The private key: the profile's environment variable, else its 0600 file. Never printed or recorded."""
    key = os.environ.get(profile.key_env, '').strip() if profile.key_env else ''
    if not key:
        path = Path(os.path.expanduser(profile.key_file)) if profile.key_file else None
        if path is None or not path.is_file() or stat.S_IMODE(path.stat().st_mode) & 0o077:
            raise ProfileError(f'Missing private API key for {profile.name} (environment variable, or a file with mode 0600)')
        key = path.read_text().strip()
    if not key or any(c.isspace() for c in key):
        raise ProfileError(f'Missing or malformed API key for {profile.name}')
    return key


def redact(value, key):
    """value with every occurrence of the key replaced by [REDACTED] (as shared_nrp_v1_19/stream_worker.py)."""
    if not key:
        return value
    if isinstance(value, str):
        return value.replace(key, '[REDACTED]')
    text = json.dumps(value, ensure_ascii=False)
    if key not in text:
        return value
    return json.loads(text.replace(key, '[REDACTED]'))
