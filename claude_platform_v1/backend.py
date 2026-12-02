"""Framework-native Claude bridge shared by both research routes.

The public transcript remains the framework's text/action JSON. Native signed
blocks live only in private, mode-0600 controller state and stay out of notes.
No benchmark, VM, grading or experiment scheduler is started by this module.
"""
import contextlib
import contextvars
import copy
import hashlib
import json
import os
from pathlib import Path
import threading
import time

from .client import ClaudeClient, ClaudeError, native_tools
from model_providers_v2.native_tools import definitions, decode, terminal_ack
from rsiagent_return_v3.bootstrap import activate
from rsiagent_return_v3.records import claim, event
from rsiagent_return_v3.transport import _scope, InfrastructureFailure


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


@contextlib.contextmanager
def request_scope(phase, position, seed):
    token = _scope.set((phase, position, seed))
    try:
        yield
    finally:
        _scope.reset(token)


class Backend:
    line = None

    def __init__(self, output, *, run_id, budget_usd, max_requests, max_tokens, max_seconds,
                 output_cap=None, guard=lambda: None, client=None, lane='run'):
        self.output, self.guard, self.lane = Path(output), guard, lane
        self.client = client or ClaudeClient(run_id=run_id, line=self.line, budget_usd=budget_usd,
                                            max_requests=max_requests, max_tokens=max_tokens, max_seconds=max_seconds)
        self.output_cap = self.client.cfg['max_output_tokens'] if output_cap is None else output_cap
        self.fatal, self.halted = threading.Event(), threading.Event()
        self.last_request_id = contextvars.ContextVar('haiku_request_id', default=None)
        self.last_wire_user = contextvars.ContextVar('haiku_wire_user', default=None)
        self.lock = threading.RLock()
        self.call_locks = {}
        self.activity = threading.Condition()
        self.active = set()
        self.private = self.output / 'PRIVATE'
        self.private.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.chains = {}
        for path in self.private.glob('*.json'):
            if path.stat().st_mode & 0o077:
                raise InfrastructureFailure('Native chain file must be private')
            value = json.loads(path.read_text())
            self.chains[value['key']] = value

    def _save(self, state):
        path = self.private / (state['key'] + '.json')
        temp = path.with_suffix('.tmp')
        fd = os.open(temp, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        with os.fdopen(fd, 'w') as stream:
            json.dump(state, stream, ensure_ascii=False)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temp, path)

    def install(self):
        activate()
        from llm.client import install_transport
        install_transport(self.chat)

    def close(self):
        from llm.client import install_transport
        install_transport(None)

    def view(self, lane):
        other = copy.copy(self)
        other.lane = lane
        return other

    def signal_failure(self, reason, *, position=None):
        self.fatal.set()
        event(self.output / 'EVENTS.jsonl', 'transport_stopped', reason=reason, position=position)

    def request_drain(self, request=None):
        # Native Messages has no background/cancel-by-id endpoint. In-flight
        # requests keep their original bounded socket deadline and reservations.
        self.halted.set()

    def drain(self, *args, **kwargs):
        self.halted.set()
        deadline = time.monotonic() + kwargs.get('budget', 120)
        with self.activity:
            while self.active:
                left = deadline - time.monotonic()
                if left <= 0:
                    return False
                self.activity.wait(min(left, 0.25))
        return True

    def role_kind(self, model, system):
        raise NotImplementedError

    def wire_text(self, system, user, kind):
        raise NotImplementedError

    def durable_user(self, user, supplied):
        return user if supplied is None else supplied

    def _state(self, role, system, history):
        phase, position, _ = _scope.get()
        scope = [self.line, self.lane, phase, position]
        key = digest([scope, role, system])
        state = self.chains.get(key)
        if state is not None:
            if state['pending'] or state['failed'] or state['history'] != history:
                raise InfrastructureFailure('Native chain pending, failed or public history diverged; do not replay')
            return copy.deepcopy(state)
        # A role handoff must match the complete public transcript in this
        # position. Retain native calls/results, strip signed thinking when its
        # system/role prefix changes; do not fabricate a signature or summary.
        previous = [s for s in self.chains.values() if history and s['scope'] == scope
                    and s['history'] == history and not s['pending'] and not s['failed']]
        if history and len(previous) != 1:
            raise InfrastructureFailure('No unambiguous recorded native history for this role handoff')
        messages, pending = [], None
        if previous:
            messages, pending = copy.deepcopy(previous[0]['messages']), previous[0]['call']
            for message in messages:
                if message['role'] == 'assistant' and isinstance(message['content'], list):
                    message['content'] = [b for b in message['content']
                                          if b['type'] not in ('thinking', 'redacted_thinking')]
            event(self.output / 'EVENTS.jsonl', 'role_handoff', reasoning_removed=True,
                  phase=phase, position=position, role=role)
        return dict(key=key, scope=scope, history=copy.deepcopy(history), messages=messages,
                    call=pending, pending=False, failed=False)

    @contextlib.contextmanager
    def _turn(self, role, system):
        phase, position, _ = _scope.get()
        key = digest([self.line, self.lane, phase, position, role, system])
        with self.lock:
            lock = self.call_locks.setdefault(key, threading.RLock())
        with lock:
            with self.activity:
                if self.halted.is_set() or self.fatal.is_set():
                    raise InfrastructureFailure('Native transport stopped before admission')
                self.active.add(key)
            try:
                yield
            finally:
                with self.activity:
                    self.active.remove(key)
                    self.activity.notify_all()

    def chat(self, model, system, user, max_tokens=None, temperature=None, reasoning_effort=None,
             history=None, image=None, top_p=None, _durable_user=None, json_object=False, **kwargs):
        self.guard()
        if self.fatal.is_set() or self.halted.is_set():
            raise InfrastructureFailure('Native transport stopped; no new request')
        if image or json_object or not isinstance(system, str) or not isinstance(user, str):
            raise InfrastructureFailure('This route requires plain framework text and native function actions')
        public = copy.deepcopy(history or [])
        if any(m.get('role') not in ('user', 'assistant') or not isinstance(m.get('content'), str)
               or m.get('_rsiagent_images') for m in public):
            raise InfrastructureFailure('Unsupported framework history')
        role, kind = self.role_kind(model, system)
        wire_system, wire_user = self.wire_text(system, user, kind)
        durable = self.durable_user(user, _durable_user)
        with self._turn(role, system):
            with self.lock:
                state = self._state(role, system, public)
            messages = copy.deepcopy(state['messages'])
            pending = state['call']
            if pending:
                if pending['terminal']:
                    messages.append(dict(role='user', content=[dict(type='tool_result',
                        tool_use_id=pending['id'], content=pending['ack'])]))
                    messages.append(dict(role='user', content=wire_user))
                else:
                    messages.append(dict(role='user', content=[dict(type='tool_result',
                        tool_use_id=pending['id'], content=wire_user)]))
            else:
                messages.append(dict(role='user', content=wire_user))
            state['pending'] = True
            self._save(state)
            with self.lock:
                self.chains[state['key']] = copy.deepcopy(state)
            try:
                result = self.client.generate(system=wire_system, messages=messages,
                    tools=native_tools(definitions(kind)) if kind else None,
                    max_output_tokens=self.output_cap)
                self.last_request_id.set(result.request_id)
                self.last_wire_user.set(wire_user)
                root = self.output / 'requests' / result.request_id
                claim(root / 'OUTCOME.json', dict(result.receipt, framework_role=role, native_tool_kind=kind,
                    phase=_scope.get()[0], position=_scope.get()[1],
                    framework_history_sha256=digest(public), native_request_sha256=digest([wire_system, messages])))
                if not result.receipt.get('cost'):
                    raise InfrastructureFailure('Known native response without complete accounting; not executed')
                if kind:
                    decoded = decode(result.function_output(), kind)
                    returned = decoded.action_json
                    call = dict(id=decoded.call_id, terminal=decoded.terminal,
                                ack=terminal_ack(decoded)['output'] if decoded.terminal else None)
                else:
                    if result.message['stop_reason'] != 'end_turn':
                        raise InfrastructureFailure('Incomplete native text response')
                    returned, call = result.text, None
                state.update(pending=False, messages=messages + [result.assistant_message()], call=call,
                             history=public + [dict(role='user', content=durable),
                                               dict(role='assistant', content=returned)])
                self._save(state)
                with self.lock:
                    self.chains[state['key']] = state
                event(self.output / 'EVENTS.jsonl', 'framework_action', request_id=result.request_id,
                      role=role, tool_kind=kind, function=decoded.name if kind else None)
                return returned
            except BaseException:
                state.update(pending=False, failed=True)
                self._save(state)
                with self.lock:
                    self.chains[state['key']] = state
                self.fatal.set()
                raise
