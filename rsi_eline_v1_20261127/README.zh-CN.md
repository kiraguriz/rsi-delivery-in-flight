# E 线运行包

E 线比较同一组里、面对同一份笔记的在途同伴。笔记落板时，调度器将已登记开始、尚未登记结束的尝试随机分到 `deliver` 和 `withhold`。前者在下一次执行者请求时收到笔记，后者在本次尝试中始终看不到。落板后登记开始的尝试在首次请求时收到笔记。主要分析按最初分组计算，包括分到送达侧、但在下一次请求前已经结束的同伴。[实验设计](../rsi_eline_design_v1_20261127/DESIGN.zh-CN.md)

## 排程和预算

D 线每块先后跑两个完整组。E 线每块只跑一个 `split` 组，组内仍是 8 次尝试、最多 4 个并发、空位即补。执行者为 Luna low，带停止工具。首个通过独立检查并以 done 结束的尝试成为来源，写手用 Luna high，检查员用 Haiku high。写手交空笔记也占一次回复，剩余机会沿用同一个三次上限。笔记检查沿用 v3。

| 单元，按运行次序 | 题目 | 块数 | 时钟含收尾 | 花费 | 请求 | token | Haiku 看守 |
|---|---|---:|---:|---:|---:|---:|---:|
| `e1-low-sched` | llm-inference-batching-scheduler | 14 | 20 小时 20 分 | $12 | 30,000 | 5 亿 | $7 |
| `e1-low-eig` | largest-eigenval | 14 | 13 小时 20 分 | $10 | 20,000 | 3 亿 | $6 |
| `e1-low-chess` | chess-best-move | 14 | 13 小时 20 分 | $16 | 30,000 | 5 亿 | $10 |

整轮共 42 个组、336 次尝试。整轮上限为 30 小时、$40、80,000 笔请求、13 亿 token，其中 Haiku 至多 $16。启动一段时，已用量加这段的剩余额度须落在整轮上限内。现场根目录为 `/Volumes/Apple/ResearchRuntime/eline-v1`，整轮用量只数 `rsi-eline1-` 前缀。Haiku 配置与 D 线逐字节相同，E 线在整本账的启动检查和每笔预留时执行 $120 硬上限，含在途预留。

## 运行顺序

以下命令从 `10_rsiagent_self_improvement` 执行。每个单元单独绑定一个进程。

```bash
PY=/Volumes/Apple/ResearchRuntime/terminal-bench-v1/venv/bin/python
PKG=rsi_eline_v1_20261127
results="$PWD/rsi_eline_result_v1"
cells=(e1-low-sched e1-low-eig e1-low-chess)
```

1. **写协议锁，准备批准文件，冻结提交。** 在第一笔模型请求之前，为三个单元分别生成协议锁。

   ```bash
   for cell in "${cells[@]}"; do
     CLINE_CELL="$cell" LADDER_LEG=1 "$PY" -B -m "$PKG.write_lock" || break
   done
   ```

   Claude 核对三个锁里的排程、种子、预算、预测和判断规则。每个单元单独准备 `AUTHORIZATION.<单元>.json`，沿用 D 线字段 `approved_by_user`、`run_family`（`rsi-ladder`）、`cell_id`、`user_approval_text` 和 `cell_limits`。引用实际授权原话。`cell_limits` 包含锁内的三项 `limits` 及 `work_seconds`。批准覆盖该单元各段。核对完毕后冻结提交运行包、配置、协议锁及批准文件。

2. **启动驱动。** 默认按表中次序选择尚无编号运行目录的单元。每段先走 `runner --check`，再进入共用机器锁、主机准入和原有运行流程。

   ```bash
   "$PY" -B -m "$PKG.drive"
   ```

   一段失败、清理失败或提前停止时，驱动保留现场并停止。核清原因后可点名接续，例如 `"$PY" -B -m "$PKG.drive" e1-low-eig:2`。已经开始的块占原定 14 块中的一个，续段从下一块开始。单元和段号仍通过 `CLINE_CELL`、`LADDER_LEG` 传递。

