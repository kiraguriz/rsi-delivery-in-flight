"""Stdlib-only native Messages client. No key, prompt, tool argument or thinking is logged.

New experiments on either line import this module. Existing frozen Responses-only
transports are intentionally not patched. Every actual HTTP attempt has a durable
reservation BEFORE sending. Broken/truncated streams never trigger a replay.
"""
import copy
import dataclasses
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

from .accounting import BudgetError, Ledger, usage_cost

DEFAULT_CONFIG = Path(__file__).with_name('haiku-5-5.toml')


class ClaudeError(RuntimeError):
    def __init__(self, outcome, request_id=None, status=None):
        super().__init__(f'Claude request {outcome}; receipt={request_id}; HTTP={status}')
        self.outcome, self.request_id, self.status = outcome, request_id, status


def load_config(path=DEFAULT_CONFIG):
    data = Path(path).read_bytes()
    cfg = tomllib.loads(data.decode())
    if cfg.get('schema') != 'research-claude/1' or cfg.get('base_url') != 'https://api.anthropic.com/v1':
        raise ValueError('This configuration requires the official Claude Platform endpoint')
    for k in ('max_output_tokens', 'context_window', 'input_hard_cap'):
        if type(cfg.get(k)) is not int or cfg[k] <= 0:
            raise ValueError('Invalid model limits')
    if cfg['input_hard_cap'] + cfg['max_output_tokens'] > cfg['context_window']:
        raise ValueError('Input plus output exceeds the context window')
    if cfg['effort'] not in ('low', 'medium', 'high', 'xhigh', 'max'):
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
            raise ValueError('Set ANTHROPIC_API_KEY or create the configured private key file with mode 0600')
        value = path.read_text().strip()
    if not value or any(c.isspace() for c in value):
        raise ValueError('Missing or malformed Claude Platform API key')
    return value


def _redact(value, key):
    if isinstance(value, str):
        return value.replace(key, '[REDACTED]')
    if isinstance(value, list):
        return [_redact(item, key) for item in value]
    if isinstance(value, dict):
        return {name: _redact(item, key) for name, item in value.items()}
    return value


def native_tools(functions):
    """Convert shared Responses function schemas without changing tool names or arguments."""
    out = []
    for spec in functions:
        if spec.get('type') != 'function':
            raise ValueError('Only client-side function tools are supported')
        tool = dict(name=spec['name'], description=spec.get('description', ''),
                    input_schema=copy.deepcopy(spec['parameters']))
        if 'strict' in spec:
            tool['strict'] = spec['strict']
        out.append(tool)
    return out


@dataclasses.dataclass
class Result:
    request_id: str
    receipt: dict
    message: dict = dataclasses.field(repr=False)

    @property
    def text(self):
        return ''.join(b['text'] for b in self.message['content'] if b['type'] == 'text')

    @property
    def tool_calls(self):
        if self.message['stop_reason'] != 'tool_use' or (self.message.get('stop_details') or {}).get('type') == 'refusal':
            return []
        return [copy.deepcopy(b) for b in self.message['content'] if b['type'] == 'tool_use']

    def assistant_message(self):
        """Carry the complete signed content unchanged, within the SAME Claude account."""
        return dict(role='assistant', content=copy.deepcopy(self.message['content']))

    def function_output(self):
        """Input for the existing shared native_tools.decode; no private thinking."""
        if self.message['stop_reason'] != 'tool_use' or (self.message.get('stop_details') or {}).get('type') == 'refusal':
            raise ValueError('Only a complete tool_use turn may be decoded as a framework action')
        out = []
        for b in self.tool_calls:
            out.append(dict(type='function_call', name=b['name'], call_id=b['id'], status='completed',
                            arguments=json.dumps(b['input'], ensure_ascii=False)))
        return out


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def _interrupt(response):
    # Shutting down the socket wakes a read in another thread. close() on a
    # buffered response may wait for that same read's lock instead.
    sock = getattr(getattr(getattr(response, 'fp', None), 'raw', None), '_sock', None)
    if sock is not None:
        try:
            sock.shutdown(2)
        except OSError:
            pass


def _events(response, deadline, clock):
    data, size = [], 0
    for raw in response:
        if clock() >= deadline:
            raise TimeoutError('Request deadline')
        size += len(raw)
        if size > 64 * 1024 * 1024:
            raise ValueError('Response stream exceeds the size limit')
        line = raw.decode('utf-8').rstrip('\r\n')
        if line.startswith('data:'):
            data.append(line[5:].lstrip())
        elif not line and data:
            yield json.loads('\n'.join(data))
            data = []


