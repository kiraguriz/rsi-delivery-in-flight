"""Fixed Harbor Terminus2 harness with independent bounded dispatch (v2).

Copied from the v1 executor; changes: v2 runtime import, adapter name, and the
actor output limit of the 4-lane profile (4,096 tokens, nrp_profile.py). Only this
adapter and runtime.py present public task evidence to the model. Native verifier
output never enters these interfaces; the coordinator passes only the practice
pass/fail bit to memory after the trial ends.
"""
import asyncio
import json
import time

from harbor.agents.terminus_2.terminus_2 import Terminus2, Terminus2Options
from harbor.agents.agent_auth_resolution import ResolvedModelConnection
from harbor.llms.base import BaseLLM, LLMResponse
from harbor.models.metric import UsageInfo
from . import runtime
from .nrp_profile import MINIMAX_4_LANES

ACTOR_OUTPUT_CAP = MINIMAX_4_LANES["max_tokens"]["actor"]


class Options(Terminus2Options):
    position_id: str


class ContinuousTerminus(Terminus2):
    options_model = Options

    @staticmethod
    def name():
        return "research-continuous-memory-v2"

    @classmethod
    def check_model_credentials(cls, connection, **kwargs):
        if runtime.CURRENT is None:
            raise RuntimeError("An owning coordinator is required")

    @classmethod
    def resolve_model_connection_config(cls, *args, **kwargs):
        return ResolvedModelConnection()

    def __init__(self, *args, **kwargs):
        self.key = kwargs["position_id"]
        if runtime.CURRENT is None:
            raise RuntimeError("No experiment context")
        self.public_seq = 0
        self.stop_reason = None
        kwargs.update(enable_summarize=False, proactive_summarization_threshold=0,
                      max_turns=32, record_terminal_session=True,
                      interleaved_thinking=True,
                      model_info={"max_input_tokens": 204800, "max_output_tokens": ACTOR_OUTPUT_CAP,
                                  "input_cost_per_token": 0, "output_cost_per_token": 0})
        super().__init__(*args, **kwargs)
        runtime.CURRENT.agents[self.key] = self

    def _init_llm(self, **kwargs):
        return Backend(runtime.CURRENT, self.key)

    def _limit_output_length(self, output, max_bytes=10000):
        # Record bytes BEFORE Harbor's display clipping, even on repeated calls.
        # The original terminal capture is evidence; a display is only a view.
        event_id = runtime.CURRENT.public_event(self.key, "observation", output)
        view = super()._limit_output_length(output, max_bytes=max_bytes)
        runtime.CURRENT.events.event("terminal_view", position=self.key,
                                     event_id=event_id, raw_bytes=len(output.encode()),
                                     view_bytes=len(view.encode()), clipped=view != output)
        return view

    async def _execute_commands(self, commands, session):
        runtime.CURRENT.public_event(
            self.key, "action",
            json.dumps([{"keystrokes": c.keystrokes, "duration_sec": c.duration_sec}
                        for c in commands], ensure_ascii=False),
        )
        return await super()._execute_commands(commands, session)

    async def _query_llm(self, chat, prompt, original_instruction="", session=None):
        started = time.monotonic()
        try:
            # No inherited retry, summarization or partial-command salvage path.
            return await chat.chat(prompt)
        finally:
            self._api_request_times.append((time.monotonic() - started) * 1000)

    async def run(self, instruction, environment, context):
        ctx = runtime.CURRENT
        ctx.public_event(self.key, "instruction", instruction)
        try:
            await super().run(instruction, environment, context)
            self.stop_reason = ("call_cap" if ctx.actor_counts.get(self.key, 0) >= 32
                                else "actor_returned")
        except runtime.TaskStop as exc:
            self.stop_reason = str(exc)
        except asyncio.CancelledError:
            self.stop_reason = "cancelled_or_environment_deadline"
            raise
        except Exception as exc:
            self.stop_reason = "adapter_error:" + type(exc).__name__
            ctx.fail("adapter_error", exc)
            raise
        finally:
            self.stop_reason = self.stop_reason or "unclassified_interruption"
            ctx.actor_stop[self.key] = self.stop_reason
            ctx.events.event("actor_end", position=self.key, reason=self.stop_reason,
                             calls=ctx.actor_counts.get(self.key, 0))
            context.metadata = dict(context.metadata or {}, research_stop=self.stop_reason)


class Backend(BaseLLM):
    def __init__(self, ctx, key):
        self.ctx, self.key = ctx, key

    def get_model_context_limit(self):
        return 204800

    def get_model_output_limit(self):
        return ACTOR_OUTPUT_CAP

    async def call(self, prompt, message_history=None, **kwargs):
        receipt = await self.ctx.actor_call(self.key, message_history or [], prompt)
        response = receipt["response"]
        choice = response["choices"][0]
        message = choice["message"]
        usage = response["usage"]
        known_length = choice["finish_reason"] == "length"
        # Known length is consumed, recorded, and leads to a normal subsequent
        # decision. No part of the truncated command is ever executed.
        content = message.get("content") or ""
        if known_length:
            content = '{"analysis":"The preceding generation reached its output limit. No partial action was executed. Continue with a shorter valid response.","plan":"","commands":[],"task_complete":false}'
        reasoning = message.get("reasoning_content") or message.get("reasoning")
        return LLMResponse(
            content=content, reasoning_content=reasoning,
            model_name=response["model"], response_id=response.get("id"),
            usage=UsageInfo(prompt_tokens=usage["prompt_tokens"],
                            completion_tokens=usage["completion_tokens"],
                            cache_tokens=(usage.get("prompt_tokens_details") or {}).get("cached_tokens") or 0,
                            cost_usd=0),
            extra={"raw_usage": usage, "cash_cost_usd": None,
                   "known_length": known_length, "receipt_id": receipt.get("request_id"),
                   "reasoning_is_subset_of_completion": True},
        )
