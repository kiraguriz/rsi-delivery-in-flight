"""Model providers by configuration (Claude, 2026-10-29; user: "这一部分以后能不能不要写死，让我可以有机会接更多模型，
其他家的模型，如 Kimi，glm，DeepSeek等等").

One TOML profile per model (providers/*.toml) names its address, key source, model, dialect, request settings,
limits, retry policy, usage fields, price table and compaction. The code below reads only profiles; no model name
appears in it.
  * profile.py: load and validate a profile; the private key from an environment variable or a 0600 file.
  * http.py: one HTTP exchange or SSE stream, stdlib only; the key never reaches a record, an error or a log.
  * responses.py: the OpenAI Responses dialect, complete: background + stream, resume, poll, cancel, compact.
  * chat.py: the OpenAI-compatible Chat Completions dialect: request, reply and usage conversion.
  * usage.py: usage in five common fields (cache writes null when not reported) and cash from the frozen table.

v2 (Claude, 2026-10-29; the opus-rsi3 calibration, user: "修你觉得需要修的部分"): a copy of model_providers_v1 with one
change. A stream that keeps sending keepalives but no progress no longer runs to the generation deadline: after
responses.NO_PROGRESS_SECONDS without a numbered event the exchange stops reading and looks the response up by id
(opus-rsi3: a resumed stream sent only keepalives for about 38 minutes after its reply had ended). SSE comment lines
now reach the reader as keepalive events, so the same rule sees them. v1 stays as it is: rsi_share_v7's freeze and
Codex's rsi_callable_skill_v5 bind it. The profiles are still read from model_providers_v1/providers (profile.py).
"""
from .profile import Profile, ProfileError, load_key, load_profile, redact  # noqa: F401
