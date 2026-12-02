"""Render the independently recomputed tables. Interpretations are added after public review."""
import json
from pathlib import Path
from . import protocol as p


def render():
    s=json.loads((p.HERE/'analysis/summary.json').read_text())
    t=s['total'];rows=s['groups']
    names=dict(N='空白',A='自动静态笔记',H='代理审校笔记',L='live')
    table=['| 条件 | 计划 / 评分 / 成功 | 接收总 token | 模型价估算 | Actor＋检查累计秒 |',
           '|---|---:|---:|---:|---:|']
    for g in rows:
        table.append(f"| {names[g['arm']]} | {g['planned']} / {g['scored']} / {g['success']} | "
                     f"{g['actual_tokens']:,} | ${g['estimated_usd']:.6f} | {g['active_seconds']:.1f} |")
    details=['| 比较 | Git 接收题 token 比 | Nginx 接收题 token 比 | 题等权几何比 | 描述性投资门槛 |',
             '|---|---:|---:|---:|---|']
    fmt=lambda x:f'{x:.3f}' if x is not None else '不可解释'
    for c in s['comparisons']:
        details.append(f"| {c['arm']} / {c['baseline']} | {fmt(c['task_details'][0]['ratio'])} | "
            f"{fmt(c['task_details'][1]['ratio'])} | {fmt(c['task_equal_geometric_token_ratio'])} | "
            f"{'通过' if c['descriptive_investment_gate'] else '未通过'} |")
    source=next(x for x in s['positions'] if x['arm']=='source')
    body=f'''# Opus 文本迁移＋live：独立重算结果

本轮由 GPT-6 Luna / high 经 CPA 执行，Opus 是路线名。正式执行起点、全部限额与旧未知保留见原始 WORK_START.json。原方案第二个题族未通过公开选题门槛，因此固定执行 1 次来源任务与 12 次接收，共 13 次；未将剩余授权空间改成额外重复。

来源 git-multibranch 不评分。接收题是 configure-git-webserver（每组 2 次）及 nginx-request-logging（每组 1 次）。A 和 L 使用同一来源最终产出的自动笔记；L 在来源执行过程中分段接收。H 由主 Codex 代理仅依据来源公开执行证据审校，不能称为人类专家。N 无笔记。

{'\n'.join(table)}

上表全部费用与 token 逐请求从共享 SQLite 账本独立提取，并与原始 CLIENT_RECEIPT 的请求 ID 集合一一核对。累计秒相加包含并行重叠，不能作为整轮墙钟。失败和中断保留，不能用失败提前结束的低消耗宣称效率收益。

{'\n'.join(details)}

token 比小于 1 表示消耗更少。比较按两道题等权，而非让重复两次的 Git 题得到双倍权重。只有无成功损失、两题方向一致且题等权少至少 20% 才通过本轮描述性投资门槛；它不是显著性检验。所有组共享一个来源，模型实际没有收到随机种子参数；这些重复不构成独立题族复制。live 最先运行，时段与资源竞争也有混杂，不能凭耗时差推出 live 的因果收益。

来源执行、检查与自动写手共 {source['actual_tokens']:,} token、${source['estimated_usd']:.6f}；这部分没有藏在接收消耗之外当作零。H 的主代理审校计算不在 CPA 账本中，实际订阅现金成本未知。整轮新实验共 {t['http']} HTTP，已知 {t['actual_tokens']:,} token，模型价估算 ${t['estimated_usd']:.8f}；新增未知风险 {t['risk_tokens']:,} token / ${t['risk_usd']:.6f}。环境启动至清理核验 {t['elapsed_seconds']/60:.2f} 分钟。旧未知请求的 1,178,000 token、$0.306 与 1 个名额继续保留。

API 总上限设为 6（旧未知占 1 路）。PLAN 的容器上限字段写了 6，但实际接入旧 Resources 分配器，其全局上限为 8、单路线硬上限仍为 4；本轮只安排 3 个 Actor 与 1 个串行检查员，96 条租约事件重算峰值为 4。这个接线偏差意味着没有实际使用六容器调度，不能把 43 分 47 秒归因于六并发；也不能把保守配置描述成硬件只能运行四容器。

完整结果：[逐位置表](analysis/positions.csv)、[逐请求表](analysis/requests.csv)、[重算汇总](analysis/summary.json)、[原始数据完整性清单](analysis/RAW_FILE_MANIFEST.json)。原始请求、响应、执行程序、输出、检查、原生评分与故障记录保留在 `{p.OUTPUT}`；报告不引用私有模型推理或隐藏评分细节。任务容器按计划清理，最终文件系统不是独立保留的镜像；可复核的原始层是请求、执行程序、输出及评分记录。

选题、预注册、离线通过和历史失败分别见 [选题记录](SELECTION.zh-CN.md)、[PLAN](PLAN.json)、[离线验收](OFFLINE_VALIDATION.json) 及 TEST_ATTEMPT_1–4。没有更改旧实验、旧冻结或旧未知账本，没有自动追加下一轮。
'''
    out=p.HERE/'RESULT_TABLES.zh-CN.md'
    with out.open('x') as f:f.write(body)
    print(out)


if __name__=='__main__':render()
