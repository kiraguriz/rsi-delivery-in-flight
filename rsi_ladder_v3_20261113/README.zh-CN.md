# 档位阶梯第 3 版运行包（正式的格都用它）

2026-11-13。按 11/10 的交托（用户 11/13 原样又说了一遍）由 Claude 定。为什么这么排，见[计划](../research_plan_v1_20261113/PLAN.zh-CN.md)。

## 为什么要出第 3 版

- xhigh 试跑从第 3 段起，所有组带工具的请求都改成了 `tool_choice: "auto"`。
- 设计稿的冻结规则：改动所有组发请求的方式，就要出新版本，分开报。
- v2 跑的 low 那一格没有这一处，算开发数据。

## 和 v2 比改了什么

| 项 | 第 3 版 |
|---|---|
| 修复 | v2 的 7 项，加上 xhigh 试跑的 3 项（被切断的回复原样再发；Luna 可以不调用工具就结束一次回复；Haiku 的未知请求只结束原版这一部分），**都从每格第一个请求起就生效**。xhigh 试跑的第 4 块就是带着这 10 项一次跑完的 |
| 块数 | 一格总共 8 块（用户 11/11 定的规模）。坏了的块照报，不自己补块。`v3-low-sched` 第 1 块坏了，用户 11/13 说“可以跑到第九块”，块数上限从第 3 段起改成 9（第 2 段按 8 开跑，跑完第 8 块停，第 3 段跑第 9 块）。各比较都有 8 对时停 |
| 格 | 每格有自己的格名、种子和上限（`protocol.py` 的 `CELLS`）。格名不用 v2 的，所以 v2 的修复全部从第 1 段起生效 |

| Haiku 重发（11/13 加） | Haiku 的请求收到服务器明确回的 500、502、503、529 时，记为失败并重发，最多 3 次（用户 11/13：“能”；[说明](../haiku_error_resend_v1_20261113/README.zh-CN.md)）。`v3-low-sched` 从第 2 段起生效：用户答应时第 1 块已经开跑，所以第 1 段在第 1 块结束后暂停，第 2 块起带着它。以后的格从第 1 段起生效 |
| 检查员上限（11/13 加） | 原版检查员碰到每次检查 900 秒的墙钟上限、没给出结论时，只结束原版这一部分，这一块接着跑（[说明](../original_verifier_ceiling_v1_20261113/README.zh-CN.md)）。`v3-low-sched` 第 1 段就停在这里，第 1 块只考完了不带记忆的 4 次；从第 2 段起生效 |
| 容器边界（11/15 加） | 原版练习循环碰到容器边界故障（写记忆、开新容器、重放快照、核对候选文件）停下时，只结束原版这一部分，这一块接着跑（[说明](../original_vm_boundary_v1_20261115/README.zh-CN.md)）。`v3-low-sched` 第 2 段停在第 8 块原版第二阶段的写记忆失败；从第 3 段起生效，第 8 块按现状记 |

块、五部分、每个位置的规则、判断规则全都和 v2 一样，代码照用 v2 的模块，一行没改：本包的 `__init__.py` 让它们读这里的 protocol。

## 第一格：scheduler × low（`v3-low-sched`）

- 运行名从 `rsi-ladder-low-sched11` 起，因为 v2 的 low 用到了 10。
- 新种子 2026111301。
- 上限（Claude 定）：

| 上限 | 值 | 依据 |
|---|---|---|
| 时间 | 80 小时，另加每段 30 分钟收尾。`v3-low-sched` 从第 3 段起改成 120 小时：第 3、4 块原版第二阶段练得长，一块约 10 小时，第 9 块可能装不进 80 小时；用户 11/14 说“放开 80 小时的上限，正常跑完”。第 2 段照它开跑时的截止跑 | v2 第 9 块 6.4 小时，xhigh 试跑第 4 块 6.0 小时。8 块约 51 小时，最后一块开跑时还要留出一块的最坏情况（13.5 小时） |
| 费用 | 两家合计 $40 | 8 × $2.87 的约 1.7 倍。全部算在 Haiku 头上也只到约 $94（开跑前约 $53.54），不超过 $100 |
| 请求 | 40,000 行账本 | 8 × 2,585 的约 2 倍 |
| token | 8 亿 | 8 × 5,500 万的约 1.8 倍 |

- 判断规则照 v2：主判断是做完后共享、边做边共享各自对原版，至少 7 对；消融至少 6 对。从第 1 块起每一对都算。

## 怎么跑

在 `10_rsiagent_self_improvement` 目录下：

```bash
PYTHONDONTWRITEBYTECODE=1 /Volumes/Apple/ResearchRuntime/terminal-bench-v1/venv/bin/python -B -m rsi_ladder_v3_20261113.runner --check
```

```bash
PYTHONDONTWRITEBYTECODE=1 /Volumes/Apple/ResearchRuntime/terminal-bench-v1/venv/bin/python -B -m rsi_ladder_v3_20261113.launch --authorization rsi_ladder_v3_20261113/AUTHORIZATION.v3-low-sched.json
```

