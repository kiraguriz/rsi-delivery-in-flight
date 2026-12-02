"""Native on-demand compaction with iteration-aware accounting; v1 remains frozen."""
import copy
import json
import math
import os
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

from claude_platform_v1.client import (ClaudeClient as BaseClient, ClaudeError, Result,
    _key, _redact, _interrupt, _events, assemble)
from .accounting import usage_cost

DEFAULT_CONFIG = Path(__file__).with_name('haiku-5-5.toml')


class ClaudeClient(BaseClient):
    def __init__(self, **kwargs):
        kwargs.setdefault('config', DEFAULT_CONFIG)
        super().__init__(**kwargs)

    def count(self, *, messages, system='', tools=None):
        return self._request('/messages/count_tokens', self._body(messages, system, tools))

    def _body(self, messages, system, tools):
        body = dict(model=self.cfg['model'], messages=copy.deepcopy(messages), system=copy.deepcopy(system),
                    thinking={'type': 'adaptive'}, output_config={'effort': self.cfg['effort']})
        if tools:
            body['tools'] = copy.deepcopy(tools)
            body['tool_choice'] = {'type': 'auto', 'disable_parallel_tool_use': True}
        return body

    def compact(self, *, messages, system='', tools=None, max_output_tokens=None):
        # No unresolved tool call may be summarized. Keep that complete assistant
        # turn outside the prefix instead (CompactMixin does this).
        pending = set()
        for message in messages:
            for block in message['content'] if isinstance(message['content'], list) else []:
                if block.get('type') == 'tool_use':
                    pending.add(block['id'])
                elif block.get('type') == 'tool_result':
                    if block['tool_use_id'] not in pending:
                        raise ValueError('Unmatched tool result in compaction prefix')
                    pending.remove(block['tool_use_id'])
        if not messages or pending:
            raise ValueError('Compaction requires nonempty history with no open tool calls')
        cap = self.cfg['compaction']['max_output_tokens'] if max_output_tokens is None else max_output_tokens
        if type(cap) is not int or not 1 <= cap <= self.cfg['max_output_tokens']:
            raise ValueError('Invalid compaction output cap')
        body = self._body(messages, system, tools)
        counted = self._request('/messages/count_tokens', body)
        if counted > min(self.cfg['input_hard_cap'], self.cfg['context_window'] - cap):
            raise ClaudeError('compaction_input_limit')
        body.update(compaction={'type': 'summarize'}, max_tokens=cap, stream=True,
                    service_tier=self.cfg['service_tier'])
        return self._request('/messages', body, stream=True)

    def _request(self, path, body, *, stream=False):
        cfg, started = self.cfg, self.clock()
        request_data = json.dumps(body, ensure_ascii=False, allow_nan=False).encode()
        private_key = _key(cfg)  # Load before reserving; never put it in a receipt/exception.
        transport = cfg['transport']
        generation = path == '/messages'
        # Full-context, most expensive tier, 1h writes (if callers explicitly use
        # caching) and full output: conservative risk, NOT claimed actual use.
        rates = cfg['prices']['long']
        max_input_price = max(rates[k] for k in ('input', 'cache_read', 'cache_write_5m', 'cache_write_1h'))
        risk = ((cfg['context_window'] * max_input_price + body.get('max_tokens', 0) * rates['output'])
                / cfg['prices']['per_tokens']) if generation else 0.0
        token_risk = cfg['context_window'] + body.get('max_tokens', 0) if generation else 0
        for attempt in range(transport['retry_attempts']):
            request_id = self.ledger.reserve(self.run_id, path, risk, token_risk)
            settled = False
            headers = {'Authorization': 'Bearer ' + private_key, 'anthropic-version': cfg['api_version'],
                       'content-type': 'application/json',
                       'anthropic-beta': cfg['compaction']['beta_header'],
                       'accept': 'text/event-stream' if stream else 'application/json'}
            workspace = os.environ.get(cfg['key']['workspace_env'], '').strip()
            if workspace:
                headers['anthropic-workspace-id'] = workspace
            req = urllib.request.Request(cfg['base_url'] + path, data=request_data,
                                         headers=headers, method='POST')
            deadline = min(self.deadline, started + transport['timeout_seconds'])
            receipt = dict(request_id=request_id, run_id=self.run_id, line=self.line, operation=path,
                           profile_sha256=cfg['sha256'], model=cfg['model'], attempt=attempt + 1,
                           reservation_usd=risk, reservation_tokens=token_risk,
                           request_kind='compaction' if 'compaction' in body else 'message' if generation else 'count')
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
                    receipt.update(http_status=status, provider_request_id=response.headers.get('request-id'))
                    if status != 200:
                        raw = response.read(65536)
                        try:
                            code = json.loads(raw).get('error', {}).get('type')
                        except (ValueError, AttributeError):
                            code = None
                        receipt['error_type'] = code if code in (
                            'rate_limit_error', 'authentication_error', 'permission_error', 'invalid_request_error',
                            'not_found_error', 'billing_error', 'overloaded_error', 'api_error') else None
                        unknown = status >= 500 or status in (408, 409)
                        settle('unknown' if unknown else 'rejected',
                               usd=None if unknown else 0.0, tokens=None if unknown else 0)
                        settled = True
                        if status == 429 and code == 'rate_limit_error' and attempt + 1 < transport['retry_attempts']:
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
                          'cache_creation_input_tokens', 'cache_creation', 'service_tier', 'iterations')
            receipt.update(provider_message_id=message.get('id'), response_model=message.get('model'),
                           stop_reason=message.get('stop_reason'),
                           usage={k: copy.deepcopy(raw_usage[k]) for k in usage_keys if k in (raw_usage or {})},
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
