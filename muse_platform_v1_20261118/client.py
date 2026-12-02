"""Muse through its Messages format. The Haiku client (claude_platform_v1.client) with Muse's endpoint, key, prices and
ledger; its rules are kept: every HTTP attempt has a durable reservation before it is sent, a request without a known
result stays held at its reservation, nothing is sent again after an ambiguous delivery (only an explicit 429), and no
key, prompt, tool argument or thinking is logged.

What differs from the Haiku client:
- the profile (muse-ember-1-0.toml): endpoint, key file, prices with one cache-write rate, the long rates above
  200,000 input tokens, the user's ceiling of $140 on its own ledger;
- no workspace or beta header;
- compaction is not offered (the provider's Messages endpoint was not shown to take it);
- the receipt keeps output_tokens_details (the thinking share of the output).
"""
import copy
import hashlib
import json
import math
import os
import stat
import threading
import time
import tomllib
import urllib.error
import urllib.request
from pathlib import Path

from claude_platform_v1.accounting import BudgetError, Ledger  # noqa: F401  (BudgetError is part of the interface)
from claude_platform_v1.client import ClaudeError, Result, _NoRedirect, _events, _interrupt, _redact, assemble
from .accounting import usage_cost

DEFAULT_CONFIG = Path(__file__).with_name('muse-ember-1-0.toml')
BASE_URL = 'https://api.meta.ai/v1'
EFFORTS = ('minimal', 'low', 'medium', 'high', 'xhigh', 'max')
ERROR_TYPES = ('rate_limit_error', 'authentication_error', 'permission_error', 'invalid_request_error',
               'not_found_error', 'billing_error', 'overloaded_error', 'api_error')


def load_config(path=DEFAULT_CONFIG):
    data = Path(path).read_bytes()
    cfg = tomllib.loads(data.decode())
    if cfg.get('schema') != 'research-muse/1' or cfg.get('base_url') != BASE_URL:
        raise ValueError('This configuration requires the official Meta Model API endpoint')
    for k in ('max_output_tokens', 'context_window', 'input_hard_cap'):
        if type(cfg.get(k)) is not int or cfg[k] <= 0:
            raise ValueError('Invalid model limits')
    if cfg['input_hard_cap'] + cfg['max_output_tokens'] > cfg['context_window']:
        raise ValueError('Input plus output exceeds the context window')
    if cfg['effort'] not in EFFORTS:
        raise ValueError('Invalid effort')
    if (not math.isfinite(cfg['budget']['ceiling_usd']) or cfg['budget']['ceiling_usd'] <= 0
            or cfg['transport']['retry_attempts'] < 1):
        raise ValueError('Invalid budget/retry policy')
    cfg['sha256'] = hashlib.sha256(data).hexdigest()
    return cfg


def _key(cfg):
    value = os.environ.get(cfg['key']['env'], '').strip()
    if not value:
        path = Path(cfg['key']['file']).expanduser()
        if path.is_symlink() or not path.is_file() or stat.S_IMODE(path.stat().st_mode) & 0o077:
            raise ValueError('Set ' + cfg['key']['env'] + ' or create the configured private key file with mode 0600')
        value = path.read_text().strip()
    if not value or any(c.isspace() for c in value):
        raise ValueError('Missing or malformed Muse API key')
    return value


def reservation(cfg, max_tokens):
    """What one generation request is held at before it is sent: a full context at the dearest input rate plus its
    whole output at the long rate. A conservative risk, not a claim about use."""
    rates = cfg['prices']['long']
    dearest = max(rates[k] for k in ('input', 'cache_read', 'cache_write'))
    return ((cfg['context_window'] * dearest + max_tokens * rates['output']) / cfg['prices']['per_tokens'],
            cfg['context_window'] + max_tokens)


