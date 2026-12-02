"""Bind the user's launch approval, quoted verbatim, to this exact plan and freeze (written once)."""
import argparse
import json
from rsiagent_return_v3.records import claim, utc
from . import protocol as p


def main(text, date):
    from .runner import ledger_state
    if not text.strip():
        raise ValueError('Quote the user\'s launch approval verbatim')
    ledger = ledger_state()
    unknowns = sorted(r['id'] for v in ledger.values() for r in v['unresolved'] if r['state'] == 'unknown')
    value = dict(approved_by_user=True, run_id=p.RUN_ID, plan_sha256=p.sha(p.HERE/'PLAN.json'),
                 freeze_sha256=p.sha(p.HERE/'FREEZE.json'), user_approval_text=text, user_approval_date=date,
                 accepted_retained_unknown_ids=unknowns, limits=p.LIMITS, work_seconds=p.WORK_SECONDS,
                 cleanup_seconds=p.CLEANUP_SECONDS, concurrent_positions=p.WORKERS, task=p.TASK, pairs=p.PAIRS,
                 source=dict(run=p.SOURCE_RUN, position=p.SOURCE_POSITION), note_cap=p.NOTE_CAP,
                 primary=dict(test='one-sided exact sign test on disagreeing pairs', alpha=p.ALPHA,
                              pairs_min=p.PAIRS_MIN, n_failures_min=p.N_FAILURES_MIN),
                 follows=dict(package=p.PREDECESSOR.name, run_id='opus-sched-note2'),
                 verifier_output_cap=p.VERIFIER_OUTPUT_CAP, cap_resamples=p.CAP_RESAMPLES,
                 historical_unknowns_retained_as_risk=p.HISTORICAL_UNKNOWN_IDS, written=utc(),
                 no_automatic_additions=True)
    claim(p.HERE/'AUTHORIZATION.json', value)
    print(json.dumps({k: value[k] for k in ('run_id', 'plan_sha256', 'freeze_sha256', 'accepted_retained_unknown_ids')}))


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--text', required=True)
    parser.add_argument('--date', required=True)
    args = parser.parse_args()
    main(args.text, args.date)