- 一段停了之后，接着跑的那一段在命令前加 `LADDER_LEG=<段号>`，用同一个批准文件，从下一块接着跑，上限用前几段剩下的。
- 数据在 `/Volumes/Apple/ResearchRuntime/effort-ladder-v1/rsi-ladder-low-sched<11 起>/`，日志是上一层的 `launch-<运行名>.log`。
- 跑的时候看进度用 `review --show`，它不打开分数。8 块跑完后先 `review --lock --comment … --out <结果目录>` 锁公开记录，再 `analyze --out <结果目录>` 读分。

## 测试

```bash
PYTHONDONTWRITEBYTECODE=1 /Volumes/Apple/ResearchRuntime/terminal-bench-v1/venv/bin/python -B -m pytest -q -p no:cacheprovider rsi_ladder_v3_20261113/test_v3.py
```

9 项，约 25 秒，不发请求。测的是：

- 这一格是 scheduler × low，8 块，有自己的种子和运行名，不和 v2 的运行目录重名。
- 锁定文件和规则一致；除了这一格自己的设置，其余和 v2 相同。
- 10 项修复都从第 1 段起生效；Haiku 重发这一格从第 2 段起。
- 批准文件对得上；Haiku 不会超过 $100。
- 一块完整的块不会让这一格停下，第 8 块是最后一块。
- 被切断的回复连着 3 次都被切断时，只结束原版这一部分。
- 完整的一块能走完“锁公开记录 → 读分”。

## 以后加别的格

新题要先把按 scheduler 写死的地方改成按题查的表（见 [V3_TASK_NOTES](../research_plan_v1_20261113/V3_TASK_NOTES.zh-CN.md)）。这些改动要等这一格跑完再放进来，或者放进新的包，不在这一格还在跑的时候改这个包的代码。

### 别的题（11/15 加，`v3-low-sched` 跑完、读分之后）

只是加，scheduler 那一格的锁定内容、预检和包列表都不变（测试核对过）。

- [tasks.py](tasks.py)：max 选题的 5 道候选题。题目的公开部分用 B 线的题目表；这里加的是原版要的：练习容器里要删掉的目标输入，以及删掉后 `/app` 可不可以是空的。写的时候只读了 task.toml、题面和 environment/，没读测试和参考答案。
- [protocol.py](protocol.py)：`v3-max-<短名>` 五个格，只有选中的那个会锁定、开跑；它的上限在锁定时按筛查的用时定。用别的题的格先按 scheduler 载入 pilot，再把 pilot 的题换成这一道（和 B 线一样）。锁定文件是 `LOCK.<格名>.json`。
- [preflight.py](preflight.py)：B 线的镜像检查和反向检查（题目刚开始时的容器评两次，都必须是 0 分），再加原 ladder 的练习容器检查，只多一条：表上说可以的题，`/app` 可以是空的。
- max 的格和 scheduler 那一格有两处不同，都在这些格开跑前定下（11/15 复核 Gemini 审计；用户随后把时机消融定为论文的主要证据、原版只跑两端）：
  - **主判断不配对**：我们的组对原版，各取自己完整的块，单侧精确秩和检验，4 项一起用 Holm 校正；只看原版第二阶段的次要比较也一样。用的是 11/14 写好的 [`unpaired`](../method_checks_v1_20261114/unpaired.py)。原版坏了的块不再连带作废我们那一块完整的组。配对的结果照报，消融照旧配对。两边块数少到怎么分开都过不了 Holm 时，记为“不够判”。
  - **平衡排法**：不带记忆的考试总在最前；其余 4 部分用两组 4×4 Williams 方阵排满 8 块，每部分在每个位置、跟在每个别的部分后面都各 2 次。原来的固定轮换总是同一个循环顺序。
- [review.py](review.py) 也收第 3 版新加的三类传输记录（不调工具的回复、被切断的回复再发、Haiku 5xx 重发），按块和部分计数。scheduler 那一格的公开记录锁定时没收这三类，另写了[补记](../rsi_ladder_v3_low_sched_result_v1_20261115/TRANSPORT_SUPPLEMENT.zh-CN.md)。
- 测试多了 6 项，共 15 项。scheduler 那一格的判法和顺序不变（测试核对过）。

### `v3-max-sparql`（11/15 锁定）

筛查按规则只选出 sparql-university（[结果](../task_screen_max_result_v1_20261115/SUMMARY.zh-CN.md)）。那一组的写手交不出笔记，原因是检查只认数字。写手检查放宽成“数字或原样的代码、路径”（[说明](../writer_concrete_v2_20261115/README.zh-CN.md)），11/15 之后开的格都用；这一格就用 sparql。这偏离了筛查补记，锁定文件 `task.deviation` 里写明。

