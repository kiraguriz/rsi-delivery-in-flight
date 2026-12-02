"""One transport and one durable budget for every generation role in this route.

Importing this module, constructing a synthetic adapter, and loading token assets
never create a live sender. The runner must finish its lock and Docker checks
before calling ``ModelIO.live``. No model call or VM operation lives here.
"""
from __future__ import annotations

import asyncio
import copy
from contextvars import ContextVar
import json
from pathlib import Path
import time

from continuous_memory_executor_v2_1_1 import transport
from continuous_memory_executor_v2_1_1.errors import TransportStopped
from continuous_memory_executor_v2_1_1.nrp_profile import load_carryover, carryover_charge
from continuous_memory_executor_v2_1_1.scheduler import AdmissionConfig, AdmissionCore, AdaptiveLanes
from nonsecurity_screen2 import model

from . import protocol

# SyntheticSender calls handlers in the request's inherited async context.
current_request = ContextVar('skill_sharing_model_request', default=None)


class FixedEstimator:
    """Deterministic asset-free estimator for unit tests, never for a live run."""
    provenance = {'method': 'synthetic_utf8_byte_bound', 'hashes_checked': False}

    def count(self, messages, *, tools=None):
        return 32 + sum(len(str(m.get('content') or '').encode('utf-8')) + 16 for m in messages)

    def count_text(self, text):
        return len(text.encode('utf-8'))


def real_estimator(assets_root, *, tokenizer_sha256, template_sha256):
    """assets_root is the directory containing tokenizer.json and chat_template.jinja."""
    if not tokenizer_sha256 or not template_sha256:
        raise ValueError('Both frozen model asset hashes are required')
    root = Path(assets_root)
    return model.Estimator(root / 'tokenizer.json', root / 'chat_template.jinja',
                           tokenizer_sha256=tokenizer_sha256,
                           template_sha256=template_sha256, margin=512)


def _budget():
    return transport.TransportBudget(
        max_calls=protocol.REQUEST_CAP,
        max_input_tokens=protocol.REQUEST_CAP * protocol.INPUT_CAP,
        max_output_tokens=protocol.REQUEST_CAP * protocol.OUTPUT_CAP,
        deadline=time.monotonic() + protocol.WORK_SECONDS,
        role_call_caps={'evaluation': 832, 'reflection': 4, 'technical': 3,
                        'actor': 0, 'verification': 0})


