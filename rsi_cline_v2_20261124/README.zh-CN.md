# C 线第二批运行包

第二批按固定次序给九道候选题换档位探查，取前三道过关的新题。正式轮沿用第一版已经完成的 largest-eigenval × low，新题里放得进 Haiku 额度的由本包运行；放不进的整格改用 Muse Ember 当检查员，由下一版的包运行（见设计）。每题 6 块，每块四组，每组 8 次尝试、最多 4 人同时做，空一个位置补一个。坏块照报，已开始的块不补跑。

| 组 | 模式 | 能自己放弃 | 笔记给谁 |
|---|---|---|---|
| A | `new_only`（nw） | 能 | 笔记就绪后才开工的人，第一次请求送达 |
| B | `on_finish`（of） | 能 | 同 A，也给还在做的人，下一次请求送达 |
| C | `new_only_free`（nx） | 不能 | 同 A |
| D | `on_finish_free`（fx） | 不能 | 同 B |

**none 档位。** 共用的档位表只列了 low 到 max。和 11/19 的筛查、B 线的包一样，只在 none 档位单元自己的进程里把 none 加进表（`protocol.py`），并记在这个单元每一段的 `LEG.json` 里（`runner.py` 的 `EFFORT_NONE`）；medium 单元的档位表不变。执行者的请求带 `reasoning.effort = none`，写手仍是 Luna high，检查员仍是 Haiku high。

## 从探查到读分

从研究目录 `10_rsiagent_self_improvement` 执行。先把 `results` 设为本批结果目录的绝对路径，把 `review_comment` 设为审查该单元公开记录后写的意见。每次写锁、检查、运行和审查都用独立进程。

```bash
PY=/Volumes/Apple/ResearchRuntime/terminal-bench-v1/venv/bin/python
PKG=rsi_cline_v2_20261124
eig=rsi_cline_eig_result_v1_20261124/c1-low-eig
```

1. **探查。** 按下表逐题跑一个 A 组。新包的运行名以 `rsi-cline2-` 开头。每个单元写一次锁，备好对应的 `AUTHORIZATION.<单元>.json`，在冻结代码、锁和批准文件后做开跑检查。每个单元结束后先锁定公开记录。

   | 次序 | 单元 | 次序 | 单元 | 次序 | 单元 |
   |---|---|---|---|---|---|
   | 1 | `cq-none-relog` | 4 | `cq-medium-gcov` | 7 | `cq-none-kvgrpc` |
   | 2 | `cq-medium-lste` | 5 | `cq-none-fixgit` | 8 | `cq-none-constr` |
   | 3 | `cq-none-hterm` | 6 | `cq-medium-wcomp` | 9 | `cq-none-modsci` |

   ```bash
   cell=cq-none-relog
   CLINE_CELL="$cell" "$PY" -B -m "$PKG.write_lock"
   CLINE_CELL="$cell" "$PY" -B -m "$PKG.runner" --check
   "$PY" -B -m "$PKG.drive" "$cell"
   CLINE_CELL="$cell" "$PY" -B -m "$PKG.review" --lock --out "$results/$cell" --comment "$review_comment"
   ```

2. **选题。** 每次传入截至当时已锁定的全部探查记录。五条门槛沿用第一版：组干净且 8 次都有首次评分、笔记通过检查、开工时没有笔记的尝试里至少 2 次自己放弃、来源首次评分正确、检查员花费至多 $0.25。先看公开指标，再读分看进度。凑足三道过关新题或九题用尽时发布一次选题表。至少一道新题过关，连同旧题才能开正式轮。

   ```bash
   "$PY" -B -m "$PKG.selection" --public "$results"/cq-*
   "$PY" -B -m "$PKG.selection" --progress "$results"/cq-*
   "$PY" -B -m "$PKG.selection" --out "$results" "$results"/cq-*
   ```

3. **正式轮。** 从 `SELECTION.json` 的 `taken` 依次取 `c2-*`。每题检查员费用按探查实测的 24 × 1.5 倍估，至少 $1.20。把已用费用和同时在途的 $4.32 预留计入 $16 上限，按次序加入放得下的题。由 Claude 在 `budget.py` 填实际要跑的正式单元上限，包括时钟、花费、请求、token 和检查员花费，然后按第 1 步逐题写锁、冻结、检查和运行。例如，若选中 `c2-medium-lste`，将第 1 步的 `cell` 设为这个名字。驱动遇到故障会停；处理故障后用 `"$PY" -B -m "$PKG.drive" "$cell:2"` 从第 2 段接续，段号按现场替换。

4. **锁公开记录，再读分。** 每个实际运行的新正式单元都执行第 1 步的 `review --lock`。分析同时传入第一版已有的公开记录和本批所有新正式记录。程序逐个核对各自的单元锁、运行名、锁摘要、实际排程和账本。最后一条命令才读取正式单元的两次原生评分，写一次 `ANALYSIS.json`。

   ```bash
   "$PY" -B -m "$PKG.analyze" --public --selection "$results/SELECTION.json" "$eig" "$results"/c2-*
   "$PY" -B -m "$PKG.analyze" --out "$results" --selection "$results/SELECTION.json" "$eig" "$results"/c2-*
   ```

## 与第一版的差别

- 两批共用现场目录 `/Volumes/Apple/ResearchRuntime/cline-v1`。两种运行前缀的请求、token、费用和机器时间合计使用原有上限：60 小时、$45、70,000 个请求、15 亿 token，其中 Haiku $16，Haiku 全账本上限 $99。探查每题 2.5 小时（含收尾）、$10、4,000 个请求、6,000 万 token，其中 Haiku $8。新正式单元预算初始为零。
- 本批复用现有题目文件和镜像，省去试跑。候选次序是在看过第一批分数后定的。探查数据只用于选题。整批从第 1 段起使用账本忙时多等到 60 秒的修复。
- `c1-low-eig` 沿用第一版锁和运行名。分析直接读取旧的公开记录；本包的写锁和启动入口均拒绝这个单元。

## 怎么看分析

- `formal` 按第一版规则合并旧题和实际运行的新题。第一步比 D 对 C 的用时、做对数和 token，三项做 Holm 校正；token 取两种记法中较大的 p。第二步比 D 对 C 的好处与 B 对 A 的好处，用时和做对数一起校正。每道题等权。B 对 A 的区间仍按预设范围解读。
- `new_only` 对新题重复这两步，替代旧字段 `excluding_eig`。两道新题各有至少 5 个四组都齐的块时，`final` 给新题读法，并说明与合并读法是否一致。配对不足时采用合并读法，注明旧题在定第二批之前已读分。
- `stop_successes_new` 单独检验新题的 B−A 做对数。输出差值、95% 区间、单侧精确置换 p、分母和读法。两道新题各有至少 5 对合格的 B、A 才判，显著性水平 0.05。
- `per_cell`、`second_grade`、`eig_second_grade`、`grade_agreement`、`sensitivity` 可分别复核各题、第二次评分、旧题第二次评分、两次评分一致性和未知请求的影响。`tools`、`peers`、`all_positions`、`public.before_note` 给出停止工具的效果、在途同伴的去向、全部位置和笔记就绪前成本。

[第二批设计](../rsi_cline_design_v2_20261124/DESIGN.zh-CN.md) · [第一版运行包](../rsi_cline_v1_20261123/README.zh-CN.md) · [交付报告](DELIVERY_REPORT.zh-CN.md)
