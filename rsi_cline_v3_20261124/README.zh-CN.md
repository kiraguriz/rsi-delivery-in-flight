# C 线第二批的 Muse 检查员运行包

本包用 Muse Ember（`muse-ember-1.0`，high）运行两个试跑组、入选题的重探和整格正式实验。Luna 执行者、写手、四组的工具和笔记送达规则沿用 v2。正式格仍是 6 块，每块四组，每组 8 次尝试，坏块照报。试跑和重探均不进正式判断。[第二批设计](../rsi_cline_design_v2_20261124/DESIGN.zh-CN.md)

| 单元 | 来源和用途 |
|---|---|
| `c1-low-eig` | v1 的 Haiku 正式格，只供合判和试跑对照 |
| `cq-*`、`c2-*` | v2 的 Haiku 探查、正式格。入选次序以 v2 的 `SELECTION.json` 为准 |
| `mt-low-eig-a`、`mt-low-eig-c` | Muse 首次使用前的试跑，各一块一组。A 能放弃，C 不能，两组的笔记都只给之后开工的人 |
| `mq-<档位>-<短名>` | 对应候选的 Muse 重探，一组 A |
| `m2-<档位>-<短名>` | 同题同档的 Muse 正式格，和对应的 `c2-*` 用相同种子和块序 |

九个后缀按 v2 次序是 `none-relog`、`medium-lste`、`none-hterm`、`medium-gcov`、`none-fixgit`、`medium-wcomp`、`none-kvgrpc`、`none-constr`、`none-modsci`。只有 none 单元在本进程登记 none 档位。

## 操作顺序

以下命令供 Claude 在相应单元获准后使用。从研究目录 `10_rsiagent_self_improvement` 执行。先把 `results`、`haiku_results` 分别设为本包和 v2 结果目录的绝对路径。`review_comment` 填本次实际审查意见。每条模块命令都使用独立解释器。

```bash
PY=/Volumes/Apple/ResearchRuntime/terminal-bench-v1/venv/bin/python
PKG=rsi_cline_v3_20261124
eig=rsi_cline_eig_result_v1_20261124/c1-low-eig
selection="$haiku_results/SELECTION.json"
```

### 1. 两个试跑组

先设 `cell=mt-low-eig-a`，再设 `cell=mt-low-eig-c`。两个单元各自走完下面的流程。写锁之后，按 v2 的授权格式准备 `AUTHORIZATION.<单元>.json` 并冻结代码、锁和批准文件。运行入口会核对冻结状态、余额和原段号。每个单元结束后先锁公开记录。

```bash
CLINE_CELL="$cell" "$PY" -B -m "$PKG.write_lock"
# 此处完成该单元的批准和冻结
CLINE_CELL="$cell" "$PY" -B -m "$PKG.runner" --check
"$PY" -B -m "$PKG.drive" "$cell"
CLINE_CELL="$cell" "$PY" -B -m "$PKG.review" --lock --out "$results/$cell" --comment "$review_comment"
"$PY" -B -m "$PKG.trial_compare" "$results/$cell" "$eig"
```

对照按组列出 Muse 和历史同组的数，并给出 Haiku 的最小值、中位数、最大值和有值的组数。交卷按执行者每次调用 `done` 计，同一人可以交多次。放行按交卷那一回检查员明确给出的 `pass` 计。另报放弃与到时限的位置数、笔记及就绪秒数、检查员花费和请求数、已知截断及无结果请求数。请求数含数 token 和明确的 429；技术自检在组外。缺少执行者动作日志会列出位置，相应计数留空。历史中已开始的残组也列出，见每组的 `started` 和 `finished`。

Claude 完成公开对照后，如需看放行位置的首次原生评分，单独加 `--first-score`。只读这些位置的首次分，缺分单列，按位置计一次。

```bash
"$PY" -B -m "$PKG.trial_compare" --first-score "$results/$cell" "$eig"
```

### 2. 按入选次序重探

两个试跑组跑通后，Claude 依次核对 v2 入选题和 Haiku 余额。对分给 Muse 的题，设 `cell=mq-<档位>-<短名>`，执行上面的写锁、批准冻结、检查、运行和锁公开记录五步。然后执行：

