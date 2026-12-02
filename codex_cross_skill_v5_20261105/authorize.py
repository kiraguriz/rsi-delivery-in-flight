"""Bind the user's approval, quoted verbatim, to this exact plan and freeze (written once).

The approval is the one given for the round ("批准"); codex-cross-skill1 stopped on a host swap burst and codex-cross-skill2 on a
verifier's own out-of-memory kill, with six positions never started. This is the continuation the standing rule asks for: fix with the
smallest change, then go on, inside what is left of the limits.
"""
import argparse
import json
from rsiagent_return_v3.records import claim, utc
from . import protocol as p

# The user's earlier answer in this chain, after the question it answered.
PRIOR = '（要按调整后的条件写正式一轮的运行包吗？）写运行包'
QUESTION = '（codex-cross-skill1 已冻结，按冻结包开跑吗？）'
BUDGET = ('Six remaining positions (900 s each, two at once) $7.6 / 1,250 HTTP / 35M tokens / 3 h + 30 min cleanup: within what is left of '
          'the round after codex-cross-skill1 and codex-cross-skill2. VM 6 CPU / 8 GiB. Caps include worst-case in-flight reservations and the two unknowns a run may keep.')


def main(text, date):
    from .window import ledger_state
    if not text.strip():
        raise ValueError('Quote the user\'s launch approval verbatim')
    ledger = {p.RUN_ID: ledger_state(p.RUN_ID)}
    unknowns = sorted({r['id'] for state in ledger.values() for v in state.values() for r in v['unresolved']
                       if r['state'] == 'unknown'})
    value = dict(approved_by_user=True, run_ids=[p.RUN_ID], plan_sha256=p.sha(p.HERE/'PLAN.json'),
                 freeze_sha256=p.sha(p.HERE/'FREEZE.json'), user_approval_text=PRIOR+'。'+QUESTION+text,
                 user_approval_date=date, budget=BUDGET, accepted_retained_unknown_ids=unknowns,
                 limits=dict(main=p.LIMITS),
                 work_seconds=dict(main=p.WORK_SECONDS),
                 cleanup_seconds=dict(main=p.CLEANUP_SECONDS),
                 concurrent_positions=p.WORKERS, verifier_output_cap=p.VERIFIER_OUTPUT_CAP, cap_resamples=p.CAP_RESAMPLES,
                 historical_unknowns_retained_as_risk=p.HISTORICAL_UNKNOWN_IDS,
                 retry_of=p.PREDECESSOR_RUN, retry_rule='遇到问题先按最小改动修复，然后重试（根目录 AGENTS.md：授权与安全）',
                 machine_window='Only while no other line holds tb2 or the locks; announced to the Opus line; kept for both stages',
                 written=utc(), no_automatic_additions=True)
    claim(p.HERE/'AUTHORIZATION.json', value)
    print(json.dumps({k: value[k] for k in ('run_ids', 'plan_sha256', 'freeze_sha256', 'accepted_retained_unknown_ids')}))


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--text', required=True)
    parser.add_argument('--date', required=True)
    args = parser.parse_args()
    main(args.text, args.date)
