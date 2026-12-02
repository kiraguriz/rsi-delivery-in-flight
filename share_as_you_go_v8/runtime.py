"""Shared context and send confirmation; no evaluator or live sender construction."""
import asyncio
import copy
import time

from continuous_memory_executor_v2_1_1 import runtime as base_runtime
from continuous_memory_executor_v2_1_1.common import digest
from continuous_memory_executor_v2_1_1.errors import TransportStopped
from continuous_memory_executor_v2_1_1.run import TECHNICAL_PROMPTS
from continuous_memory_executor_v2_1_1.transport import SenderError
from nonsecurity_screen1.screen1 import ScreenContext
from . import settings
from .notes import Board, evidence


class ConfirmedSender:
    """on_attempt binds exact body; only a real send (or sent-unknown) commits exposure.

    A proven local not-sent or HTTP 429 has no exposure. Capture send time before
    awaiting the sender, so delayed responses cannot turn an early delivery late.
    No resend policy is added here; ScreenTransport owns that policy.
    """
    def __init__(self, sender):
        self.sender = sender
        self.synthetic = sender.synthetic
        self.pending = {}

    def bind(self, body_hash, callback):
        if body_hash in self.pending:
            raise RuntimeError("duplicate pending payload")
        self.pending[body_hash] = callback

    async def send(self, body, timeout):
        body_hash, sent_at = digest(body), time.monotonic()
        callback = self.pending.get(body_hash)
        if callback is None:
            # Only the fixed technical prompts carry no notes and bind no exposure callback.
            messages = body.get("messages") or []
            if len(messages) == 1 and messages[0].get("content") in TECHNICAL_PROMPTS:
                return await self.sender.send(body, timeout)
            raise RuntimeError("unbound request body; exposure would go unrecorded")
        try:
            response = await self.sender.send(body, timeout)
        except SenderError as exc:
            if exc.sent:
                callback(copy.deepcopy(body), sent_at)
            raise
        except BaseException:
            # Transport conservatively classifies an unproven send as unknown.
            callback(copy.deepcopy(body), sent_at)
            raise
        if response.get("status") != 429:
            callback(copy.deepcopy(body), sent_at)
        return response

    def close(self):
        self.sender.close()


