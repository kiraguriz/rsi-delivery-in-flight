# 检查员对照运行包

在 largest-eigenval 上用 Luna low 做题，比较 Haiku high 和 Muse low、high、max。每个单元由独立的运行进程执行一组，共 8 次尝试，最多 4 次并发。执行者没有停止工具，Luna high 写的笔记只发给笔记就绪之后开始的尝试。总共 4 块、16 组、128 个计划位置。[实验设计](../checker_compare_design_v1_20261125/DESIGN.zh-CN.md)

| 块 | 单元运行顺序 |
|---|---|
| 1 | k1-h、k1-ml、k1-mh、k1-mx |
| 2 | k2-ml、k2-mx、k2-h、k2-mh |
| 3 | k3-mx、k3-mh、k3-ml、k3-h |
| 4 | k4-mh、k4-h、k4-mx、k4-ml |

## 冻结和运行

下面的命令供正式实验使用。使用 Bash，工作目录为包的上一级 `10_rsiagent_self_improvement`。运行数据沿用 `/Volumes/Apple/ResearchRuntime/cline-v1`，运行名为 `rsi-ckcmp1-<单元>-<段号>`。

```bash
PY=/Volumes/Apple/ResearchRuntime/terminal-bench-v1/venv/bin/python
PKG=rsi_checker_compare_v1_20261125
results="$PWD/rsi_checker_compare_result_v1_20261125"
```

1. **逐单元写锁。** 锁中有组排程、整轮次序、检查员身份、写手规则和预算。已有锁会触发独占创建错误。

   ```bash
   while IFS= read -r cell; do
     CLINE_CELL="$cell" "$PY" -B -m "$PKG.write_lock" || break
   done < <("$PY" -B -c 'from rsi_checker_compare_v1_20261125.plan import DRIVE_ORDER; print(*DRIVE_ORDER, sep="\n")')
   ```

2. **由 Claude 准备批准文件并冻结提交。** 每个单元对应包内一份 `AUTHORIZATION.<单元>.json`。沿用旧运行器的格式，`run_family` 填 `rsi-ladder`，`cell_id` 填该单元，`approved_by_user` 和 `user_approval_text` 据实际授权填写。`cell_limits` 必须与单元锁的 `limits` 加上 `work_seconds` 完全相符。冻结包、16 份锁和相应批准文件后再开跑。

3. **启动驱动。** 无参数时按表中次序运行尚无运行目录的单元。驱动为每个单元先执行 `runner --check`，通过后才启动并等待运行进程。检查失败、进程失败、组未完整结束或清理失败都会停下，保留现场。

   ```bash
   "$PY" -B -m "$PKG.drive"
   ```

   可以点名单元及段号，例如 `"$PY" -B -m "$PKG.drive" k1-ml:2`。先核对上一段的结束记录和块开始标记。每个单元只准开始一组，已开始的故障组照报。尚未开始组的单元可按旧包的剩余预算和时间接段。

## 锁公开记录与读分

1. **逐个单元审查并锁定。** 先看 `--show`，核对身份、开工位置、交卷和放行、时限、笔记、重发、账本及清理。形成该单元的实际审查意见后，再单独执行 `--lock`。以 `k1-h` 为例，`review_comment` 由审查人填写。

   ```bash
   cell=k1-h
   CLINE_CELL="$cell" "$PY" -B -m "$PKG.review" --show
   CLINE_CELL="$cell" "$PY" -B -m "$PKG.review" --lock \
     --out "$results/$cell" --comment "${review_comment:?请填写本单元审查意见}"
   ```

   每份 `PUBLIC_REVIEW.json` 只写一次。按设计逐份提交锁好的公开记录，包含中断单元。

2. **汇总后读分。** 全部已运行单元都结束、公开记录都锁好并提交后，汇集这些单元的目录。先执行第一条比较命令，核对其输出后再执行第二条。

   ```bash
   reviews=()
   for folder in "$results"/k*-*; do
     [[ -f "$folder/PUBLIC_REVIEW.json" ]] && reviews+=("$folder")
   done
   "$PY" -B -m "$PKG.compare" --public "${reviews[@]}"
   "$PY" -B -m "$PKG.compare" --out "$results" "${reviews[@]}"
   ```

   `--public` 也可单独核对一个单元。`--out` 先核对所有已有运行目录的单元和段，再读两次原生评分并独占发布 `COMPARE.json`。未启动的单元列在 `coverage.missing`。

## 结果怎么读

- `public.cells`、`public.arms` 给出每个单元和每种检查员的公开数字。交卷次数来自执行者的 `done` 事件，放行次数来自公开的 `verify2` 判定头。放行准确率的单位是获得过放行的**位置**。同一位置多次声明做完，每次都计入交卷数。
- `first`、`second` 给出两次原生评分各自的组内计数、来源结果、检查员合计和判定。`grade_agreement` 给出两次均有分的位置数及不一致清单。每种检查员的放行准确率附 95% Clopper–Pearson 区间。三个 Muse 档位各对 Haiku 做双侧 Fisher 精确检验，再对三个 p 值做 Holm 校正。
- 距最高放行准确率**严格小于** 10 个百分点的 Muse 档位进入并列集，再按到时限次数、检查员费用和档位从低到高挑选。选中档位的准确率至少为 Haiku 减 10 个百分点，且每组平均做对数至少为 Haiku 减 1 次时，读作 `not_worse`。两个门槛都含边界。缺少判断所需的放行资料时见 `incomplete` 和相应空值。
- `checker_usd`、`total_usd`、`checker_requests` 按组内账本归属统计。检查员请求数含数 token 请求，后者另列为 `checker_count_requests`。含技术自检的全段费用和请求数列在 `process_total_usd`、`process_checker_usd`、`process_checker_requests`。组用时沿用 `practice_seconds`，`timed_groups` 给出有用时记录的组数。

## 与 v3、v4 的衔接

Haiku 沿用 v4 的缓存、重发和未知请求处理。Muse 沿用 v3 的重发、未知请求处理和保留完整历史的做法。单元档位覆盖进程内客户端的 `cfg['effort']`，生成、数 token、技术自检和重发都使用该档位。两条路均安装 `ledger_read_wait_v1_20261124` 和 `writer_concrete_v3_20261124`。本轮只识别表中 16 个单元。[Haiku 旧包](../rsi_cline_v4_20261124/README.zh-CN.md) · [Muse 旧包](../rsi_cline_v3_20261124/README.zh-CN.md)

每单元上限为 2.5 小时（2 小时工作、30 分钟收尾）、$10、4,000 笔请求、6,000 万 token；检查员看守 Haiku 单元 $5.5、Muse 单元 $2。整轮为 16 小时、$20、40,000 笔、5 亿 token，其中 Haiku $8、Muse $6（看守和 Haiku 的整轮数是 Claude 审查时改的，见[审查记录](REVIEW_CLAUDE.zh-CN.md)和[设计的补充](../checker_compare_design_v1_20261125/ADDENDUM_1.zh-CN.md)）。整轮核算只读三本账中本轮前缀的记录。单元只向 Luna 和本单元检查员的两本账登记或预留。开跑检查计入在途预留，Haiku 全账本上限 $99，Muse $140。Haiku 一笔 32,000 输出上限的生成请求预留 $1.08，四个尝试同时各有一笔在途时预留 $4.32，$5.5 的看守放得下；Muse 一笔预留 $0.348，四笔 $1.39。[交付时的核对事项](DELIVERY_REPORT.zh-CN.md)
