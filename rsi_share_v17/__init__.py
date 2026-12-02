"""Opus route: RSIAgent Phase 1 on TB2 with the experience release rule as the only change (pilot, offline).

v2 (2026-10-27): rsi_share_v1's code on Codex's adapter v3, whose framework carries the fixes from Codex's real runs.
v3 (2026-10-27): notes are written into the shared memory as unverified files in every arm, only at different
times; the whole authored wave runs; the pilot is block 1 of the formal experiment.
v4 (2026-10-28): v3 with one fix. The grader-surface rule matches whole path components only, in the pilot's
fence and in Codex's per-program guard; block 1 restarts with a new seed.
v6 (2026-10-28): v5 with one change. Every role's reply may be up to 32,768 tokens instead of Codex's 16,384.
v7 (2026-10-29): v6's design on GPT-6 Luna through the official Responses API, sent directly by a configured
provider layer (model_providers_v2): its own output cap, encrypted reasoning carried across turns, server
compaction instead of the framework's folding, background-mode recovery, a full usage and cash ledger.
"""