class MuseClient:
    def __init__(self, *, run_id, line, budget_usd, max_requests, max_tokens, max_seconds,
                 config=DEFAULT_CONFIG, ledger_path=None, opener=None, sleep=time.sleep, clock=time.time):
        self.cfg = load_config(config)
        self.run_id, self.line, self.sleep, self.clock = run_id, line, sleep, clock
        self.ledger = Ledger(ledger_path or self.cfg['budget']['ledger_file'], self.cfg['budget'], clock=clock)
        self.deadline = self.ledger.register(run_id, line, budget_usd, max_requests, max_tokens,
                                             max_seconds, self.cfg['sha256'])
        self.opener = opener or urllib.request.build_opener(_NoRedirect)

    def _body(self, messages, system, tools):
        body = dict(model=self.cfg['model'], messages=copy.deepcopy(messages), system=copy.deepcopy(system),
                    thinking={'type': 'adaptive'}, output_config={'effort': self.cfg['effort']})
        if tools:
            if any(t.get('type', 'custom') != 'custom' for t in tools):
                raise ValueError('This experiment transport supports client-side tools only')
            body['tools'] = copy.deepcopy(tools)
            body['tool_choice'] = {'type': 'auto', 'disable_parallel_tool_use': True}
        return body

    def count(self, *, messages, system='', tools=None):
        """The provider's own count of a request's input. In the validation it was the billed input plus a constant
        140 tokens, with and without a tool: an upper bound of what is billed, not the billed input itself."""
        return self._request('/messages/count_tokens', self._body(messages, system, tools))

    def compact(self, **kwargs):
        raise ClaudeError('compaction_unsupported')

    def generate(self, *, messages, system='', tools=None, max_output_tokens=None):
        cfg = self.cfg
        cap = cfg['max_output_tokens'] if max_output_tokens is None else max_output_tokens
        if type(cap) is not int or not 1 <= cap <= cfg['max_output_tokens']:
            raise ValueError('Output limit must be within the configured model limit')
        if not isinstance(messages, list) or not messages:
            raise ValueError('Pass native messages, including the complete assistant content of earlier turns')
        body = self._body(messages, system, tools)
        # Token counting takes thinking/output_config/tools, but no max_tokens/stream.
        count = self._request('/messages/count_tokens', copy.deepcopy(body))
        if count > min(cfg['input_hard_cap'], cfg['context_window'] - cap):
            raise ClaudeError('input_limit_before_generation')
        body.update(max_tokens=cap, stream=True, service_tier=cfg['service_tier'])
        return self._request('/messages', body, stream=True)

    def _request(self, path, body, *, stream=False):
        cfg, started = self.cfg, self.clock()
        request_data = json.dumps(body, ensure_ascii=False, allow_nan=False).encode()
        private_key = _key(cfg)  # Load before reserving; never put it in a receipt/exception.
        transport = cfg['transport']
        generation = path == '/messages'
        risk, token_risk = reservation(cfg, body.get('max_tokens', 0)) if generation else (0.0, 0)
        for attempt in range(transport['retry_attempts']):
            request_id = self.ledger.reserve(self.run_id, path, risk, token_risk)
            settled = False
            headers = {'Authorization': 'Bearer ' + private_key, 'anthropic-version': cfg['api_version'],
                       'content-type': 'application/json',
                       'accept': 'text/event-stream' if stream else 'application/json'}
            req = urllib.request.Request(cfg['base_url'] + path, data=request_data, headers=headers, method='POST')
            deadline = min(self.deadline, started + transport['timeout_seconds'])
            receipt = dict(request_id=request_id, run_id=self.run_id, line=self.line, operation=path,
                           provider='muse', profile_sha256=cfg['sha256'], model=cfg['model'], attempt=attempt + 1,
                           effort=(body.get('output_config') or {}).get('effort'),
                           reservation_usd=risk, reservation_tokens=token_risk,
                           request_kind='message' if generation else 'count')

            def settle(state, **usage):
                self.ledger.finish(request_id, state, _redact(receipt, private_key), **usage)
            try:
                watchdog = None
                try:
                    response = self.opener.open(req, timeout=max(0.001, min(transport['idle_seconds'],
                                                                          deadline - self.clock())))
                except urllib.error.HTTPError as exc:
                    response = exc
                watchdog = threading.Timer(max(0.001, deadline - self.clock()), _interrupt, args=(response,))
                watchdog.daemon = True
                watchdog.start()
                with response:
                    status = response.status
                    receipt.update(http_status=status, provider_request_id=(
                        response.headers.get('request-id') or response.headers.get('x-request-id')))
                    if status != 200:
                        raw = response.read(65536)
                        try:
                            code = json.loads(raw).get('error', {}).get('type')
                        except (ValueError, AttributeError):
                            code = None
                        receipt['error_type'] = code if code in ERROR_TYPES else None
                        unknown = status >= 500 or status in (408, 409)
                        settle('unknown' if unknown else 'rejected',
                               usd=None if unknown else 0.0, tokens=None if unknown else 0)
                        settled = True
                        if status == 429 and attempt + 1 < transport['retry_attempts']:
                            delay = min(transport['retry_max_seconds'],
                                        transport['retry_initial_seconds'] * 2 ** attempt)
                            try:
                                delay = max(delay, float(response.headers.get('retry-after', 0)))
                            except ValueError:
                                pass
                            if not math.isfinite(delay) or self.clock() + delay >= deadline:
                                raise ClaudeError('rate_limit_deadline', request_id, status)
                            self.sleep(delay)
                            continue
                        raise ClaudeError('unknown' if unknown else 'rejected', request_id, status)
                    if stream:
                        message = assemble(_events(response, deadline, self.clock))
                    else:
                        message = json.loads(response.read(1024 * 1024))
            except ClaudeError:
                raise
            except (Exception, KeyboardInterrupt):
                # Includes malformed 200, EOF, connect timeout and stopped reads.
                # No private request/response content enters the stored error.
                if settled:
                    raise ClaudeError('stopped_before_retry', request_id) from None
                receipt['outcome'] = 'unknown'
                settle('unknown')
                raise ClaudeError('unknown', request_id) from None
            finally:
                if watchdog is not None:
                    watchdog.cancel()
            receipt['elapsed_seconds'] = round(self.clock() - started, 3)
            if not generation:
                value = message.get('input_tokens') if isinstance(message, dict) else None
                if type(value) is not int or value < 0:
                    settle('unknown')
                    raise ClaudeError('invalid_token_count', request_id)
                receipt['counted_input_tokens'] = value
                settle('known', usd=0.0, tokens=0)
                return value
            raw_usage = message.get('usage')
            raw_usage = raw_usage if isinstance(raw_usage, dict) else {}
            cost = usage_cost(raw_usage, cfg['prices']) if message.get('model') == cfg['model'] else None
            # Pick only usage fields, never forward arbitrary response dictionaries.
            usage_keys = ('input_tokens', 'output_tokens', 'cache_read_input_tokens',
                          'cache_creation_input_tokens', 'output_tokens_details', 'service_tier')
            receipt.update(provider_message_id=message.get('id'), response_model=message.get('model'),
                           stop_reason=message.get('stop_reason'),
                           usage={k: copy.deepcopy(raw_usage[k]) for k in usage_keys if k in raw_usage},
                           cost=cost)
            # Defence against an API accidentally reflecting credentials in metadata.
            receipt = _redact(receipt, private_key)
            settle('known' if cost else 'known_missing_usage',
                   usd=cost['estimated_usd'] if cost else None,
                   tokens=cost['total_tokens'] if cost else None)
            if message.get('model') != cfg['model']:
                raise ClaudeError('unexpected_model', request_id, 200)
            return Result(request_id, receipt, message)
        raise ClaudeError('retry_limit')
