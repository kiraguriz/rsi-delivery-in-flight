# F 线运行包

这个包测量同组笔记对在途同伴的影响。两组人共用一个写手和一份笔记。笔记落板时，随机分到 `deliver` 的同伴在下一次请求收到笔记，分到 `withhold` 的同伴在这次尝试中始终收不到。落板后补位的人从第一笔请求开始带笔记。研究范围和事先预测见[设计](../rsi_fline_design_v1_20261127/DESIGN.zh-CN.md)。

| 运行次序 | 单元 | 题目与执行者 | 块数 | 花费／请求／token 上限 | Haiku 看守 |
|---|---|---|---:|---|---:|
| 1 | `f1-low-eig` | largest-eigenval × low | 20 | $14／35,000／4 亿 | $7 |
| 2 | `f1-low-sched` | llm-inference-batching-scheduler × low | 20 | $18／40,000／6 亿 | $7 |

每块只有一个 `split_free` 组，短名 `sx`。每组 8 次尝试，最多 4 个并发，相邻开始至少间隔 40 秒。全轮计划 320 个位置，坏块占用原编号。全轮上限为 48 小时、$40、100,000 笔、12 亿 token，其中 Haiku $14。进程内 Haiku 账本硬上限为 $125。现场根目录为 `/Volumes/Apple/ResearchRuntime/fline-v1`，运行标识以 `rsi-fline1-` 开头。

按每块 `2 × (执行者时限 + 600) + 300` 秒、每单元 20 块及 1,800 秒清理预留，两个单元的时钟上限依次为 **67,800 秒**和 **103,800 秒**。第二个单元首次开跑要预留 28 小时 50 分钟；整轮上限 48 小时，第一个单元即使用满 18 小时 50 分钟，第二个单元也能通过开跑检查（Claude 审包时把整轮上限从 44 小时改成 48 小时，原因就在这里）。

## 从 E 线到 F 线

- 执行者只带 `program`、`done`。写手使用 Luna high，检查员使用 Haiku high。
- 调度器登记第一个通过检查的尝试结束时，组进入 `waiting`，暂停补位，在途尝试继续。笔记落板、写手结束而无笔记、从登记起单调钟满 60 秒，三者中先发生的确定唯一放行原因。写手遇到未分类异常时，调度器终止该组。超时后，已经发出的请求可以结束，迟到交稿记在 `LATE_NOTE.json`，写手在发送后续请求前检查是否已经超时。
- `BARRIER.json` 的 `source_epoch`、`registered_epoch`、`released_epoch` 是三个墙钟时刻。`source_to_registered_seconds` 是前两个时刻之差，`waited_seconds` 是单调钟实测的登记至放行时间。`deadline` 是墙钟上的预计截止时刻。审查用调度事件的先后核对等待期间的开始登记。落板时在途名单可以为空，这种组计一份笔记、零个随机同伴。
- 两个单元等权。做对比较普通比例差，时间比较平均剩余秒数之比。两项都在组内固定实际两边人数，做对精确计算，时间重分 200,000 次。每项独立核对人数和方向，然后做 Holm 校正。

## 使用顺序

以下命令均从 `10_rsiagent_self_improvement` 执行。`results` 指向本轮实际选定的结果目录。各单元单独启动 Python 进程。

```bash
PY=/Volumes/Apple/ResearchRuntime/terminal-bench-v1/venv/bin/python
PKG=rsi_fline_v1_20261127
results="$PWD/rsi_fline_result_v1"
cells=(f1-low-eig f1-low-sched)
```

1. **Claude 写两份协议锁并核对。** 每份独占创建一次。

   ```bash
   for cell in "${cells[@]}"; do
     CLINE_CELL="$cell" LADDER_LEG=1 "$PY" -B -m "$PKG.write_lock" || break
   done
   ```

