"""Pure parsing, release, selection and public behavioral labels; no Harbor imports."""
import copy
import re
import shlex
import time
from dataclasses import dataclass

from . import settings

HEADER = "[TEAM NOTES] (available teammate notes; unseen first, newest first; NEW = first time shown to you)"
STOP = re.compile(r"\b(give up|impossible|task is complete|task is finished|task complete)\b", re.I)
NONLEADING = re.compile(r"\bshare\s+(?:fact|tried|idea)\b")
NO_EVIDENCE = "none (no terminal output seen yet)"


def parse_share(keystrokes):
    """Only strip/inspect the first line. Never execute a leading share, even malformed."""
    raw = keystrokes.strip()
    if not raw.startswith("share "):
        return {"intercept": False, "not_leading": bool(NONLEADING.search(raw))}
    line = raw.splitlines()[0]
    match = re.match(r'''^share\s+(fact|tried|idea)\s+(["'])(.*)$''', line)
    if not match:
        return {"intercept": True, "error": "expected share fact|tried|idea with quoted text"}
    kind, quote, text = match.groups()
    try:
        parts = shlex.split(line)
        if len(parts) != 3:
            raise ValueError("trailing fields")
        text = parts[2]
    except ValueError:
        # A quoted note spanning lines is intentionally cut at the first newline.
        # A malformed single-line note or trailing shell syntax is rejected.
        if len(raw.splitlines()) == 1 or quote in text:
            return {"intercept": True, "error": "malformed quoted note"}
    return {"intercept": True, "kind": kind, "text": text[:300],
            "truncated": len(text) > 300, "multiline": len(raw.splitlines()) > 1}


def evidence(command=None, output=None):
    if not command:
        return NO_EVIDENCE
    # Keep the command prefix and the end of the displayed public output.
    prefix = "$ " + command.strip()[:140] + "\n"
    tail = "\n".join((output or "").splitlines()[-5:])
    return prefix + tail[-(300 - len(prefix)):]


def tokens_in_note(text):
    """Conservative, auditable heuristic, not semantic proof of adoption."""
    values = set(re.findall(r"`([^`\n]+)`", text))
    values.update(re.findall(r"(?<!\w)(?:\.?/)[\w./+\-]+", text))
    for match in re.finditer(r"\b(?:pip(?:3)? install|apt(?:-get)? install|import|package)\s+([\w.+-]+)", text):
        values.add(match.group(1))
    values.update(re.findall(r"\b([A-Za-z][\w.+-]*)\s+(?:is\s+)?(?:not installed|missing|installed)\b", text))
    return sorted(v for v in values if len(v) > 1)


def appears(token, command):
    return re.search(r"(?<![\w./+-])" + re.escape(token) + r"(?![\w./+-])", command) is not None


@dataclass
class Selection:
    notes: list
    text: str
    omitted: list
    allowance: int


