"""The low pilot's public review and its descriptive summary, over its three processes.

rsi-ladder-low-sched1 ran the no-memory exams and the original part (stopped in Phase 2); rsi-ladder-low-sched2 was
stopped before any model request; rsi-ladder-low-sched3 ran on_finish, live and round with Haiku prompt caching.
A pilot: one block, descriptive only, no judgment, never pooled with a later run of the cell.
"""
from pathlib import Path
import json
import re

HERE = Path(__file__).resolve().parent
ROOT = Path('/Volumes/Apple/ResearchRuntime/effort-ladder-v1')
PROCESSES = ('rsi-ladder-low-sched1', 'rsi-ladder-low-sched2', 'rsi-ladder-low-sched3')
LEDGERS = dict(luna=Path('/Volumes/Apple/ResearchRuntime/cpa-platform-v1/usage.sqlite3'),
               haiku=Path('/Volumes/Apple/ResearchRuntime/claude-platform-v1/usage.sqlite3'))
POSITION = re.compile(r'^b(?P<block>\d\d)-(?P<part>none|phase1|phase2|of|lv|rd)-(?P<kind>[ae])(?P<n>\d+)$')
PARTS = dict(none='不带记忆', phase1='原版第一阶段', phase2='原版第二阶段', of='做完后共享', lv='边做边共享', rd='一轮后共享')
REVIEW = HERE / 'PUBLIC_REVIEW.json'


def read(path):
    return json.loads(Path(path).read_text())


def lines(path):
    path = Path(path)
    return [json.loads(x) for x in path.read_text().splitlines() if x.strip()] if path.exists() else []
