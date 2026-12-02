"""Thin Terminus adapter. Offline runner uses this very method and ShareBackend."""
from continuous_memory_executor_v2_1_1 import runtime
from nonsecurity_screen1.agent import ScreenBackend, ScreenTerminus
from . import settings
from .notes import NO_EVIDENCE, intercept


class ShareBackend(ScreenBackend):
    """screen1's backend with the v2 output cap, so Harbor's own messages name the request's limit."""
    def get_model_output_limit(self):
        return settings.OUTPUT_CAP


class ShareTerminus(ScreenTerminus):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # v7: the library forces Terminus' max_turns to 32, which Harbor keeps in _max_episodes and checks
        # every episode. v6 raised only our own call check and the prompt, so its copies still stopped at 32.
        self._max_episodes = settings.ACTOR_CALLS_MAX

    @staticmethod
    def name():
        return "research-share-as-you-go-v8"

    async def run(self, instruction, environment, context):
        await super().run(instruction, environment, context)
        # The library labels a finish at 32 replies as its cap; label against this run's cap instead.
        if self.stop_reason in ("call_cap", "actor_returned"):
            count = runtime.CURRENT.actor_counts.get(self.key, 0)
            self.stop_reason = "call_cap" if count >= settings.ACTOR_CALLS_MAX else "actor_returned"

    def _init_llm(self, **kwargs):
        return ShareBackend(runtime.CURRENT, self.key)

    async def _execute_commands(self, commands, session):
        ctx = runtime.CURRENT
        step = ctx.actor_counts.get(self.key, 0)
        board = ctx.board(self.key)
        previous_notes = len(board.notes)
        share_commands = [c.keystrokes for c in commands if c.keystrokes.strip().startswith("share ")]
        if share_commands:
            board.event("share_output_meter", author=self.key, step=step,
                        tokens=sum(len(ctx.transport.estimator.tokenizer.encode(
                            text, add_special_tokens=False).ids) for text in share_commands))
        forwarded, acknowledgments = intercept(
            board, self.key, step, commands, ctx.reply_evidence.get(self.key, NO_EVIDENCE))
        if len(board.notes) > previous_notes:
            board.event("note_text_output_meter", author=self.key, step=step,
                        tokens=sum(len(ctx.transport.estimator.tokenizer.encode(
                            note["text"], add_special_tokens=False).ids)
                                   for note in board.notes[previous_notes:]))
        board.record_commands(self.key, step, [c.keystrokes for c in forwarded])
        timed_out, output = await super()._execute_commands(forwarded, session)
        ctx.observe_terminal(self.key, forwarded[-1].keystrokes if forwarded else None, output)
        return timed_out, "\n".join([output] + acknowledgments)