class Board:
    def __init__(self, group, emit, clock=time.monotonic):
        if group["arm"] not in {"none", "on_finish", "live", "batch", "serial"}:
            raise ValueError("unknown release rule")
        self.group, self.emit, self.clock = group, emit, clock
        self.notes, self.ended, self.seen, self.first, self.commands = [], {}, {}, {}, {}
        self.used = set()

    def event(self, kind, **fields):
        return self.emit(kind, group_id=self.group["group_id"], arm=self.group["arm"], **fields)

    def write(self, author, step, kind, text, proof):
        if author not in self.group["position_ids"] or author in self.ended:
            raise ValueError("inactive/foreign author")
        note = {"id": len(self.notes) + 1, "author": author, "step": step, "kind": kind,
                "text": text[:300], "evidence": proof[:300], "written_at": self.clock(),
                "released_at": None, "tokens": tokens_in_note(text[:300])}
        self.notes.append(note)
        self.event("note_written", note=copy.deepcopy(note))
        if STOP.search(text):
            self.event("note_stop_judgment", note_id=note["id"], author=author)
        if self.group["arm"] == "live":
            self.release(note)
        return note

    def release(self, note):
        if note["released_at"] is None:
            note["released_at"] = self.clock()
            self.event("note_released", note_id=note["id"], author=note["author"],
                       released_at=note["released_at"])

    def finish(self, author, reason):
        if author in self.ended:
            return
        self.ended[author] = self.clock()
        self.event("author_finished", author=author, reason=reason, ended_at=self.ended[author])
        rule = self.group["arm"]
        if rule in {"on_finish", "serial"}:
            eligible = {author}
        elif rule == "batch":
            wave = next(w for w in self.group["waves"] if author in w)
            eligible = set(wave) if all(k in self.ended for k in wave) else set()
        else:
            eligible = set()
        for note in self.notes:
            if note["author"] in eligible:
                self.release(note)

    def visible(self, recipient):
        if recipient not in self.group["position_ids"]:
            raise ValueError("foreign recipient")
        seen = self.seen.get(recipient, set())
        return sorted((n for n in self.notes if n["released_at"] is not None and n["author"] != recipient),
                      key=lambda n: (n["id"] in seen, -n["id"]))

    def render(self, notes, recipient):
        if not notes:
            return ""
        lines = [HEADER]
        for note in notes:
            new = "NEW " if note["id"] not in self.seen.get(recipient, set()) else "    "
            check = " (author's own check, not graded)" if note["kind"] in {"idea", "tried"} else ""
            lines.append(f"{new}#{note['id']}  agent {note['author']}, step {note['step']}, {note['kind']}{check}: "
                         f"{note['text']}\n        evidence: {note['evidence']}")
        return "\n".join(lines)

    def choose(self, recipient, base, estimator, input_upper=settings.INPUT_CAP, cap=settings.NOTES_CAP):
        visible = self.visible(recipient)
        allowance = cap
        while True:
            selected = []
            for note in visible:
                if len(estimator.tokenizer.encode(self.render(selected + [note], recipient),
                                                  add_special_tokens=False).ids) <= allowance:
                    selected.append(note)
            block = self.render(selected, recipient)
            messages = copy.deepcopy(base)
            if block:
                index = max(i for i, m in enumerate(messages) if m["role"] == "user")
                messages[index]["content"] += "\n\n" + block
            if estimator.count(messages) <= input_upper:
                omitted = [n["id"] for n in visible if n not in selected]
                return Selection(copy.deepcopy(selected), block, omitted, allowance), messages
            if allowance == 0:
                raise ValueError("base exceeds input reservation")
            allowance //= 2

    def dispatched(self, recipient, step, selection, request_id, body_hash, sent_at):
        seen = self.seen.setdefault(recipient, set())
        for note in selection.notes:
            nid = note["id"]
            fields = dict(note_id=nid, author=note["author"], recipient=recipient, step=step,
                          request_id=request_id, payload_hash=body_hash, sent_at=sent_at)
            if nid not in seen:
                prior = self.commands.get(recipient, [])
                eligible = [t for t in note["tokens"] if not any(appears(t, c) for _, c in prior)]
                early = self.ended.get(note["author"], float("inf")) > sent_at
                self.first[(recipient, nid)] = {"step": step, "tokens": eligible, "early": early}
                self.event("note_first_delivery", **fields, early=early, eligible_tokens=eligible)
                seen.add(nid)
            else:
                # First delivery and subsequent exposures are disjoint events.
                self.event("note_exposure", **fields)

    def record_commands(self, recipient, step, commands):
        for command in commands:
            self.commands.setdefault(recipient, []).append((step, command))
            self.event("terminal_command", recipient=recipient, step=step, command=command)
            for (who, nid), first in self.first.items():
                if who != recipient or (who, nid) in self.used or not 0 <= step - first["step"] < 3:
                    continue
                matched = [t for t in first["tokens"] if appears(t, command)]
                if matched:
                    self.used.add((who, nid))
                    self.event("note_used", recipient=who, note_id=nid, step=step,
                               matched=matched, command=command, early=first["early"])


def intercept(board, author, step, commands, proof):
    """One response at a time; preserve non-share command objects and their order."""
    forwarded, acknowledgments, count = [], [], 0
    for command in commands:
        parsed = parse_share(command.keystrokes)
        if not parsed["intercept"]:
            forwarded.append(command)
            if parsed["not_leading"]:
                board.event("share_not_leading", author=author, step=step, command=command.keystrokes)
            continue
        count += 1
        if count > 2:
            board.event("share_over_limit", author=author, step=step)
            acknowledgments.append("Note not recorded (reply limit: 2).")
        elif "error" in parsed:
            board.event("share_invalid", author=author, step=step, reason=parsed["error"])
            acknowledgments.append("Note not recorded (invalid share syntax).")
        else:
            note = board.write(author, step, parsed["kind"], parsed["text"], proof)
            acknowledgments.append(f"Note recorded (#{note['id']}).")
    return forwarded, acknowledgments
