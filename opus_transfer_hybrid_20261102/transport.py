"""Role-exact routing: Luna Actor/writer, native official Haiku Verifier."""
import json
from pathlib import Path
import threading

from claude_platform_v2.client import ClaudeClient
from rsi_share_haiku_v2.transport import Backend as NativeHaiku
from rsi_share_v33 import framework_patch, protocol
from rsi_share_v33.client import Client as LunaClient, ROUTE
from rsi_share_v33.transport import FRAMEWORK_TEXT
from opus_transfer_live_repair_20261102.backend import CorrectedBackend
from rsiagent_return_v3.transport import InfrastructureFailure, _scope
from .budget import CombinedBudget, LedgerProxy
from .recording import RecordedOpener

HERE = Path(__file__).resolve().parent


class HaikuVerifier(NativeHaiku):
    compact_trigger_bytes = 320000

    def role_kind(self, model, system):
        if model != 'rsi/verifier':
            raise InfrastructureFailure('Haiku is bound only to the independent Verifier')
        from core.actor import SUMMARIZER_SYSTEM
        return 'verifier', None if system == SUMMARIZER_SYSTEM else protocol.ROLE_KIND['verifier']

    def wire_text(self, system, user, kind):
        return framework_patch.tool_system(system, kind), framework_patch.tool_user(user, kind)

    def durable_user(self, user, supplied):
        original = FRAMEWORK_TEXT.get()
        return supplied if supplied is not None else original if original is not None else user

    def chat(self, *args, **kwargs):
        model = kwargs.get('model', args[0] if args else '')
        system = kwargs.get('system', args[1] if len(args) > 1 else '')
        role, kind = self.role_kind(model, system)
        history = kwargs.get('history') or []
        token = ROUTE.set(dict(lane=self.lane, phase=_scope.get()[0], position=_scope.get()[1], framework_role=role))
        try:
            # Native compaction preserves the exact public-history identity and signed
            # last assistant turn. No Luna state or Actor notes enter this chain.
            if kind and history:
                state = self._state(role, system, history)
                if len(json.dumps(state['messages'], ensure_ascii=False).encode()) > self.compact_trigger_bytes:
                    self.compact(model, system, history=history)
            return super().chat(*args, **kwargs)
        finally:
            ROUTE.reset(token)


class HybridBackend:
    def __init__(self, output, *, luna, haiku, run_id, budget_usd, max_requests, max_tokens,
                 max_seconds, guard=lambda: None, lane='run'):
        root = Path(output)
        params = dict(run_id=run_id, budget_usd=budget_usd, max_requests=max_requests,
                      max_tokens=max_tokens, max_seconds=max_seconds, guard=guard, lane=lane)
        self.actor = CorrectedBackend(root / 'luna', client=luna, **params)
        self.verifier = HaikuVerifier(root / 'haiku', client=haiku, **params)
        self.fatal, self.halted = threading.Event(), threading.Event()

    def chat(self, *args, **kwargs):
        if self.fatal.is_set() or self.halted.is_set():
            raise InfrastructureFailure('Hybrid lane stopped')
        model = kwargs.get('model', args[0] if args else '')
        if not model.startswith('rsi/') or model[4:] not in protocol.ROLE_KIND:
            raise InfrastructureFailure('Unrecognized role; no model fallback')
        target = self.verifier if model == 'rsi/verifier' else self.actor
        try:
            return target.chat(*args, **kwargs)
        except BaseException:
            self.fatal.set()
            self.request_drain()
            raise

    def request_drain(self, *args):
        self.halted.set()
        self.actor.request_drain()
        self.verifier.request_drain()

    def drain(self, budget=120):
        self.request_drain()
        # Evaluate both, even when the first provider cannot be drained.
        a = self.actor.drain(budget=budget)
        b = self.verifier.drain(budget=budget)
        return a and b

    def estimate_messages(self, messages):
        return self.actor.estimate_messages(messages)


def create_clients(output, *, run_id, limits, deadline, guard=lambda: None,
                   ledger_paths=None, luna_http=None, haiku_opener=None, clock=None):
    """Only an authorized runtime calls this; construction registers both provider budgets.

    No generation happens here. Both providers keep their historical global ledgers.
    Their per-run limits are additionally constrained by a single combined admission gate.
    """
    import time
    clock = clock or time.time
    root = Path(output)
    seconds = deadline-clock()
    if seconds <= 0:
        raise ValueError('Expired original run clock')
    params = dict(run_id=run_id, line='opus', **limits, max_seconds=seconds, clock=clock)
    ledger_paths = ledger_paths or {}
    luna = LunaClient(profile=HERE / 'luna-cpa.toml', output=root / 'luna', guard=guard,
                      ledger_path=ledger_paths.get('luna'), http=luna_http, **params)
    haiku = ClaudeClient(config=HERE / 'haiku-5-5.toml', ledger_path=ledger_paths.get('haiku'),
                         opener=haiku_opener, **params)
    combined = CombinedBudget(dict(luna=luna.ledger.path, haiku=haiku.ledger.path), run_id, root,
                              **limits, deadline=min(deadline, luna.deadline, haiku.deadline), guard=guard, clock=clock)
    luna.ledger = LedgerProxy(luna.ledger, 'luna', combined)
    haiku.ledger = LedgerProxy(haiku.ledger, 'haiku', combined, root / 'haiku')
    haiku.opener = RecordedOpener(haiku.opener, root / 'haiku')
    return luna, haiku, combined
