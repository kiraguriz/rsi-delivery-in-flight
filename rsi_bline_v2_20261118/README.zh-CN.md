# B 线正式轮

同一道题练 8 次。空出一个位置就补一个。写手交出笔记时，`on_finish` 马上把它送给还在做题的同伴，`new_only` 只给后来开工的同伴。主判断看这两组练完的用时、做对数和 token。每道入选题固定 8 块。scheduler × low 是开发题，单列。[正式计划](../rsi_bline_design_v2_20261118/FINAL_PLAN.zh-CN.md)

## 怎么跑

从研究目录 `10_rsiagent_self_improvement` 执行。先跑本包的离线测试。

```bash
PY=/Volumes/Apple/ResearchRuntime/terminal-bench-v1/venv/bin/python
PKG=rsi_bline_v2_20261118
env -u BLINE_CELL -u LADDER_LEG PYTHONDONTWRITEBYTECODE=1 "$PY" -B -m pytest -q -p no:cacheprovider "$PKG/test_bline2.py" "$PKG/test_analysis.py"
```

筛查结束后，Claude 按第二批 `SELECTION.json` 的 `all_taken`（两批合计）取题。单元名前缀从 `s2-`、`s3-` 换成 `b2-`。至少入选三道新题才开跑。Claude 填好每个单元的预算、检查员上限、时钟、预测和批准文件。当前预算占位值为零。以下用 `b2-low-mjcf` 演示一个入选单元。

```bash
cell=b2-low-mjcf
BLINE_CELL="$cell" "$PY" -B -m "$PKG.write_lock"
# Claude 审过并提交代码、单元锁和批准文件后
BLINE_CELL="$cell" "$PY" -B -m "$PKG.runner" --check
```

每个要跑的单元各写一次锁。驱动按命令行的次序跑，每次一个单元。下例的三个新题名要换成实际入选的全部单元。开发题放最后。

```bash
"$PY" -B -m "$PKG.drive" b2-low-mjcf b2-low-ptcli b2-medium-eig b2-low-sched
```

驱动记下时间、单段上限、发起和结束情况。遇到故障会停下并保留现场。接续时，在当前单元名后加段号，例如 `b2-low-mjcf:2`，再列余下的单元。已经开始的块照报。现场在 `/Volumes/Apple/ResearchRuntime/bline-v2`。

## 锁公开记录，再读分

先把 `results` 设为本轮结果目录，把 `selection` 设为筛查生成的 `SELECTION.json` 路径。每个已结束的单元各执行一次第一条命令，填入审查意见。后两条命令收集结果目录里的单元记录。

```bash
BLINE_CELL="$cell" "$PY" -B -m "$PKG.review" --lock --out "$results/$cell" --comment '本单元的公开审查意见'
"$PY" -B -m "$PKG.analyze" --public --selection "$selection" "$results"/b2-*
"$PY" -B -m "$PKG.analyze" --out "$results" --selection "$selection" "$results"/b2-*
```

`--public` 只用锁定记录和账本。它列出笔记就绪前的用时、创建于就绪前的请求成本，以及在途同伴的去向。最后一条命令才读取每个已开始位置的两次原生评分，写一次 `ANALYSIS.json`。做对数只用第一次评分。`grade_agreement` 列出两次都有分的位置数和分数不一致的位置。只收齐部分单元也能分析。结果列出缺的入选单元和开发题。省略 `--selection` 时，只能列出全部候选中缺哪些。阶段分析和最终分析各用一个输出目录。

## 怎么读结果

- 两个对照组各自完整、8 个位置都有首次分数，用时和成本齐全，练习期间也没有未知或归不了组的请求，就保留这一对。后续组中断时也照算。`public.groups` 的 `block_finished` 标出整块是否跑完。已跑完的块若与组的公开记录对不上，分析会在读分前报错。
- `formal.primary` 给出每题哪些块成对、哪几块先跑在途送达、效应量、95% 区间和精确单侧 p。用时和 token 的比值是左组除以右组，小于 1 表示左组用得少。做对数用左组减右组。各题等权。
- 两份 token p 值取大值，再和用时、做对数一起作 Holm 校正。至少三题各有 6 对，才作主判断（11/19 前还要求合计 24 对，见文末“开跑前的改动”）。区间按题对块重抽 10,000 次。有题只剩一对时，该项仍报点估计，区间标成无法计算。
- `wave` 是对按波同步的次要比较。`sequential` 在三组都可用的同一批块上报两个顺序组比值。如果某一对还有可用块，`all_eligible_pairs` 也报这些块算进去的结果。`sensitivity` 保留已知分数，把因未知请求缺失的成绩按对在途送达最不利（在途送达组算错、另一组算对）和最有利各重判一次。`excluding_previously_used` 去掉以前用过的两题。`development` 单列 scheduler。
- `public.groups` 逐组列笔记就绪时的在途同伴、之后还有请求的人和实际收到的人。`scored_groups` 给出其中收到后做对的人数。`all_positions` 按单元和方式列出计划、已开始、做对、已知失败、未知、未开始和成本。未完块也在表里。
- 账本每一行算一次请求，含重发前的失败和计数请求。各组费用含写手。`usd` 合计账面估价和未知请求预留，Luna 的实际现金价未知。`booked_tokens` 是账本实记或预留。`tokens` 和 `tokens_upper` 是检验的两份口径。Haiku 的错误回执缺少逐请求输入上界时，用同一位置上一笔数 token 请求数出的输入；连这个也没有，才用客户端预留的上下文上界。输出上限按该笔预留拆出。计数请求两份都为零。无归属的账目在 `public.ledger.unassigned` 单列。

