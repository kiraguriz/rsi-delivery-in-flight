# C 线运行包交付报告

运行包、选题程序、两步分析和中文使用说明已完成。**30 项离线测试全部通过**。假环境跑完一块四组、32 个位置，从写锁、送达到公开审查、两次评分回调和分析输出都已走通。真实模型、虚拟机、Docker 和原生评分未运行。本次只在包内写文件，未暂存或提交。

## 请求体核对

让四种组用同一份输入和缓存键，经实际 Luna 请求构造器发到假 HTTP 端。对捕获的完整请求体作字典相等比较，nx 对 nw、fx 对 of 各只少一个 `stop` 定义。`model`、`instructions`、`input`、`reasoning`、`prompt_cache_key`、`tool_choice`、`parallel_tool_calls`、`store`、`stream`、`include` 和其余工具定义都相同。执行者为 low，四组写手均为 high。正式运行的缓存键仍由各自会话生成。

另测了临界输入裁剪和不完整回复后的恢复请求。两边的裁剪内容和恢复提示逐字相同。四组共用原送达实现和笔记措辞。假执行者要求放弃时，带工具组能调用并留下拒绝记录；两个 free 组拿到的工具只有 program 和 done。笔记就绪时在途及后来开工的两类人均检查了实际送达请求。

## 测试命令与结果

从研究目录运行。测试期间把 `TMPDIR` 指向本包专用的临时目录。两个文件依次在独立进程执行。

```bash
env -u CLINE_CELL -u BLINE_CELL -u LADDER_LEG PYTHONDONTWRITEBYTECODE=1 /Volumes/Apple/ResearchRuntime/terminal-bench-v1/venv/bin/python -B -m pytest -q -p no:cacheprovider rsi_cline_v1_20261123/test_runtime.py
env -u CLINE_CELL -u BLINE_CELL -u LADDER_LEG PYTHONDONTWRITEBYTECODE=1 /Volumes/Apple/ResearchRuntime/terminal-bench-v1/venv/bin/python -B -m pytest -q -p no:cacheprovider rsi_cline_v1_20261123/test_analysis.py
```

| 测试 | 最后一次结果 | 核对重点 |
|---|---:|---|
| `test_runtime.py` | 12 passed，4.06 秒 | 三类单元绑定、写锁、假预检、预算占位拦截、完整块和中断接续、两路输出截断、请求体、送达和公开锁 |
| `test_analysis.py` | 18 passed，0.23 秒 | 五条选题门槛、候选顺序、两套精确 p、Holm、区间、同一指标过关、缺块、二次评分、未知请求、Haiku 重发和 504 |

正式顺序的 13 个单元排程各异。两题各 6 块的同向夹具中，主检验有 400 种分配，交互检验有 4,096 种符号组合，各只有一种达到观测值。第二次评分故意改错 D 组的 8 个位置，只有复算结果随之改变。

## 实现口径及发现

- 运行名保留阶段，如 `rsi-cline1-cp-low-relog-1`。同一道题的探查与正式单元因此有不同的现场和账本身份。选题入口取名 `selection.py`，避免遮蔽标准库 `select`。
- 将探查和试跑的 2.5 小时解释为从工作开始到收尾结束的总上限，其中沿用旧运行器的 30 分钟收尾预留。锁里同时记录总时钟和工作时钟。
- Docker 的上层执行记录会合并两个输出流。新钩子在合并前截取清理命令的失败回执。成功、重试规则和原异常均已核对。公开状态 `safety_ceiling` 可能由墙钟或轮数上限触发，统一计入“撞上限”，保留原状态。
- 旧运行器在整块结束才写块记录。若后面的组出故障，接续时用已完成的组记录和结束标记恢复早先的有效对，无须打开成绩。选题费用在 $0.25 边界另留 (10^{-12}) 美元的浮点比较容差。
- 带工具组的 95% 区间要完全位于预设范围才算符合预测。区间跨界和完全在外分别标记，两者按设计表第四行报告。单题只有一对时沿用 B 线规则，区间标为无法计算。

运行与数据代码涉及 `__init__.py`、`plan.py`、`protocol.py`、`modes.py`、`budget.py`、`runner.py`、`launch.py`、`drive.py`、`write_lock.py`、`cleanup.py`、`accounting.py`、`review.py`、`selection.py`、`analyze.py`、`judgment.py`。另有两份测试和使用说明。正式单元预算仍为零，第 7–12 个候选路径仍待填。下一阶段从第一个探查单元开始。操作顺序见[运行说明](README.zh-CN.md)。