2. **备批准文件并冻结提交。** Claude 根据真实授权为每个单元准备 `AUTHORIZATION.<单元>.json`，核实授权原话及适用范围。共享入口核对 `approved_by_user`、`run_family`（`rsi-ladder`）、`cell_id`、`user_approval_text` 和 `cell_limits`。最后一项取该锁的三项 `limits` 加 `work_seconds`。核对后冻结提交运行包、配置、两份协议锁及对应批准文件，再进入运行阶段。

3. **运行。** 默认驱动依次选择尚未开过的单元，每段先执行 `runner --check`。段落未干净结束就停下并保留现场。查明原因后可显式指定续段，例如 `"$PY" -B -m "$PKG.drive" f1-low-eig:2`。

   ```bash
   "$PY" -B -m "$PKG.drive"
   ```

4. **逐单元查看公开记录。** 先选刚结束的单元，运行 `--show`。核对来源结束和登记两个时刻、放行原因、登记名单、重算的分配、送达审计、迟到笔记和中断记录。

   ```bash
   cell=f1-low-eig
   CLINE_CELL="$cell" "$PY" -B -m "$PKG.review" --show
   ```

   将该单元的实际审查意见赋给 `review_comment`，再单独执行下面这条命令并提交该公开记录。`f1-low-sched` 按同样顺序独立查看、锁定和提交。

   ```bash
   CLINE_CELL="$cell" "$PY" -B -m "$PKG.review" --lock \
     --out "$results/$cell" --comment "$review_comment"
   ```

5. **两份公开记录均锁定并提交后，先看公开汇总，再一次读分。** `--out` 逐一核对已有编号运行目录的覆盖情况，读取首次及第二次评分，独占写入 `ANALYSIS.json`。全轮提前结束且有单元从未启动时，只传已有的锁好目录，人数门槛仍按两个单元计算。

   ```bash
   reviews=("$results/f1-low-eig" "$results/f1-low-sched")
   "$PY" -B -m "$PKG.analyze" --public "${reviews[@]}"
   "$PY" -B -m "$PKG.analyze" --out "$results" "${reviews[@]}"
   ```

## 读结果

`reading` 是首次评分的正式读法，`first_grade.text` 按做对、时间的次序给出设计原句。`first_grade.correctness.main`、`worst`、`best` 分别报告有分同伴、最坏及最好填法的比例差与精确 p。`first_grade.time` 给出两边平均剩余秒数、单元比值、总体几何平均比和重分 p。

每个单元每项至少要有 6 个双边组、每边 10 人。做对只数该次评分有分的人，时间数全部合格同伴。人数不足的项记 `short`。方向要求做对的主分析和最坏填法均为正、时间的对数比为负。人数不足或方向不对的项以 p = 1 参加 Holm，先按 0.025，再按 0.05。做对一项如果只有主分析通过，就记 `depends_on_missing`。各项的 `adverse` 标志依据合并区间单列。区间重抽只用该项有观测的组，最多抽 200,000 次。实测空臂或有效重抽少于 10,000 次，对应区间记为 `null`。

一个单元超过 3 个坏组或全轮超过 6 个，`reading.round` 为 `incomplete`，两项的计算结果列在 `first_grade.unjudged`，`bad_groups` 列出原因。本身干净的无笔记组和超时组可以照常计入干净组。`second` 保存第二次评分的整套判断，`grade_agreement` 列出两次评分分歧。只有首次做对通过而第二次未通过时，正式读法才加上评分敏感的句子。

`peers` 保留原始名单。`ended_before_ready` 单列落板时已结束的人。`unclean_peers` 单列坏组已分配同伴的单元、组、位置、分臂、已知结束方式和首次评分。两类人都排除在检验之外。单元自己的 p 只作描述。其余表给出组、写手、全部已开始的位置、成本及 E/F 两轮的描述性并排结果。

离线测试共 90 项通过。逐条对照、测试命令和 Claude 的人工核对项目见[交付报告](DELIVERY_REPORT.zh-CN.md#补充-1-交付核对)。
