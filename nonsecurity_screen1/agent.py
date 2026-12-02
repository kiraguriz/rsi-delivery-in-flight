"""Harbor Terminus 2 adapter for the screening run: the v2.1.1 adapter with campaign01's output limit.

The v2.1.1 adapter fixed the actor limit at 4,096 tokens; campaign01 used 8,192. The
transport cap (screen1.screen_profile) sets the request's max_tokens; this backend only
makes Harbor's own messages name the same limit.
"""
from continuous_memory_executor_v2_1_1 import runtime
from continuous_memory_executor_v2_1_1.agent import Backend, ContinuousTerminus

OUTPUT_LIMIT = 8192


class ScreenBackend(Backend):
    def get_model_output_limit(self):
        return OUTPUT_LIMIT


class ScreenTerminus(ContinuousTerminus):
    @staticmethod
    def name():
        return "research-nonsecurity-screen1"

    def _init_llm(self, **kwargs):
        return ScreenBackend(runtime.CURRENT, self.key)
