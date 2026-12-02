"""Mechanical resolution of model-written evidence quotes (v1.1).

v1 accepted a quote only when it was a byte-exact substring of the cited public
event, and one failed quote rejected the whole operation. In campaign01 (logs
to 13:45 UTC) this rejected 133 of 191 proposed operations.

v1.1 maps a quote onto exact spans of the immutable source text with a fixed,
deterministic ladder:

    exact -> JSON (un)escaped -> whitespace-collapsed -> elided fragments

"Elided" means exact fragments joined by "...", "…" or Harbor's display-clip
marker, found in order. The stored quote is always the exact source substring
covering the resolved spans, so every stored quote stays a literal substring of
its event. There is no edit-distance matching, no paraphrase acceptance and no
semantic judgement here. Quotes that resolve to fewer than MIN_CHARS
non-whitespace characters are refused, so a coincidental token cannot bind a
claim; the only exception is a quote of the whole event text.
"""
from __future__ import annotations

import re

MIN_CHARS = 12        # non-whitespace characters across the resolved fragments
MIN_FRAGMENT = 6      # non-whitespace characters per elided fragment
MAX_FRAGMENTS = 4

_WS = re.compile(r"\s+")
_ELISION = re.compile(
    r"\s*(?:\[\.\.\. output limited to \d+ bytes; \d+ interior bytes omitted \.\.\.\]"
    r"|\[\s*(?:\.\.\.|…)\s*\]|\.{3,}|…)\s*")
_UNESCAPES = (("\\n", "\n"), ("\\t", "\t"), ('\\"', '"'), ("\\/", "/"), ("\\\\", "\\"))


def nonspace(text: str) -> int:
    return len(_WS.sub("", text))


def _collapse(text: str) -> tuple[str, list[int]]:
    """Whitespace runs -> one space, ends stripped, with an index map to `text`."""
    out: list[str] = []
    index: list[int] = []
    pending = None
    for i, ch in enumerate(text):
        if ch.isspace():
            if out and pending is None:
                pending = i
            continue
        if pending is not None:
            out.append(" ")
            index.append(pending)
            pending = None
        out.append(ch)
        index.append(i)
    return "".join(out), index


def _variants(quote: str) -> list[tuple[str, str]]:
    unescaped = quote
    for a, b in _UNESCAPES:
        unescaped = unescaped.replace(a, b)
    escaped = (quote.replace("\\", "\\\\").replace('"', '\\"')
               .replace("\n", "\\n").replace("\t", "\\t"))
    out, seen = [], set()
    for method, value in (("exact", quote), ("unescaped", unescaped), ("escaped", escaped)):
        if value.strip() and value not in seen:
            seen.add(value)
            out.append((method, value))
    return out


def _result(text: str, method: str, spans: list[tuple[int, int]]) -> dict:
    start, end = spans[0][0], spans[-1][1]
    return {"ok": True, "method": method, "span": [start, end],
            "fragments": [[s, e] for s, e in spans], "quote": text[start:end]}


def resolve_quote(quote, text, *, min_chars: int = MIN_CHARS) -> dict:
    """Resolve `quote` against `text`.

    Returns {"ok": True, "method", "span", "fragments", "quote"} where quote is the
    exact covering substring, or {"ok": False, "reason"}.
    """
    if not isinstance(quote, str) or not quote.strip():
        return {"ok": False, "reason": "missing_quote"}
    if not isinstance(text, str) or not text.strip():
        return {"ok": False, "reason": "empty_source"}
    whole = text.strip()

    def long_enough(spans):
        covered = text[spans[0][0]:spans[-1][1]].strip()
        count = sum(nonspace(text[s:e]) for s, e in spans)
        return count >= min_chars or (count > 0 and covered == whole)

    variants = _variants(quote)
    too_short = False
    # 1-2. Literal match of the quote or a JSON-(un)escaped form of it.
    for method, value in variants:
        pos = text.find(value)
        if pos >= 0:
            spans = [(pos, pos + len(value))]
            if long_enough(spans):
                return _result(text, method, spans)
            too_short = True
    collapsed, index = _collapse(text)

    def locate(fragment, cursor):
        needle = _WS.sub(" ", fragment).strip()
        if not needle:
            return None
        pos = collapsed.find(needle, cursor)
        if pos < 0:
            return None
        return (index[pos], index[pos + len(needle) - 1] + 1), pos + len(needle)

    # 3. Whitespace-collapsed match.
    for method, value in variants:
        found = locate(value, 0)
        if found:
            spans = [found[0]]
            if long_enough(spans):
                return _result(text, "whitespace" if method == "exact" else method + "+whitespace", spans)
            too_short = True
    # 4. Exact fragments around elisions, in source order.
    fragment_too_short = False
    if _ELISION.search(quote):
        for method, value in variants:
            parts = [p for p in _ELISION.split(value) if p.strip()]
            if not parts or len(parts) > MAX_FRAGMENTS:
                continue
            if any(nonspace(p) < MIN_FRAGMENT for p in parts):
                fragment_too_short = True
                continue
            cursor, spans = 0, []
            for part in parts:
                found = locate(part, cursor)
                if not found:
                    spans = None
                    break
                spans.append(found[0])
                cursor = found[1]
            if spans and long_enough(spans):
                return _result(text, "elided" if method == "exact" else method + "+elided", spans)
    if too_short:
        return {"ok": False, "reason": "too_short"}
    if fragment_too_short:
        return {"ok": False, "reason": "fragment_too_short"}
    return {"ok": False, "reason": "not_found"}
