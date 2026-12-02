"""Foreground Responses only: durable reservations, bounded streams, no replay."""
import copy
import contextvars
import hashlib
import dataclasses
import json
import sqlite3
from pathlib import Path
import threading
import time

from claude_platform_v1.accounting import Ledger
from model_providers_v2 import responses, usage
from model_providers_v2.http import Client as HTTPClient, Broken, NotSent
from model_providers_v2.profile import load_profile, load_key
from rsiagent_return_v3.records import claim

ROUTE=contextvars.ContextVar('v24_cpa_public_route',default=None)


DEFAULT_PROFILE = Path(__file__).resolve().parent/'luna-cpa.toml'


def private_claim(path, value):
    path=Path(path);path.parent.mkdir(parents=True,exist_ok=True,mode=0o700)
    claim(path,value)
    path.chmod(0o600)


class CPAError(RuntimeError):
    def __init__(self, outcome, request_id=None):
        super().__init__(f'CPA request {outcome}; receipt={request_id}')
        self.outcome, self.request_id = outcome, request_id


class KnownIncompleteAssessment(CPAError):
    """A settled target-generation response ends this exam without a score/retry."""
    def __init__(self, request_id, position):
        super().__init__('known_incomplete_assessment', request_id)
        self.position = position


def estimate(body):
    """Conservative visible-input bound, NOT an official token count.

    One token per UTF-8 JSON byte plus 8192 for upstream framing/instructions.
    Opaque reasoning is deliberately overcounted; no tokenizer dependency.
    """
    return len(json.dumps(body, ensure_ascii=False, allow_nan=False).encode()) + 8192


@dataclasses.dataclass
class Result:
    request_id: str
    receipt: dict
    response: dict = dataclasses.field(repr=False)

    @property
    def output(self):
        return copy.deepcopy(self.response['output'])

    @property
    def text(self):
        return ''.join(p.get('text', '') for x in self.output if x.get('type') == 'message'
                       for p in x.get('content', []) if p.get('type') == 'output_text')