3. **逐个审查公开记录。** 每个单元的各段结束后，先执行 `--show`。检查已开始的块、未完成组及原因、写手回复、分法重算、同伴的时间边界与送达日志。下面以第一个单元为例。

   ```bash
   cell=e1-low-sched
   CLINE_CELL="$cell" "$PY" -B -m "$PKG.review" --show
   ```

   将该单元的实际审查意见赋给 `review_comment`，再单独执行锁定命令。每个目录的 `PUBLIC_REVIEW.json` 独占创建。逐单元核对并提交公开记录。

   ```bash
   CLINE_CELL="$cell" "$PY" -B -m "$PKG.review" --lock \
     --out "$results/$cell" --comment "$review_comment"
   ```

4. **核对公开数，再读分一次。** 三个单元的公开记录锁完后，将三个目录一起传入。

   ```bash
   reviews=()
   for cell in "${cells[@]}"; do reviews+=("$results/$cell"); done
   "$PY" -B -m "$PKG.analyze" --public "${reviews[@]}"
   "$PY" -B -m "$PKG.analyze" --out "$results" "${reviews[@]}"
   ```

   前一条只核对公开记录、协议锁和账本。后一条在读分之前检查每个已有编号运行目录都在公开记录内，对每个已开始位置各读一次首次和第二次评分，再独占发布 `ANALYSIS.json`。若整轮收尾时有单元从未启动，传入实际锁好的目录。缺席单元仍占全部位置表中的计划数。

## 读分析结果

- `first_grade.first` 报做对比例、比例差、单元等权的统计量、精确单侧 p 值及按组重抽的 95% 区间。总体每边至少 24 名有分同伴，且至少两个单元各边都有 6 名，才作判断。
- `first_grade.second` 报从落板到尝试结束的剩余时间、每个单元两边的均值与比值，以及比值的几何平均。组内重分 200,000 次。第一步通过才判第二步，`judged` 标明是否已判。两步阈值均为 0.05。
- `second_grade` 并列给出第二次评分的两步读法，`grade_agreement` 列出分歧位置。`sensitivity` 给出首次缺分的最好、最坏填法。`peers`、`descriptive` 和 `writer` 保留分配与实收、结束方式、两种 token 算法、来源评分分层和空笔记重问情况。
- `scored_groups` 逐组报告做对数、用时、笔记、来源和在途同伴人数。`all_positions` 覆盖全部计划位置和已花成本，无法归组的请求保留在 `public.ledger`。`historical` 并列已发表的同题同档 B、D 线整组数。`implied_group_gain` 将同伴的比例差乘以每个干净组的平均在途人数，仅作描述。

三道题都因以前的同伴常常自行做不成而入选。结论范围、五种读法和必须随结果报告的整组结论见设计。实现取舍与离线验证见[交付报告](DELIVERY_REPORT.zh-CN.md)。

## 开跑前 Claude 审查时的改动

- **名单上但其实已经结束的尝试不进判断**（[审查记录](REVIEW_CLAUDE.zh-CN.md)）。调度器要等一次尝试的检查员会话关掉才登记它结束，所以笔记落板时名单上可能有执行者已经结束的尝试。公开记录里结束时刻早于笔记写好时刻的同伴标 `ended_before_ready`：重新分的时候留在原位，不进两步的任何数，在 `ANALYSIS.json` 里单列。

## 开跑后的改动

- **2026-11-27：回复里带了没提供的工具的输出项，只结束那一次尝试**（[说明](../unoffered_item_ending_v1_20261127/README.zh-CN.md)）。`e1-low-chess` 第 1 段在第 5 块停下：上游给每笔 Luna 请求都另挂了一个它自己的生成图片工具，`b05-sp-a1` 的执行者这一次真的调用了它，解码器不认这种输出项，整段停了。改动只是把这种回复算成一种已知的结局：那一次尝试就地结束、照样评分，组和后面的块接着跑；回复不解码、不执行、不重发，请求和解码器都没改。
  - 用在 `e1-low-chess` 第 2 段起；`e1-low-sched`、`e1-low-eig` 已经在没有它时各一段跑完，它们没有一笔回复带这种输出项。锁定文件没有改。
  - 第 5 块照报不补：开始了 5 次尝试（4 次已评分，`b05-sp-a1` 没有评分），3 次没开始，没有笔记。这个单元最多剩 13 个完整的组。
  - 停下时这一轮的分数都还没读。