class ShareContext(ScreenContext):
    def __init__(self, output, manifest, transport, *, synthetic=False):
        super().__init__(output, manifest, transport, synthetic=synthetic)
        self.boards = {g["group_id"]: Board(g, self.events.event)
                       for g in manifest["task_manifest"]["groups"]}
        self.terminal, self.reply_evidence = {}, {}

    def board(self, key):
        return self.boards[self.positions[key]["group_id"]]

    def observe_terminal(self, key, command, output):
        # Adapter passes exactly the displayed terminal view, without share ACKs.
        if command:
            self.terminal[key] = (command, output)
            self.events.event("terminal_evidence", position=key, command=command, output=output)

    def actor_ended(self, key):
        self.board(key).finish(key, self.actor_stop.get(key, "unknown"))

    async def actor_call(self, key, history, prompt):
        if self.transport.position_unknown(key):
            raise base_runtime.TaskStop("position_interrupted_unknown_no_replay")
        if self.fatal or self.transport.budget.poisoned:
            raise base_runtime.TaskStop("global_transport_stop")
        step = self.actor_counts.get(key, 0) + 1
        if step > settings.ACTOR_CALLS_MAX:
            raise base_runtime.TaskStop("actor_call_cap")
        deadline = self.deadlines.get(key, self.deadline)
        # No request may start unless it can end before Harbor's own timeout cancels the agent:
        # a cancelled in-flight request is an unknown outcome and stops the run (v2.1.1's reserve).
        if time.monotonic() + settings.ADMISSION_RESERVE_SECONDS > deadline:
            raise base_runtime.TaskStop("actor_deadline_admission_reserve")
        base, dropped = base_runtime.bounded_history(
            list(history) + [{"role": "user", "content": prompt}], self.transport.estimator, cap=settings.INPUT_CAP)
        # Same admission bound as A-live. Budget tables still reserve the full cap;
        # reserving the full input cap for every tiny prompt would unnecessarily reduce lanes.
        input_upper = min(settings.INPUT_CAP, self.transport.estimator.count(base) + settings.NOTES_CAP + 16)
        board = self.board(key)
        state = {"selection": None, "messages": None, "body_hash": None, "sent": False}
        request_key = f"{key}:actor:{step}"
        self.actor_counts[key] = step
        self.reply_evidence[key] = evidence(*self.terminal.get(key, (None, None)))

        def prepare():
            if self.fatal or self.transport.budget.poisoned:
                raise base_runtime.TaskStop("global_stop_before_dispatch")
            if time.monotonic() + settings.ADMISSION_RESERVE_SECONDS > deadline:
                raise base_runtime.TaskStop("actor_deadline_after_queue")
            selection, messages = board.choose(key, base, self.transport.estimator, input_upper=input_upper)
            state.update(selection=selection, messages=messages)
            # Deliberately retain only base history, never the ephemeral block.
            self.last_context[key] = copy.deepcopy(base)
            self.events.event("request_prepared", position=key, group_id=board.group["group_id"],
                              request_key=request_key, step=step, base_dropped_messages=dropped,
                              selected=[n["id"] for n in selection.notes], allowance=selection.allowance,
                              note_tokens=len(self.transport.estimator.tokenizer.encode(
                                  selection.text, add_special_tokens=False).ids))
            for nid in selection.omitted:
                board.event("note_not_delivered", recipient=key, step=step, note_id=nid,
                            request_key=request_key, reason="block_or_input_cap")
            return messages

        def attempted(reqkey, payload_hash, rid, body=None):
            if body is None or digest(body) != payload_hash or body["messages"] != state["messages"]:
                raise RuntimeError("exact dispatched body mismatch")
            state["body_hash"] = payload_hash

            def sent(actual_body, sent_at):
                if digest(actual_body) != payload_hash:
                    raise RuntimeError("sender changed bound body")
                if state["sent"]:
                    raise RuntimeError("accepted request resent")
                state["sent"] = True
                self.events.event("request_sent", position=key, group_id=board.group["group_id"],
                                  request_key=reqkey, request_id=rid, step=step,
                                  payload_hash=payload_hash, sent_at=sent_at,
                                  input_reserved=settings.INPUT_CAP, output_reserved=settings.OUTPUT_CAP,
                                  note_tokens=len(self.transport.estimator.tokenizer.encode(
                                      state["selection"].text, add_special_tokens=False).ids))
                board.dispatched(key, step, state["selection"], rid, payload_hash, sent_at)
            self.transport.sender.bind(payload_hash, sent)

        def result(reqkey, receipt):
            self.events.event("request_result", position=key, group_id=board.group["group_id"],
                              request_key=reqkey, outcome=receipt.get("outcome"),
                              usage=(receipt.get("response") or {}).get("usage"))
            if state["body_hash"]:
                self.transport.sender.pending.pop(state["body_hash"], None)

        try:
            receipt = await self.transport.complete(base, role="evaluation", request_key=request_key,
                seed=self.positions[key]["seed"] + step - 1, stream=self.positions[key]["run_id"],
                # v5: the transport sends min(900, this - now); the margin keeps every request inside Harbor's time.
                deadline=deadline - settings.DEADLINE_MARGIN_SECONDS, prepare=prepare, on_attempt=attempted, on_result=result,
                input_upper=input_upper)
            self.last_assistant[key] = copy.deepcopy(receipt["response"]["choices"][0]["message"])
            self.generating_request[key] = receipt["request_id"]
            return receipt
        except TransportStopped as exc:
            if self.transport.budget.poisoned or exc.outcome_unknown:
                self.fail("transport_stopped", exc)
            raise base_runtime.TaskStop(str(exc)) from exc
        finally:
            record = self.transport.budget.records.get(request_key, {})
            # A cancelled caller can leave a shielded sender running. Its exact
            # body binding must survive until on_result, including transport retries.
            inflight = record.get("phase") in {"submitted", "reserved"}
            if state["body_hash"] and not inflight:
                self.transport.sender.pending.pop(state["body_hash"], None)
            proven_unsent = state["body_hash"] is None or record.get("phase") in {"not_sent", "rejected_429"}
            if state["selection"] and not state["sent"] and proven_unsent:
                for note in state["selection"].notes:
                    board.event("note_not_delivered", recipient=key, step=step, note_id=note["id"],
                                request_key=request_key, reason="request_not_sent_or_429")