```bash
"$PY" -B -m "$PKG.selection" --public --selection "$selection" "$results/$cell"
"$PY" -B -m "$PKG.selection" --out "$results" --selection "$selection" "$results/$cell"
```

第一条只看公开证据。第二条读首次评分，写一次 `MUSE_PROBE.<单元>.json`。五项都过才可进入正式格：组干净且八个首次评分齐全、笔记通过检查、没带笔记开工的位置中至少两次放弃、来源首次评分正确、Muse 组内费用不超过 $0.25。输出记入 v2 选题表摘要和本次公开记录摘要，供复核。

### 3. Muse 正式格

Claude 按重探实测填写 [budget.py](budget.py) 中该 `m2-*` 的总费用、请求数、token 数、时钟和 Muse 费用上限，再写锁。默认全为零，启动会被拒绝。用第一节的写锁、批准冻结、检查、运行和锁公开记录命令，把 `cell` 换成对应的 `m2-*`。每格六块始终使用同一检查员。驱动遇故障停下，经复核处理后可用 `"$PY" -B -m "$PKG.drive" "$cell:2"` 接第 2 段，实际段号看现场；已经开始的块不补跑。

### 4. 合判

下面以一个 v2 正式格和一个 v3 正式格为例。`haiku_cell`、`muse_cell` 换为实际完成或中断的不同入选题；按实际运行的单元显式列出目录。先看公开表，再出正式结果。

```bash
"$PY" -B -m "$PKG.analyze" --public --selection "$selection" \
  "$eig" "$haiku_results/$haiku_cell" "$results/$muse_cell"
"$PY" -B -m "$PKG.analyze" --out "$results" --selection "$selection" \
  "$eig" "$haiku_results/$haiku_cell" "$results/$muse_cell"
```

分析逐格核对所属包的锁、运行名、锁摘要、块序和组内账本费用。同一个点传入两种正式格会报错。缺席的入选题列在 `public.coverage.missing`。最后一条命令读取两次原生评分，写一次 `ANALYSIS.json`。`formal` 合并旧题和新题，`new_only` 只算新题，`stop_successes_new` 单独判断新题的 B−A 做对数，`final` 沿用 v2 的配对下限和读法。每题等权，`checkers` 和 `per_cell` 标出各题的检查员。[v2 判断说明](../rsi_cline_v2_20261124/README.zh-CN.md)

## 和 v2 不同的预算及记录

三种运行前缀共用 60 小时、$45、70,000 个请求、15 亿 token。Haiku 整轮 $16，Muse 整轮 $20，Muse 全账本硬上限 $140。每个试跑或重探单元有 2.5 小时、$10、4,000 个请求、6,000 万 token，其中 Muse $4。新段扣除原单元之前各段的已用量。每笔请求按 Muse 配置实时预留，32,000 输出上限的一笔生成预留 $0.348。

Muse 的锁、段记录和公开审查都有检查员元数据；组内检查员费用用 `checker_usd`。旧 Haiku 公开记录继续按原字段读取。现场根目录仍是 `/Volumes/Apple/ResearchRuntime/cline-v1`，本包运行名以 `rsi-cline3-` 开头。未改动的 v2 只认识前两种前缀；若执行顺序需要从 Muse 回到 v2，Claude 应按 v3 的三本账重新核对整轮余量。

Muse 的请求收到服务器明确回的 500、502、503、529 时照 Haiku 的办法重发（最多 3 次，失败的那一笔按预留记账；用户 11/24 定，见 [muse_error_resend.py](muse_error_resend.py)）；断流、没有回应、504 保留为未知请求，不重发。检查员的对话长到 Haiku 那条路要压缩的地方时，Muse 不压缩，带着完整的对话接着发，每次记一条 `COMPACTIONS_SKIPPED.jsonl`。这两条是交付之后 Claude 改的，见[审查记录](REVIEW_CLAUDE.zh-CN.md)。详细证据、离线结果及开跑前的核对项见[交付报告](DELIVERY_REPORT.zh-CN.md)。
