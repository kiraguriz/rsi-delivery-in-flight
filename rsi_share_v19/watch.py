"""Bounded local lifecycle guard. Chat heartbeat handles interpretation and repairs."""
import json
import os
from pathlib import Path
import signal
import subprocess
import time
import math
import statistics
from rsiagent_return_v3.records import claim,utc
from . import protocol as p


def render(output):
    output=Path(output);data=json.loads((output/'REPORT.json').read_text())
    text=['# CPA Luna：15 分钟与 60 分钟预算实验','',f'结束记录：{utc()}。探索性校准，同一原题、旧低分三块的冻结记忆。','']
    if 'groups' not in data:
        text += ['运行中断，未形成完整成功率比较。', '', '详情见 REPORT.json 和各位置记录。']
    else:
        text += ['| 上限 | 已开始 | 已评分 | 成功 | 到时限 | 中断 | 未开始 | 客户端摘要 |',
                 '|---|---:|---:|---:|---:|---:|---:|---:|']
        for cap,g in data['groups'].items():
            text.append(f'| {int(cap)//60} 分钟 | {g["started"]} | {g["scored"]} | {g["success"]} | {g["at_cap"]} | {g["interrupted"]} | {24-g["started"]} | {g["compactions"]} |')
        text += ['', '主要比较为本次同配置两组的成功率。旧官方成绩仅作参考；token、用时不是主要优劣指标。',
                 '到时限仍按候选评分；中断不解释为模型答错。全部开始位置及其消耗保留。', '',
                 '| 上限 | 已知 token | 模型标价估算 | 未知/缺用量风险 token | 风险估算 |',
                 '|---|---:|---:|---:|---:|']
        for cap,g in data['groups'].items():
            text.append(f'| {int(cap)//60} 分钟 | {g["tokens"]:,} | ${g["model_estimate_usd"]:.6f} | {g["risk_reserved_tokens"]:,} | ${g["risk_reserved_usd"]:.6f} |')
        pairs={}
        for row in data['details']:
            if 'success' in row:
                pairs.setdefault(row['position']['pair'],{})[row['position']['cap_seconds']]=row['success']
        complete=[x for x in pairs.values() if set(x)=={900,3600}]
        longer_only=sum(x[3600] and not x[900] for x in complete)
        shorter_only=sum(x[900] and not x[3600] for x in complete)
        n=longer_only+shorter_only
        exact=min(1.0,2*sum(math.comb(n,k) for k in range(min(longer_only,shorter_only)+1))/(2**n)) if n else 1.0
        text += ['', f'两边均评分的配对 {len(complete)} 对：仅 60 分钟组通过 {longer_only} 对；仅 15 分钟组通过 {shorter_only} 对。',
                 f'探索性精确配对检验双侧 p={exact:.4g}；旧低分挑选与小样本限制仍然适用。', '',
                 '| 上限 | 已评分场次实际用时中位 | 最长 |', '|---|---:|---:|']
        for cap,g in data['groups'].items():
            values=g['seconds']
            if values:text.append(f'| {int(cap)//60} 分钟 | {statistics.median(values)/60:.1f} 分钟 | {max(values)/60:.1f} 分钟 |')
        text += ['', '订阅实际扣费未知。另有独立短校准，见 opus-budgetcal1；不混入考试成功率。', '',
                 '选择了旧官方块 3、4、1；它们是同一道题的不同练习块，不是三个独立题目。样本小、按旧低分挑选，只作预算诊断。']
    text += ['', '收尾状态见 CLOSEOUT.json；原始评分只在各位置公开锁定之后生成。','']
    (output/'REPORT.zh-CN.md').write_text('\n'.join(text))


def manager_is(pid):
    row=subprocess.run(['ps','-p',str(pid),'-o','command='],capture_output=True,text=True)
    return row.returncode==0 and ('-m '+p.CORE+'.manager') in row.stdout


def run(pid):
    output=p.BASE/p.RUN_ID;runtime=p.BASE/'shared-nrp-v1_35'
    limit=time.time()+p.WORK_SECONDS+p.CLEANUP_SECONDS+1800
    signalled=False
    while time.time()<limit:
        status_path=runtime/'STATUS.json'
        status=json.loads(status_path.read_text()) if status_path.exists() else {}
        if status.get('stage')=='closed':break
        ended=(status.get('runs',{}).get(p.RUN_ID) or {}).get('state') in {
            'finished','stopped_requires_review','failed','interrupted'}
        others={name:row.get('state') for name,row in status.get('runs',{}).items()
                if name!=p.RUN_ID and row.get('state') not in {'finished','stopped_requires_review','failed','interrupted'}}
        if others:
            claim(output/'CLOSEOUT_HANDOFF.json',dict(utc=utc(),reason='Other authorized run is active; preserve its coordinator/VM',runs=others))
            if (output/'REPORT.json').exists():render(output)
            return
        containers=status.get('containers') or {}
        clear=not containers.get('leases') and not containers.get('runs') and containers.get('containers',0)==0
        claim_path=output/'EXPERIMENT.json'
        if claim_path.exists():
            limit=json.loads(claim_path.read_text())['work_deadline']+p.CLEANUP_SECONDS
        overdue=time.time()>=limit-60
        if not signalled and ((ended and clear and (output/'REPORT.json').exists()) or overdue):
            if manager_is(pid):
                os.kill(pid,signal.SIGTERM);signalled=True
                claim(runtime/'CLOSEOUT_REQUEST_BUDGET.json',dict(utc=utc(),pid=pid,signal='SIGTERM',
                    reason='run settled and resource zero' if not overdue else 'bounded overnight deadline',
                    source='rsi_share_v19.watch'))
        time.sleep(10)
    status=json.loads((runtime/'STATUS.json').read_text())
    env=dict(os.environ,LIMA_HOME='/Volumes/Apple/ResearchRuntime/tb2-lima')
    vm=subprocess.run(['/opt/homebrew/bin/colima','status','--profile','tb2'],env=env,capture_output=True,text=True,timeout=30)
    record=dict(utc=utc(),core_stage=status.get('stage'),manager_pid=pid,manager_still_running=manager_is(pid),
        containers=status.get('containers'),request_resources=status.get('request_resources'),
        tb2_stopped=vm.returncode!=0 and 'is not running' in vm.stderr,stop_signal_sent=signalled)
    claim(output/'CLOSEOUT.json',record)
    if (output/'REPORT.json').exists():render(output)
    print(json.dumps(record,ensure_ascii=False),flush=True)


if __name__=='__main__':
    import argparse
    parser=argparse.ArgumentParser();parser.add_argument('manager_pid',type=int);args=parser.parse_args()
    run(args.manager_pid)