def assemble(events):
    """Require the complete native lifecycle, including final usage and tool JSON."""
    message, blocks, fragments, opened = None, {}, {}, set()
    final_usage = False
    for event in events:
        typ = event.get('type')
        if typ == 'error':
            raise ValueError('Provider reported a stream error')
        if typ == 'message_start':
            if message is not None:
                raise ValueError('Duplicate message_start')
            message = copy.deepcopy(event['message'])
        elif typ == 'content_block_start':
            index = event['index']
            if index in blocks or message is None:
                raise ValueError('Invalid block start')
            blocks[index] = copy.deepcopy(event['content_block'])
            opened.add(index)
        elif typ == 'content_block_delta':
            index, delta = event['index'], event['delta']
            if index not in opened:
                raise ValueError('Delta outside an open block')
            block = blocks[index]
            field = {'text_delta': 'text', 'thinking_delta': 'thinking', 'signature_delta': 'signature',
                     'compaction_delta': 'content'}.get(delta['type'])
            if delta['type'] == 'input_json_delta':
                fragments[index] = fragments.get(index, '') + delta['partial_json']
            elif field:
                block[field] = block.get(field, '') + delta[field]
            else:
                # Fail closed on content that cannot be preserved faithfully.
                raise ValueError('Unsupported content delta')
        elif typ == 'content_block_stop':
            index = event['index']
            if index not in opened:
                raise ValueError('Invalid block stop')
            if index in fragments:
                value = json.loads(fragments[index])
                if not isinstance(value, dict):
                    raise ValueError('Tool input must be an object')
                blocks[index]['input'] = value
            opened.remove(index)
        elif typ == 'message_delta':
            if message is None:
                raise ValueError('Delta before message_start')
            message.update(event['delta'])
            if 'usage' in event:
                message.setdefault('usage', {}).update(event['usage'])
                final_usage = True
        elif typ == 'message_stop':
            if message is None or opened or not final_usage or not message.get('stop_reason'):
                raise ValueError('Incomplete message lifecycle')
            if sorted(blocks) != list(range(len(blocks))):
                raise ValueError('Non-contiguous content blocks')
            message['content'] = [blocks[i] for i in sorted(blocks)]
            return message
        # Ignore ping and future metadata events, never concatenate their content.
    raise ValueError('Stream ended before message_stop')


class ClaudeClient:
    def __init__(self, *, run_id, line, budget_usd, max_requests, max_tokens, max_seconds,
                 config=DEFAULT_CONFIG, ledger_path=None, opener=None, sleep=time.sleep, clock=time.time):
        self.cfg = load_config(config)
        self.run_id, self.line, self.sleep, self.clock = run_id, line, sleep, clock
        self.ledger = Ledger(ledger_path or self.cfg['budget']['ledger_file'], self.cfg['budget'], clock=clock)
        self.deadline = self.ledger.register(run_id, line, budget_usd, max_requests, max_tokens,
                                             max_seconds, self.cfg['sha256'])
        self.opener = opener or urllib.request.build_opener(_NoRedirect)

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
                       'accept': 'text/event-stream' if stream else 'application/json'}
            workspace = os.environ.get(cfg['key']['workspace_env'], '').strip()
            if workspace:
                headers['anthropic-workspace-id'] = workspace
            req = urllib.request.Request(cfg['base_url'] + path, data=request_data,
                                         headers=headers, method='POST')
            deadline = min(self.deadline, started + transport['timeout_seconds'])
            receipt = dict(request_id=request_id, run_id=self.run_id, line=self.line, operation=path,
                           profile_sha256=cfg['sha256'], model=cfg['model'], attempt=attempt + 1,
                           reservation_usd=risk, reservation_tokens=token_risk)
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
                          'cache_creation_input_tokens', 'cache_creation', 'service_tier')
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

    def generate(self, *, messages, system='', tools=None, max_output_tokens=None):
        cfg = self.cfg
        cap = cfg['max_output_tokens'] if max_output_tokens is None else max_output_tokens
        if type(cap) is not int or not 1 <= cap <= cfg['max_output_tokens']:
            raise ValueError('Output limit must be within the configured model limit')
        if not isinstance(messages, list) or not messages:
            raise ValueError('Pass native Claude messages, including complete signed assistant content')
        body = dict(model=cfg['model'], messages=copy.deepcopy(messages), system=copy.deepcopy(system),
                    thinking={'type': 'adaptive'}, output_config={'effort': cfg['effort']})
        if tools:
            if any(t.get('type', 'custom') != 'custom' for t in tools):
                raise ValueError('This experiment transport supports client-side tools only')
            body['tools'] = copy.deepcopy(tools)
            body['tool_choice'] = {'type': 'auto', 'disable_parallel_tool_use': True}
        count_body = copy.deepcopy(body)
        # Count tokens accepts thinking/output_config/tools, but no max_tokens/stream.
        count = self._request('/messages/count_tokens', count_body)
        if count > min(cfg['input_hard_cap'], cfg['context_window'] - cap):
            raise ClaudeError('input_limit_before_generation')
        body.update(max_tokens=cap, stream=True, service_tier=cfg['service_tier'])
        return self._request('/messages', body, stream=True)
