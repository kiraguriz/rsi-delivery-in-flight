"""MiniMax-M3.1-Flash on NRP: the only model-specific differences from screen1.

By 2026-10-24 NRP had replaced MiniMax-M2.7 with MiniMax-M3.1-Flash (alias `minimax`; the old
`minimax-m2` alias serves the new model too), and screen1's first launch stopped at its first
technical request on the identity check. The v2.1.1 transport pins the old model in two
module-level names; apply() rebinds exactly those two in the running process:
  * build_body: alias `minimax` and chat_template_kwargs.reasoning_effort = "high" (user's choice);
    every other field (max_tokens, temperature 1.0, top_p 0.95, top_k 40, seed, n, stream) is
    the original function's output, unchanged;
  * MODELS: a receipt must name MiniMaxAI/MiniMax-M3.1-Flash.
The deployment profile keeps its legacy "minimax-m2" label; it carries only the unchanged
4-lane admission limits and output caps. Estimator renders the new chat template with the same
reasoning_effort the request sends (the template writes it into the system turn).
"""
from __future__ import annotations

import copy

from continuous_memory_executor_v2_1_1 import transport

ALIAS = "minimax"
MODEL_ID = "MiniMaxAI/MiniMax-M3.1-Flash"
REASONING_EFFORT = "high"
HF_REPO, HF_REVISION = "MiniMaxAI/MiniMax-M3.1-Flash", "54e4e69dfc452b1e94a426c24a4fdeeaa8e3ad5e"
ORIGINAL = {"build_body": transport.build_body, "MODELS": transport.MODELS}


def build_body(messages, max_tokens, *, seed=None):
    body = ORIGINAL["build_body"](messages, max_tokens, seed=seed)
    body["model"] = ALIAS
    body["chat_template_kwargs"] = {"reasoning_effort": REASONING_EFFORT}
    return body


def apply():
    transport.build_body = build_body
    transport.MODELS = (MODEL_ID,)
    return describe()


def restore():
    transport.build_body = ORIGINAL["build_body"]
    transport.MODELS = ORIGINAL["MODELS"]


def describe():
    return {"alias": ALIAS, "model_id": MODEL_ID, "reasoning_effort": REASONING_EFFORT,
            "hf_repo": HF_REPO, "hf_revision": HF_REVISION}


class Estimator(transport.MiniMaxTokenEstimator):
    """The v2.1.1 estimator with the request's reasoning_effort passed to the template."""

    def render(self, messages, *, tools=None):
        normalized = copy.deepcopy(messages)
        for m in normalized:
            fields = [m[k] for k in ("reasoning", "reasoning_content") if m.get(k) is not None]
            if any(not isinstance(x, str) for x in fields) or len(set(fields)) > 1:
                raise ValueError("Conflicting reasoning fields")
            if fields:
                m["reasoning_content"] = fields[0]
        return self.template.render(messages=normalized, tools=tools or None, add_generation_prompt=True,
                                    reasoning_effort=REASONING_EFFORT)
