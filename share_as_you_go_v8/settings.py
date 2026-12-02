"""Execution limits for share-as-you-go runs after the gate (user, 2026-10-25).

The gate (share_as_you_go_v1) kept MiniMax-M2.7-era limits: 15,360 input + 8,192 output per
request and a 71,680-token admission budget (35% of M2.7's 204,800 context). Under M3.1-Flash
(context about 1M) those limits no longer come from NRP:
  * admission: 71,680 fits only 3 gate-size requests, so in screen2 three of four copies were in
    flight 61% of the time and four only 1%; 26% of requests queued (2,587 s in total), inside
    the 1,800-second task time;
  * output: 43 of 781 screen2 replies (5.5%) hit 8,192; 33 of them had produced no action yet,
    and their reasoning shows no repetition, so the cap cut real work.
The new output cap is bounded by the 600-second HTTP deadline, not by NRP: during the gate one
request generated 27-32 tokens/s, so 12,288 takes about 380-455 s while 16,384 would take
510-610 s. A timed-out request is an unknown outcome (never resent; three stop the run).
History keeps every turn's reasoning, so the input cap rises with it: at 15,360 one long reply
plus the task text would no longer fit.
Every arm of one run shares these limits; results under them are not pooled with the gate's.
v5 keeps v4's limits and gives one request up to 900 s (HTTP_DEADLINE_SECONDS below).
v6 (user, 2026-10-25) doubles each copy's task time and replies: 3,600 s and 64. In the v5 screen, 21 of
the 24 failures on six hard tasks stopped at the 1,800-second time or the 32-reply cap. Everything else is v5's.
v7 fixes v6: the shared library's Terminus adapter forced max_turns=32, so v6's copies still stopped at 32
replies (while their prompt said 64). v7's agent sets Harbor's turn limit to ACTOR_CALLS_MAX.
v8 (user, 2026-10-26: "把时间和请求，token 量限制，能取消的就都取消了"): no reply cap, no per-run request,
token or time budget, 32,768-token replies. What stays is set outside this route: NRP's 4 lanes, in-flight
context within 35% and 200,000 output tokens per minute; a per-request HTTP limit (a dead request must be
noticed); and a 4-hour wall per copy that only makes sure every run ends.
"""

TEAM = 4                      # copies of one task that start together (the method's team)
# User, 2026-10-25: NRP's 8 concurrent requests per user are split 4 + 4 between the Opus and
# Codex routes (Codex is building the shared broker, shared_nrp_v1). With 4 lanes one group of 4
# copies at a time: two groups (8 copies) on 4 lanes would queue, and queueing counts inside the
# 1,800-second task time. GROUPS_IN_PARALLEL stays a setting; the scheduler never runs two
# groups of one task at once (paired seeds give them identical request bodies).
GROUPS_IN_PARALLEL = 1        # independent groups run at once; boards never cross groups
CONTAINERS = TEAM * GROUPS_IN_PARALLEL
TASK_MEMORY_MAX_GB = 2        # 4 copies of a 4G task would not fit the 10 GiB tb2 VM

# NRP (MiniMax-M3.1-Flash): 8 concurrent requests per user, 4 for this route; in-flight length
# within 35% of the context (the shared ledger enforces 367,001 across both routes); 200,000
# output tokens per minute. AdaptiveLanes still backs off on 429 or slowdown.
LANES = 4
LANES_FLOOR = 2
INPUT_CAP = 32_768            # history plus notes block, estimator count
# Round 2 restart (v4, 2026-10-25): 8,192. With 10,240, opus-r2's first three cancel-async-tasks requests
# all ran into the 600-second HTTP limit at 11:47Z (three unknowns stop a run). 8,192 ends within 600 s down
# to about 14 tokens/s; a longer reply is truncated, which is a known outcome, not an unknown one.
OUTPUT_CAP = 32_768           # v8: one reply, reasoning included (v5-v7: 8,192, about 8% of replies truncated)
CONTEXT_BUDGET = LANES * (INPUT_CAP + OUTPUT_CAP)   # 262,144: this route's 4 maximal requests always fit
OUTPUT_TOKENS_PER_WINDOW = 200_000

TECHNICAL_OUTPUT = OUTPUT_CAP # the technical requests prove NRP accepts this cap before any environment
NOTES_CAP = 1_024
ACTOR_CALLS_MAX = 1_000_000     # v8: no reply cap (Harbor's own value for an unlimited turn count)
ACTOR_SECONDS = 14_400          # v8: a 4-hour wall per copy so that every run ends; not a task budget
# v2.1.1's (screen2's) reserve, missing from the gate's runner: no request starts unless it can
# end (600-second HTTP limit plus 20 s) before Harbor's own 1,800-second timeout cancels the agent.
# The gate stopped on 2026-10-25 when that cancel hit two in-flight requests (unknown outcomes).
ADMISSION_RESERVE_SECONDS = 620
# v5 (2026-10-25): the same start rule, but one request may run up to 900 s while the task has the
# time, and always ends DEADLINE_MARGIN_SECONDS before Harbor's timeout (timeout = min(900, time
# left - 20), so never under 600 s). cancel-async-tasks' first reply often fills the whole cap
# (screen2: 12 of 49 replies at 8,192), and NRP wrote 24-31 tokens/s per request during the gate:
# 8,192 tokens then need 265-340 s, and 900 s still covers a slowdown to about 9 tokens/s.
# Needs shared_nrp_v1_5, whose broker accepts up to 900 s.
HTTP_DEADLINE_SECONDS = 2_400   # v8: a 32,768-token reply needs about 800-1,400 s at 24-42 tokens/s (v5-v7: 900)
DEADLINE_MARGIN_SECONDS = ADMISSION_RESERVE_SECONDS - 600

ADMISSION_PROFILE = {
    "model": "minimax-m2",                # the shared library's legacy label; requests use alias minimax
    "lanes": LANES,
    "lanes_floor": LANES_FLOOR,
    "context_budget": CONTEXT_BUDGET,
    "reservation": "prompt_plus_cap",
    "min_gap_s": 0.0,
    "output_tokens_per_window": OUTPUT_TOKENS_PER_WINDOW,
}


def describe():
    return {"team": TEAM, "groups_in_parallel": GROUPS_IN_PARALLEL, "containers": CONTAINERS,
            "task_memory_max_gb": TASK_MEMORY_MAX_GB, "lanes": LANES, "lanes_floor": LANES_FLOOR,
            "context_budget": CONTEXT_BUDGET, "output_tokens_per_window": OUTPUT_TOKENS_PER_WINDOW,
            "input_cap": INPUT_CAP, "output_cap": OUTPUT_CAP, "technical_output": TECHNICAL_OUTPUT,
            "notes_cap": NOTES_CAP, "actor_calls_max": ACTOR_CALLS_MAX, "actor_seconds": ACTOR_SECONDS,
            "admission_reserve_seconds": ADMISSION_RESERVE_SECONDS,
            "http_deadline_seconds": HTTP_DEADLINE_SECONDS, "deadline_margin_seconds": DEADLINE_MARGIN_SECONDS}
