"""Cache boundaries and metadata for opt-in successor transports only."""
import copy
import hashlib
import json
from pathlib import Path

from rsiagent_return_v3.records import claim

VERSION = "prompt-cache-v1"
BREAKPOINT = {"mode": "explicit"}
OPTIONS = {"mode": "implicit", "ttl": "30m"}


class PolicyError(ValueError):
    pass


def text(value):
    if isinstance(value, str):
        return value
    if isinstance(value, list) and all(
            isinstance(p, dict) and p.get("type") == "input_text" and isinstance(p.get("text"), str)
            for p in value):
        return "".join(p["text"] for p in value)
    raise PolicyError("Expected public text content, not opaque or multimodal input")


def field(item):
    if item.get("type") == "function_call_output":
        return "output"
    if item.get("role") == "user" and item.get("type", "message") == "message":
        return "content"
    return None


def prepare(body, *, durable_current=None, owned_indices=None, comparison_id=None):
    """Keep public text exact, put a breakpoint before a one-turn suffix.

    Instructions become a developer input block because top-level instructions
    cannot carry a breakpoint. Only application-owned user/tool text is shaped.
    Returned model items, opaque reasoning, and compaction windows are untouched.
    The latest two stable observation boundaries keep the preceding write
    discoverable after its temporary suffix is removed. Together with the
    developer boundary there are at most three explicit writes plus one implicit.
    """
    if body.get("model") != "gpt-6-luna":
        raise PolicyError("This reviewed policy supports gpt-6-luna only")
    if body.get("service_tier") not in (None, "default"):
        raise PolicyError("This policy requires an explicit Standard service tier")
    if body.get("prompt_cache_retention") is not None:
        raise PolicyError("Legacy cache retention is outside this policy")
    existing = body.get("prompt_cache_options")
    if existing not in (None, OPTIONS):
        raise PolicyError("Do not silently replace another cache policy")
    out = copy.deepcopy(body)
    out["service_tier"] = "default"
    items = out["input"]
    owned = set(range(len(items))) if owned_indices is None else set(owned_indices)
    stable = []
    for index, item in enumerate(items):
        name = field(item)
        if index not in owned or name is None:
            continue
        value = text(item[name])
        if index == len(items)-1 and durable_current is not None:
            if not isinstance(durable_current, str) or not value.startswith(durable_current):
                raise PolicyError("Current stable text must be an exact prefix")
            head, suffix = durable_current, value[len(durable_current):]
            blocks = [{"type": "input_text", "text": head}]
            if suffix:
                blocks.append({"type": "input_text", "text": suffix})
        else:
            blocks = [{"type": "input_text", "text": value}]
        item[name] = blocks
        if blocks[0]["text"]:
            stable.append(blocks[0])
    for block in stable[-2:]:
        block["prompt_cache_breakpoint"] = dict(BREAKPOINT)
    instructions = out.pop("instructions", "")
    if not isinstance(instructions, str):
        raise PolicyError("Expected plain developer instructions")
    if instructions:
        items.insert(0, {"type": "message", "role": "developer", "content": [
            {"type": "input_text", "text": instructions,
             "prompt_cache_breakpoint": dict(BREAKPOINT)}]})
    out["prompt_cache_options"] = dict(OPTIONS)
    if comparison_id:
        out["prompt_cache_options"]["comparison_response_id"] = comparison_id
    return out


def initialize(output, route):
    """Require a fresh successor output; do not attach to a legacy live run."""
    output = Path(output)
    value = dict(schema=VERSION, route=route, cache_options=OPTIONS,
                 previous_results_mutated=False)
    path = output/"CACHE_POLICY.json"
    if path.exists():
        if json.loads(path.read_text()) != value:
            raise PolicyError("Output cache policy differs; use a new output")
    else:
        requests = output/"requests"
        if requests.exists() and any(requests.iterdir()):
            raise PolicyError("Cannot migrate legacy run requests in place")
        claim(path, value)


def previous_id(output, request_id):
    if not request_id:
        return None
    path = Path(output)/"requests"/request_id/"OUTCOME.json"
    if path.exists():
        value = json.loads(path.read_text())
        if value.get("state") == "known" and isinstance(value.get("response_id"), str):
            return value["response_id"]
    return None


def session_key(chain, operation="generation"):
    """Opaque, deterministic CPA session identity, independent of credentials."""
    return VERSION+":"+hashlib.sha256((str(chain)+":"+operation).encode()).hexdigest()


def observation(root, body, *, route, role, phase=None, position=None):
    """Record only cache/usage metadata; never copy prompts or reasoning."""
    root = Path(root)
    path = root/"RECEIPT.json"
    if not path.exists():
        return
    receipt = json.loads(path.read_text())
    response = receipt.get("response")
    if not isinstance(response, dict):
        return
    raw = response.get("usage") or {}
    if not isinstance(raw, dict):
        raw = {}
    details = raw.get("input_tokens_details") or {}
    if not isinstance(details, dict):
        details = {}
    def count(value):
        return value if type(value) is int and value >= 0 else None
    options = body.get("prompt_cache_options") or {}
    diagnostics = response.get("prompt_cache_diagnostics")
    diagnostic = dict(type="not_returned" if options.get("comparison_response_id") else "not_requested")
    if isinstance(diagnostics, dict):
        diagnostic = {k: diagnostics[k] for k in ("type", "reason", "comparison_reusable_tokens",
                      "cache_missed_tokens") if k in diagnostics}
    value = dict(schema=VERSION, route=route, role=role, phase=phase, position=position,
                 operation="generation" if body.get("prompt_cache_options") else "compact",
                 response_id=response.get("id"), response_status=response.get("status"),
                 returned_service_tier=response.get("service_tier"), diagnostics=diagnostic,
                 input_tokens=count(raw.get("input_tokens")),
                 cached_tokens=count(details.get("cached_tokens")),
                 cache_write_tokens=count(details.get("cache_write_tokens")),
                 output_tokens=count(raw.get("output_tokens")))
    claim(root/"CACHE.json", value)


def summarize(rows):
    """Token-weighted rates; missing usage remains missing, never zero-filled."""
    totals = dict(requests=0, input_tokens=0, cached_tokens=0, cache_write_tokens=0,
                  cache_read_input_tokens=0, cache_read_known=0, cache_write_known=0,
                  input_unknown=0)
    reasons = {}
    for row in rows:
        totals["requests"] += 1
        amount = row.get("input_tokens")
        if type(amount) is not int:
            totals["input_unknown"] += 1
            continue
        totals["input_tokens"] += amount
        cached, written = row.get("cached_tokens"), row.get("cache_write_tokens")
        if type(cached) is int:
            totals["cached_tokens"] += cached
            totals["cache_read_input_tokens"] += amount
            totals["cache_read_known"] += 1
        if type(written) is int:
            totals["cache_write_tokens"] += written
            totals["cache_write_known"] += 1
        diagnostic = row.get("diagnostics") or {}
        reason = diagnostic.get("reason") or diagnostic.get("type", "not_reported")
        reasons[reason] = reasons.get(reason, 0)+1
    denominator = totals["cache_read_input_tokens"]
    return dict(totals, hit_rate=totals["cached_tokens"]/denominator if denominator else None,
                diagnostic_reasons=reasons)