## 开跑前的改动（11/19，外部审查之后）

用户请 Gemini 4 Neon 只读审查了路线、方法、代码和配置。逐条核对和取舍见[核对记录](../gemini_review_check_v1_20261119/README.zh-CN.md)。改动都在第一笔正式请求之前，第二批筛查的分还没读：

- 认第二批的三个点（`b2-low-pmars`、`b2-none-ptcli`、`b2-medium-mjcf`，种子另起）；build-pmars 进题表，none 档位只在那个单元的进程里加进档位表。
- 检查员的未知请求只结束发出它的那次尝试，和 Luna 的一样（[haiku_unknown.py](haiku_unknown.py)）。以前会让整段停下、丢掉这一块剩下的组。
- 每个单元单列检查员上限 `CELL_HAIKU_USD`：这一段的检查员客户端按“上限减去前几段已占的”登记，账本自己拦；轮次和总账的检查按它算，不再把整个单元预算都算成检查员的。
- 检查员报错重发的那一笔，token 按同一位置上一笔数出的输入记，不再记成 100 万。
- 敏感性分析改成对在途送达最不利、最有利两种填法。
- 主判断的门槛改成至少三题各 6 对。
- 公开记录多收七种传输日志的计数；分析按结束方式列出做对的次数；用时或 token 不大于零的组排除。

第二批筛查读分之后又加了一项（11/19 05:00，仍在第一笔正式请求之前），只多存一份记录，不改任何行为：

- 每块的循环出错时，把出错位置存到这一段目录里的 `FAILURE_TRACE.txt`。起因：第二批筛查有一段停在 sqlite 的“database is locked”上，`FAILURE.json` 只有错误文字，定位不到是哪一句（[第二批总结](../task_screen_bline_v2b_result_v1_20261119/SUMMARY.zh-CN.md)）。不重试、不改判断。

## 这一轮跑的单元和上限（11/19 发起前定）

用户 11/19 看了两批筛查的结果，对“正式轮用这 3 道题、每题 8 块，照原计划开，可以吗？”答“可以按计划开”。入选的是两批合计的 3 道题（[第二批的选题结果](../task_screen_bline_v2b_result_v1_20261119/SELECTION.json)）。按入选的先后跑，开发题最后：

| 次序 | 单元 | 题 × 档位 | 时钟 | 美元 | 其中检查员 | 请求 | token |
|---|---|---|---|---|---|---|---|
| 1 | `b2-medium-eig` | largest-eigenval × medium | 18 小时 | $15 | $10 | 18,000 | 2.2 亿 |
| 2 | `b2-high-sparql` | sparql-university × high（以前用过） | 16 小时 | $15 | $10 | 13,000 | 1.6 亿 |
| 3 | `b2-medium-mjcf` | tune-mjcf × medium（以前用过） | 28 小时 | $12 | $7 | 14,000 | 1.2 亿 |
| 4 | `b2-low-sched` | scheduler × low（开发题，单列） | 26 小时 | $18 | $10 | 15,000 | 4.5 亿 |

- 这些是保险上限，不是预计花费。按筛查实测，四个单元合计约 40–50 小时、约 $17，其中检查员约 $10–11。怎么算的写在 [budget.py](budget.py) 里。
- 时钟比预计用时长出一个“最坏的一块”（900 秒的题 6.2 小时，scheduler 9.7 小时）：运行器要剩下这么多才肯开下一块。
- 每一段开跑前检查：整轮已用的加上这个单元还剩的上限，不超过整轮上限（96 小时、$54、6 万请求、12 亿 token，检查员 $25）。所以检查员这一轮不会超过 $25，账本不会超过 $93.83。
- 每题固定 8 块，坏块照报、不补块、不重跑。门槛是三道题各至少 6 对。
- 各题的预测已锁定：[PREDICTIONS.json](../bline_predict_v2_result_v1_20261119/PREDICTIONS.json)。

## 文件

| 文件 | 作用 |
|---|---|
| [plan.py](plan.py)、[modes.py](modes.py) | 选点、块次序、顺序组和送达核对 |
| [protocol.py](protocol.py)、[write_lock.py](write_lock.py)、[judgment.py](judgment.py) | 单元设定、事前封存、检验和区间 |
| [budget.py](budget.py)、[runner.py](runner.py)、[launch.py](launch.py)、[drive.py](drive.py) | 预算、开跑检查、单段和跨单元接续 |
| [review.py](review.py)、[accounting.py](accounting.py)、[analyze.py](analyze.py) | 公开记录、账本归类、分析 |
| [haiku_unknown.py](haiku_unknown.py) | 检查员的未知请求只结束那次尝试 |
| [test_bline2.py](test_bline2.py)、[test_analysis.py](test_analysis.py) | 串行离线测试 |
