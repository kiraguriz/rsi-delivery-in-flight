"""All official RSIAgent roles use one authenticated, accounted NRP transport.

No internal retries, alternative provider, cumulative cap, or silent partial-code
execution. A lost receipt ends the affected work as infrastructure uncertainty.
"""
import asyncio
import contextlib
import contextvars
import hashlib
import json
import threading
import time
import uuid
from pathlib import Path
from .protocol import INPUT_CAP, OUTPUT_CAP, CONTEXT_POOL, API_LANES, REQUEST_SECONDS
from .records import claim, event, encoded

_scope = contextvars.ContextVar('rsi_request_scope', default=('technical', 'unscoped', 20261026))

class InfrastructureFailure(RuntimeError):
    pass

def estimator():
    from nonsecurity_screen2.model import Estimator
    from .protocol import BASE
    root=BASE/'nonsecurity-screen2/assets/model'
    provenance=json.loads((root/'PROVENANCE.json').read_text())
    return Estimator(root/'tokenizer.json',root/'chat_template.jinja',
        tokenizer_sha256=provenance['tokenizer.json']['sha256'],
        template_sha256=provenance['chat_template.jinja']['sha256'])

@contextlib.contextmanager
def request_scope(phase, position, seed):
    token = _scope.set((phase, position, seed))
    try:
        yield
    finally:
        _scope.reset(token)

class Capacity:
    def __init__(self, guard=lambda: None):
        self.cv = threading.Condition()
        self.count = self.tokens = 0
        self.guard = guard

    @contextlib.contextmanager
    def reserve(self, tokens):
        if tokens > CONTEXT_POOL:
            raise InfrastructureFailure('Single request exceeds physical token admission pool')
        with self.cv:
            while self.count >= API_LANES or self.tokens + tokens > CONTEXT_POOL:
                self.guard(); self.cv.wait(.25)
            self.guard(); self.count += 1; self.tokens += tokens
        try:
            yield
        finally:
            with self.cv:
                self.count -= 1; self.tokens -= tokens; self.cv.notify_all()

class Backend:
    def __init__(self, sender, estimator, output, *, guard=lambda: None):
        self.sender, self.estimator, self.output = sender, estimator, Path(output)
        self.guard = guard
        self.capacity = Capacity(guard)
        self.fatal = threading.Event()

    def install(self):
        from .bootstrap import activate
        activate()
        from llm.client import install_transport
        install_transport(self.chat)

    def chat(self, model, system, user, max_tokens=OUTPUT_CAP, temperature=1.,
             reasoning_effort=None, history=None, image=None, top_p=1., **kwargs):
        from llm.client import _request_messages
        if self.fatal.is_set():
            raise InfrastructureFailure('A prior request requires reconciliation')
        self.guard()
        if not model.startswith('minimax/') or image:
            raise InfrastructureFailure('Unfrozen model or unsupported visual endpoint')
        messages = _request_messages(system, user, history=history)
        if any(not isinstance(m.get('content'), str) for m in messages):
            raise InfrastructureFailure('Multimodal content is outside this text-only deployment')
        cap = min(max_tokens, OUTPUT_CAP)
        if type(cap) is not int or cap < 1:
            raise InfrastructureFailure('Invalid per-response capacity')
        phase, position, seed = _scope.get()
        body = dict(model='minimax', messages=messages, max_tokens=cap,
                    temperature=temperature, top_p=top_p if top_p >= 0 else 1.,
                    seed=seed, n=1, stream=False,
                    chat_template_kwargs={'reasoning_effort': 'high'})
        count = self.estimator.count(messages)
        if count > INPUT_CAP or len(encoded(body)) > 2*1024*1024:
            # This is an implementation/context fit fault, never a scored failure.
            raise InfrastructureFailure('Native context folding did not fit the shared service envelope')
        request_id = uuid.uuid4().hex
        root = self.output/'requests'/request_id
        claim(root/'REQUEST.json', dict(body=body, phase=phase, position=position,
              role=model.removeprefix('minimax/'), input_reservation=count, output_reservation=cap))
        with self.capacity.reserve(count+cap):
            started = time.monotonic()
            event(self.output/'REQUESTS.jsonl', 'send', request_id=request_id, phase=phase,
                  position=position, role=model, body_sha256=hashlib.sha256(encoded(body)).hexdigest())
            try:
                response = asyncio.run(self.sender.send_request(body, REQUEST_SECONDS, request_id=request_id))
            except Exception as exc:
                self.fatal.set()
                claim(root/'OUTCOME.json', dict(state='unknown' if getattr(exc,'sent',True) else 'not_sent',
                      exception=type(exc).__name__, elapsed=time.monotonic()-started))
                raise InfrastructureFailure('No usable request receipt; do not resend') from exc
        data = response.get('body')
        if isinstance(data, str):
            try:
                data = json.loads(data)
            except ValueError:
                data = None
        # The raw response may contain private reasoning. Preserve for integrity;
        # the driver never reads it into another role, report, or memory.
        claim(root/'RECEIPT.json', response)
        if response.get('status') != 200 or not isinstance(data,dict):
            self.fatal.set()
            claim(root/'OUTCOME.json', dict(state='known_http_error', status=response.get('status')))
            raise InfrastructureFailure('Known HTTP error; preserved without replay')
        try:
            if data['model'] != 'MiniMaxAI/MiniMax-M3.1-Flash':
                raise ValueError('model identity')
            usage = data['usage']
            for key in ('prompt_tokens','completion_tokens'):
                if type(usage[key]) is not int or usage[key] < 0:
                    raise ValueError('usage')
            choice = data['choices'][0]
            text = choice['message'].get('content') or ''
            finish = choice['finish_reason']
            if not isinstance(text,str):
                raise ValueError('content')
        except (KeyError,IndexError,TypeError,ValueError) as exc:
            self.fatal.set()
            claim(root/'OUTCOME.json', dict(state='invalid_receipt'))
            raise InfrastructureFailure('Invalid model/usage receipt; retained for review') from exc
        claim(root/'OUTCOME.json', dict(state='known', usage=usage, finish_reason=finish,
              phase=phase, position=position, role=model, elapsed=time.monotonic()-started))
        if finish == 'length':
            # Native parser receives no truncated program. The next ordinary turn
            # sees this transport notice and can issue a shorter complete action.
            return ('The previous completion was cut by the per-response service envelope. '
                    'No program or final action from it was executed. Send a shorter, '
                    'complete action; your task and environment remain active.')
        if finish != 'stop':
            raise InfrastructureFailure('Unsupported finish reason: '+str(finish))
        return text
