"""Bind the user's 2026-11-03 instruction to this exact plan and freeze (written once)."""
import json
from rsiagent_return_v3.records import claim, utc
from . import protocol as p

TEXT = ('（对“开跑前要不要先改判定规则和 HTTP 上限？”的回答）先改再跑。'
        '先改再跑，但是有其他点。一是我还是希望能开高一点的并发，这样做的快一点。'
        '所以你再研究一下并发和容器那一块，我刚刚已经重启过电脑了。剩下的就看你的评估来')


def main():
    from .runner import ledger_state
    ledger = ledger_state()
    unknowns = sorted(r['id'] for v in ledger.values() for r in v['unresolved'] if r['state'] == 'unknown')
    value = dict(approved_by_user=True, run_id=p.RUN_ID, plan_sha256=p.sha(p.HERE/'PLAN.json'),
                 freeze_sha256=p.sha(p.HERE/'FREEZE.json'), user_approval_text=TEXT, user_approval_date='2026-11-03',
                 accepted_retained_unknown_ids=unknowns, limits=p.LIMITS, work_seconds=p.WORK_SECONDS,
                 cleanup_seconds=p.CLEANUP_SECONDS, concurrent_positions=p.WORKERS,
                 historical_unknowns_retained_as_risk=p.HISTORICAL_UNKNOWN_IDS, written=utc(),
                 no_automatic_additions=True)
    claim(p.HERE/'AUTHORIZATION.json', value)
    print(json.dumps({k: value[k] for k in ('run_id', 'plan_sha256', 'freeze_sha256', 'accepted_retained_unknown_ids')}))


if __name__ == '__main__':
    main()