class ModelIO:
    def __init__(self, evidence_dir, *, estimator, sender, ledger=None):
        """Low-level constructor; use the factories for live/synthetic mode.

        An already constructed live sender is rejected here: the sole supported
        live construction path is ``live`` after runner readiness verification.
        """
        if not getattr(sender, 'synthetic', False):
            raise ValueError('Use ModelIO.live after runner readiness verification')
        self._initialize(evidence_dir, estimator=estimator, sender=sender, ledger=ledger)

    def _initialize(self, evidence_dir, *, estimator, sender, ledger):
        model.apply()  # request alias/reasoning effort and receipt identity, in memory only
        core = AdmissionCore(AdmissionConfig(lanes=4, context_budget=protocol.CONTEXT_BUDGET,
                                             reservation='prompt_plus_cap', external_reserved=0,
                                             output_tokens_per_window=200_000))
        controller = AdaptiveLanes(core, ceiling=4, floor=2)
        profile = transport.DeploymentProfile(
            max_input_tokens=protocol.INPUT_CAP,
            output_caps={role: protocol.OUTPUT_CAP for role in transport.ROLES},
            context_budget=protocol.CONTEXT_BUDGET, http_deadline_seconds=600)
        self.physical_receipts = []
        self._active = set()
        self._closed = False
        self.stop_reason = None
        self.ledger = ledger
        try:
            self.transport = transport.LaneTransport(
                profile, evidence_dir, budget=_budget(), tokenizer=estimator, sender=sender,
                admission_core=core, controller=controller, ledger=ledger, max_rate_limited=0)
        except BaseException:
            sender.close()
            raise
        self.stop_reason = self.transport.budget.poisoned

    @classmethod
    def synthetic(cls, evidence_dir, handler, *, estimator=None, delay=0):
        """handler(body, attempt) returns an HTTP-shaped synthetic response.

        It may be async and can inspect ``current_request.get()``. For the final
        offline run, pass real_estimator(...); FixedEstimator is only a test aid.
        """
        return cls(evidence_dir, estimator=estimator or FixedEstimator(),
                   sender=transport.SyntheticSender(handler, delay=delay), ledger=load_carryover())

    @classmethod
    def estimator(cls, assets_root):
        """Load real tokens from a prepared tree and verify its recorded hashes.

        Expected layout: <prepared>/assets/model/{tokenizer.json,chat_template.jinja}
        and <prepared>/ASSET_STAGING.json. freeze() binds that provenance file.
        This works in synthetic mode and creates no sender or private state.
        """
        root = Path(assets_root)
        staged = json.loads((root.parent.parent / 'ASSET_STAGING.json').read_text())
        assets = staged['model_assets']
        return real_estimator(root, tokenizer_sha256=assets['tokenizer.json']['sha256'],
                              template_sha256=assets['chat_template.jinja']['sha256'])

    @classmethod
    def live(cls, evidence_dir, assets_root, *, readiness, tokenizer_sha256=None, template_sha256=None):
        if not isinstance(readiness, dict) or any(
                readiness.get(key) is not True for key in ('global_lock_verified', 'docker_smoke_passed')):
            raise ValueError('Runner must verify the held global lock and real Docker smoke first')
        if tokenizer_sha256 is None and template_sha256 is None:
            estimator = cls.estimator(assets_root)
        else:
            estimator = real_estimator(assets_root, tokenizer_sha256=tokenizer_sha256,
                                       template_sha256=template_sha256)
        ledger = load_carryover()
        # This is the first operation that takes the private NRP request gate.
        sender = transport.NRPSender()
        obj = cls.__new__(cls)
        obj._initialize(evidence_dir, estimator=estimator, sender=sender, ledger=ledger)
        return obj

    def count_messages(self, messages):
        return self.transport.estimator.count(messages)

    def count_text(self, text):
        """Exact raw-text payload size; no chat-template margin is added here."""
        if not isinstance(text, str):
            raise TypeError('Payload text must be a string')
        estimator = self.transport.estimator
        if isinstance(estimator, FixedEstimator):
            return estimator.count_text(text)
        return len(estimator.tokenizer.encode(text, add_special_tokens=False).ids)

    def _record(self, key, result):
        self.physical_receipts.append(copy.deepcopy(dict(result, request_key=key)))

    async def complete(self, messages, role, request_key, stream, seed=None, deadline=None):
        """Return LaneTransport's receipt; response contains choices and usage.

        Private reasoning, if present, remains in the original response. Callers
        must expose only assistant content and public tools to memory extraction.
        A stop poisons the whole adapter; previously dispatched calls may settle.
        """
        if self._closed or self.stop_reason:
            raise TransportStopped('Model adapter stopped: ' + str(self.stop_reason or 'closed'), not_sent=True)
        task = asyncio.current_task()
        self._active.add(task)
        token = current_request.set({'request_key': request_key, 'stream': stream, 'role': role})
        try:
            return await self.transport.complete(messages, role=role, request_key=request_key,
                                                 stream=stream, seed=seed, deadline=deadline,
                                                 on_result=self._record)
        except (TransportStopped, asyncio.CancelledError) as exc:
            self.stop_reason = self.stop_reason or type(exc).__name__
            self.transport.budget.poisoned = self.transport.budget.poisoned or self.stop_reason
            raise
        finally:
            current_request.reset(token)
            self._active.discard(task)

    def stream_totals(self, stream=None):
        """Bill known usage once; unmeasured dispatched requests retain full caps.

        requests counts dispatched calls, excluding calls proven not sent;
        logical_claims includes every durable claim, and attempts includes even
        dispatch attempts subsequently proven not sent. charged_tokens/tokens
        are known tokens + unknown_reserved, never a guessed zero usage.
        Even a rejected HTTP with no usage keeps an explicit cost upper bound.
        """
        records = [r for r in self.transport.budget.records.values()
                   if stream is None or r.get('stream') == stream]
        known_input = known_output = unknown = attempts = requests = 0
        for row in records:
            attempts += row['attempts']
            if row['phase'] != 'not_sent':
                requests += row['attempts']
            usage = row.get('actual_usage')
            valid_usage = (isinstance(usage, dict)
                           and all(type(usage.get(k)) is int and usage[k] >= 0
                                   for k in ('prompt_tokens', 'completion_tokens'))
                           and ('total_tokens' not in usage
                                or (type(usage['total_tokens']) is int
                                    and usage['total_tokens'] == usage['prompt_tokens'] + usage['completion_tokens'])))
            if valid_usage:
                known_input += usage['prompt_tokens']
                known_output += usage['completion_tokens']
            elif row['attempts'] and row['phase'] != 'not_sent':
                unknown += row['input_upper'] + row['output_cap']
        return {'requests': requests, 'logical_claims': len(records), 'attempts': attempts,
                'input_tokens': known_input, 'output_tokens': known_output,
                'known_tokens': known_input + known_output, 'unknown_reserved': unknown,
                'tokens': known_input + known_output + unknown,
                'charged_tokens': known_input + known_output + unknown}

    def snapshot(self):
        result = self.transport.snapshot()
        streams = sorted({r.get('stream') for r in self.transport.budget.records.values()
                          if r.get('stream') is not None})
        physical = self.stream_totals()
        result.update(physical=physical, physical_requests=physical['requests'],
                      charged_tokens=physical['charged_tokens'], unknown_reserved=physical['unknown_reserved'],
                      settled_input=physical['input_tokens'], settled_output=physical['output_tokens'],
                      unsettled_commitment_upper=physical['unknown_reserved'],
                      per_stream={s: self.stream_totals(s) for s in streams},
                      physical_receipts=len(self.physical_receipts), stopped=self.stop_reason,
                      carryover_whole_study_tokens=carryover_charge(self.ledger)['upper'] if self.ledger else 0,
                      carryover_in_this_run_tokens=0)
        return result

    async def drain(self, timeout=None):
        """Settle submitted work without cancelling or replaying remote calls."""
        pending = self._active - {asyncio.current_task()}
        started = time.monotonic()
        if pending:
            _, remaining = await asyncio.wait(tuple(pending), timeout=timeout)
            if remaining:
                return False
        left = None if timeout is None else max(0, timeout - (time.monotonic() - started))
        return await self.transport.drain(left)

    def close(self):
        if self._active:
            raise TransportStopped('Drain adapter requests before closing')
        self.transport.close()
        self._closed = True