class Client:
    def __init__(self, *, run_id, line, budget_usd, max_requests, max_tokens, max_seconds,
                 profile=DEFAULT_PROFILE, ledger_path=None, http=None, clock=time.time, output=None,
                 attach=False, admission=None, guard=lambda:None):
        self.output = Path(output) if output else None
        self.profile = load_profile(profile)
        p = self.profile
        if (p.model != 'gpt-6-luna' or p.base_url != 'http://localhost:8317/v1'
                or p.compaction_mode != 'framework' or p.background):
            raise ValueError('CPA route requires its dedicated foreground Luna profile')
        self.cfg = dict(max_output_tokens=p.output_cap)
        self.clock, self.run_id, self.line = clock, run_id, line
        budget = p.raw['budget']
        self.ledger = Ledger(ledger_path or budget['ledger_file'], budget, clock=clock)
        self.admission, self.guard = admission, guard
        if attach:
            # The parent registered exactly one durable identity. Children attach
            # to its original deadline and never create/refresh their own budget.
            with sqlite3.connect(self.ledger.path.resolve().as_uri()+'?mode=ro', uri=True) as db:
                old=db.execute('SELECT * FROM runs WHERE id=?',(run_id,)).fetchone()
            if (not old or old[1:5] != (line,budget_usd,max_requests,max_tokens)
                    or old[6] != p.sha256 or old[5] <= clock()):
                raise ValueError('Worker must attach to the unchanged live parent budget')
            self.deadline=old[5]
        else:
            self.deadline = self.ledger.register(run_id, line, budget_usd, max_requests, max_tokens,
                                                 max_seconds, p.sha256)
        self.http = http

    def body(self, system, items, tools=None, *, cache_key=None):
        p = self.profile
        body = dict(model=p.model, instructions=system, input=copy.deepcopy(items),
                    reasoning=copy.deepcopy(p.reasoning['reasoning']), store=False, stream=True,
                    include=['reasoning.encrypted_content'])
        if cache_key is not None:
            if not isinstance(cache_key, str) or not cache_key.startswith('prompt-cache-v1:') or len(cache_key) != 80:
                raise ValueError('Expected a deterministic opaque CPA session key')
            body['prompt_cache_key'] = cache_key
        if tools:
            body.update(tools=copy.deepcopy(tools), tool_choice='required', parallel_tool_calls=False)
        return body

    def generate(self, *, system, items, tools=None, operation='generation', cache_key=None):
        # One semaphore is supplied by the parent to every spawned stage/flow.
        # Waiting for an unused API lane is admission, not a resend of a request.
        self.guard()
        held=False;release=True
        if self.admission is not None:
            while not self.admission.acquire(timeout=.2):
                self.guard()
            held=True
        try:
            self.guard()
            return self._generate(system=system,items=items,tools=tools,
                                  operation=operation,cache_key=cache_key)
        except BaseException as exc:
            # The shared ledger already holds unknown calls as occupied lanes.
            # Keep the matching semaphore token held too; no automatic expiry.
            if not isinstance(exc,CPAError) or exc.outcome=='unknown':release=False
            raise
        finally:
            if held and release:self.admission.release()

    def _generate(self, *, system, items, tools=None, operation='generation', cache_key=None):
        p = self.profile
        body = self.body(system, items, tools, cache_key=cache_key)
        bound = estimate(body)
        if bound > p.input_hard_cap:
            raise CPAError('local_input_bound_exceeded')
        # CPA does not enforce max_output_tokens. Always reserve the full model
        # maximum, including for a short summary or calibration response.
        token_risk = p.context_window + p.output_cap
        rates = p.prices['long']
        risk = (p.context_window * max(rates['input'], rates['cached_input'], rates['cache_write'] or 0)
                + p.output_cap * rates['output']) / p.prices['per_tokens']
        http = self.http or HTTPClient(p.base_url, load_key(p))
        request_id = self.ledger.reserve(self.run_id, operation, risk, token_risk)
        receipt = dict(request_id=request_id, run_id=self.run_id, line=self.line,
                       operation=operation, endpoint='/responses', model=p.model,
                       profile_sha256=p.sha256, input_bound=bound, input_count_source='utf8_json_bound_plus_8192',
                       reservation_tokens=token_risk, reservation_usd=risk, retry_allowed=False,
                       cash_status='unknown_subscription_charge', output_cap_enforced=False,
                       cache_session_sha256=hashlib.sha256(cache_key.encode()).hexdigest() if cache_key else None)
        route=dict(ROUTE.get() or {})
        receipt.update({k:route[k] for k in ('lane','phase','position','framework_role') if k in route})
        started, settled, stream, timer, wire_started = self.clock(), False, None, None, False
        try:
            if self.output:
                private_claim(self.output/'requests'/request_id/'ROUTE.json',dict(request_id=request_id,**route))
                private_claim(self.output/'requests'/request_id/'HTTP_REQUEST.json', body)
            remaining = min(p.request_deadline_seconds, self.deadline - self.clock())
            if remaining <= 0:
                raise NotSent('Run deadline reached before sending')
            try:self.guard()
            except Exception as exc:
                raise NotSent('Run stopped before model send') from exc
            wire_started=True
            stream = http.call('POST', '/responses', body, timeout=remaining, stream=True)
            receipt['http_status'] = stream.status
            if stream.status != 200:
                ambiguous = stream.status in (408, 409) or stream.status >= 500
                self.ledger.finish(request_id, 'unknown' if ambiguous else 'rejected', receipt,
                                   usd=None if ambiguous else 0.0, tokens=None if ambiguous else 0)
                settled = True
                raise CPAError('unknown' if ambiguous else 'rejected', request_id)
            if not hasattr(stream, 'events'):
                raise Broken('Expected a Responses event stream')
            timer = threading.Timer(max(.001, min(remaining, self.deadline-self.clock())), stream.interrupt)
            timer.daemon = True
            timer.start()
            events = responses.Events()
            for item in stream.events():
                events.feed(item)
                if events.terminal is not None:
                    break
            if events.terminal is None:
                raise Broken('Stream ended before terminal response')
            response = events.final()
            if self.output:
                private_claim(self.output/'requests'/request_id/'RECEIPT.json', response)
            raw = response.get('usage')
            receipt.update(response_id=response.get('id'), response_model=response.get('model'),
                           response_status=response.get('status'), elapsed_seconds=round(self.clock()-started, 3),
                           usage=copy.deepcopy(raw), stream_events=events.count)
            normalized = cost = None
            try:
                normalized = usage.normalize(raw, p.usage, cache_write_in_input=p.cache_write_in_input)
                cost = usage.cash(normalized, p.prices)
            except usage.UsageError:
                pass
            complete_cost = cost is not None and cost['amount'] is not None
            receipt.update(normalized_usage=normalized, cost=cost)
            self.ledger.finish(request_id, 'known' if complete_cost else 'known_missing_usage', receipt,
                               usd=cost['amount'] if complete_cost else None,
                               tokens=normalized['input']+normalized['output'] if normalized else None)
            settled = True
            if not complete_cost:
                raise CPAError('missing_usage', request_id)
            if (isinstance(response.get('model'), str) and response['model'].startswith(p.model_prefix)
                    and response.get('status') == 'incomplete' and not response.get('error')
                    and normalized['input'] <= p.input_hard_cap and normalized['output'] <= p.output_cap
                    and operation == 'generation' and route.get('phase') == 'assessment'
                    and route.get('framework_role') == 'target' and route.get('position')):
                # The full known usage was committed above. Never decode this
                # output, grade it, resend it or resume its failed native chain.
                raise KnownIncompleteAssessment(request_id, route['position'])
            if (not isinstance(response.get('model'), str) or not response['model'].startswith(p.model_prefix)
                    or response.get('status') != 'completed' or response.get('error')):
                raise CPAError('known_unusable_response', request_id)
            if normalized['input'] > p.input_hard_cap or normalized['output'] > p.output_cap:
                raise CPAError('observed_model_limit_exceeded', request_id)
            if not isinstance(response.get('output'), list):
                raise CPAError('invalid_output', request_id)
            return Result(request_id, receipt, response)
        except BaseException as exc:
            if not settled:
                not_sent = not wire_started or isinstance(exc, NotSent)
                self.ledger.finish(request_id, 'rejected' if not_sent else 'unknown',
                                   dict(receipt, failure_type=type(exc).__name__, provably_not_sent=not_sent),
                                   usd=0.0 if not_sent else None, tokens=0 if not_sent else None)
            if isinstance(exc, (CPAError, KeyboardInterrupt)):
                raise
            raise CPAError('not_sent' if not wire_started or isinstance(exc, NotSent) else 'unknown', request_id) from None
        finally:
            if timer:
                timer.cancel()
            if hasattr(stream, 'close'):
                stream.close()
            if self.output:
                private_claim(self.output/'requests'/request_id/'CLIENT_RECEIPT.json', self.ledger.receipt(request_id))

