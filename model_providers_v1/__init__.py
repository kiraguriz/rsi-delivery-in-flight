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
"""
from .profile import Profile, ProfileError, load_key, load_profile, redact  # noqa: F401