| 上限 | 值 | 依据 |
|---|---|---|
| 时间 | 120 小时，另加每段 30 分钟收尾 | 一块约 6–8 小时，8 块约 50–65 小时 |
| 费用 | 两家合计 $36 | 筛查里 sparql 4 次尝试 Luna $0.096、Haiku $0.039；一块约 74 次尝试的量，约 $2.5（xhigh 试跑第 4 块 $2.79），8 块约 $20–25。Haiku 账上约 $62.07，加上 $36 不超过 $100 |
| 请求 | 40,000 行账本 | 一块约 2,500 行 |
| token | 8 亿 | 和 low 那一格一样（它 9 块用了约 4.95 亿） |

```bash
LADDER_CELL=v3-max-sparql PYTHONDONTWRITEBYTECODE=1 /Volumes/Apple/ResearchRuntime/terminal-bench-v1/venv/bin/python -B -m rsi_ladder_v3_20261113.runner --check
```

```bash
LADDER_CELL=v3-max-sparql PYTHONDONTWRITEBYTECODE=1 /Volumes/Apple/ResearchRuntime/terminal-bench-v1/venv/bin/python -B -m rsi_ladder_v3_20261113.launch --authorization rsi_ladder_v3_20261113/AUTHORIZATION.v3-max-sparql.json
```

数据在 `/Volumes/Apple/ResearchRuntime/effort-ladder-v1/rsi-ladder-max-sparql<1 起>/`。

开跑后的改动（`v3-max-sparql`）：
- 第 1 段 11/15 19:24 主机卡死重启，断在第 1 块原版第一阶段（写了 `ABANDONED.json`，1 笔请求记未知、释放名额）。
- 第 2、3 段开头就停，都没发模型请求：一次是第 1 段留下的容器，一次是 Luna 代理没起来（它在 Colima `default` 虚拟机里）。
- 第 4 段 20:33 停在第 2 块：一帧内存记录晚到 0.1 秒，被判成过期。从第 5 段起，记录过期时先等最多 30 秒（[说明](../pressure_stale_wait_v1_20261115/README.zh-CN.md)）。
- 第 1、2 块都坏了，用户 11/15 说“第 1 2 块都坏了就补两块到结尾”：块数上限 8 → 10，从第 6 段起（第 5 段照旧跑到第 8 块停）。第 9、10 块重复 Williams 方阵的第 1、2 行。时钟和费用上限不变。
- 第 5 段 11/16 03:06 停在第 3 块原版第二阶段：出题者的一笔 Haiku 请求开了头就没下文，记为未知。原版这一部分按规则结束了，但阶段的收尾核对只放过 Luna 的未知请求，整段停了。第 3 块照报不补，从第 6 段起点名的那一笔随阶段收尾（[说明](../haiku_unknown_settle_v1_20261116/README.zh-CN.md)）。第 6 段从第 4 块跑到第 10 块。
- 第 6 段 11/16 10:22 停在第 4 块原版第二阶段：检查员第二次要执行者补证据时，执行者的 900 秒已用完，原版拒绝续跑，报成基础设施错误，锁定规则不认。第 4 块照报不补，从第 7 段起这种情况只结束原版这一部分（[说明](../original_role_budget_v1_20261116/README.zh-CN.md)）。第 7 段从第 5 块跑到第 10 块。
- 第 1–4 块都坏了，用户 11/16 说“再加两块吧，检查问题，别再坏了”：块数上限 10 → 12，从第 8 段起（第 7 段照旧跑到第 10 块停）。第 11、12 块重复 Williams 方阵的第 3、4 行。费用上限 $36 → $42（Claude 定，给多出来的两块；Haiku 的 $100 仍够），时钟 120 小时不变。
- 同时排查了原版练习的代码，补上原版按自己规则停下的另外几种（安全上限、累计预算、准备后预算不够、检查员没要证据就停、连续没动作、越界隔离），从第 8 段起都只结束原版这一部分（[说明](../original_own_stops_v1_20261116/README.zh-CN.md)）。
- 第 7 段 11/16 15:04 停在第 5 块原版第二阶段：执行者用 `dpkg-deb -x` 把软件包解进项目，带进了符号链接。原版收结果前的项目检查没过，补证据那条路径不给重交的机会，报成基础设施错误。第一次排查漏了这种。第 5 块照报不补。第二次把原版抛这类错误的 87 处都过了一遍，从第 8 段起，“项目不合规”“检查员没给 PASS/FAIL”“infra 以外的应急状态”也只结束原版这一部分（[说明](../original_own_stops_v2_20261116/README.zh-CN.md)）。第 8 段从第 6 块跑到第 12 块。
- 第 8 段跑完第 6–11 块，11/18 10:20 停在第 12 块原版第一阶段：原版写经验超过了本机给它的上限（每次 45 分钟、150 轮，`rsi_original_v1` 的 `MEMORY_SECONDS`）。第 12 块照报不补。块数已开满 12，用户在读分前选了“到此为止”，没有再开段。[结果](../rsi_ladder_v3_max_sparql_result_v1_20261118/SUMMARY.zh-CN.md)。
