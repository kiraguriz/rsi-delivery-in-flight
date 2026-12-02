"""Bind the user's 2026-11-03 instruction to this exact plan and freeze (written once)."""
import json
from rsiagent_return_v3.records import claim, utc
from . import protocol as p

TEXT = ('（对“下一步先往哪个方向推进？”的回答）转向 live 测试。'
        'opus-git-live1 因来源检查员调用接收题专用探针时抛异常而中断；按“遇到问题先按最小改动修复，然后重试”换新编号重跑。')


def main():
    from .runner import ledger_state
    ledger = ledger_state()
    unknowns = sorted(r['id'] for v in ledger.values() for r in v['unresolved'] if r['state'] == 'unknown')
    value = dict(approved_by_user=True, run_id=p.RUN_ID, plan_sha256=p.sha(p.HERE/'PLAN.json'),
                 freeze_sha256=p.sha(p.HERE/'FREEZE.json'), user_approval_text=TEXT, user_approval_date='2026-11-03',
                 accepted_retained_unknown_ids=unknowns, limits=p.LIMITS, work_seconds=p.WORK_SECONDS,
                 cleanup_seconds=p.CLEANUP_SECONDS, concurrent_positions=p.WORKERS, writer_max_calls=p.WRITER_MAX_CALLS,
                 historical_unknowns_retained_as_risk=p.HISTORICAL_UNKNOWN_IDS, written=utc(),
                 no_automatic_additions=True)
    claim(p.HERE/'AUTHORIZATION.json', value)
    print(json.dumps({k: value[k] for k in ('run_id', 'plan_sha256', 'freeze_sha256', 'accepted_retained_unknown_ids')}))


if __name__ == '__main__':
    main()
