# D 线运行包

在同题同块的两个组里，A（`new_only`）把笔记送给就绪后开工的人，B（`on_finish`）也把笔记送给正在做的同伴。每组 8 次尝试，最多 4 个并发，空位即补。两组都带停止工具，执行者在半时限前提出放弃，最多会被拒绝 5 次。写手用 Luna high，检查员用 Haiku high。[正式设计](../rsi_dline_design_v1_20261125/DESIGN.zh-CN.md)

## 排程和预算

表中每个字母代表一块先跑哪个组。块内另一个组随后运行。时钟含 30 分钟收尾，由公开题目时限计算。

| 单元，按运行次序 | 类别 | 块内先跑的组 | 时钟 | 花费上限 | 请求上限 | token 上限 | Haiku 看守 |
|---|---|---|---:|---:|---:|---:|---:|
| `d1-none-kvgrpc` | unused | BBBAAAAB | 15 小时 10 分 | $8 | 20,000 | 3 亿 | $6 |
| `d1-low-chess` | unused | BBBAABAA | 15 小时 10 分 | $16 | 30,000 | 5 亿 | $12 |
| `d1-low-eig` | seen | BAABAB | 11 小时 30 分 | $10 | 20,000 | 3 亿 | $7 |
| `d1-medium-lste` | seen | AABABB | 13 小时 30 分 | $10 | 20,000 | 3 亿 | $7 |

`unused` 指以前只探查过、从未比较过 A 和 B 的题目点。四个单元合计 28 块、56 组、448 个位置。整轮上限为 36 小时、$40、80,000 笔请求、12 亿 token，其中 Haiku 至多 $18。启动一段时，已用量加该段的剩余上限要放得进整轮预算。整轮用量按 `rsi-dline1-` 前缀汇总，现场根目录为 `/Volumes/Apple/ResearchRuntime/dline-v1`。

相较 C 线 v4，本轮只保留 A、B，去掉探查和选题，四个单元的排程一次确定。kv-store-grpc 执行者的 `none` 按 C 线 v2 在该单元进程内启用。组内调度、来源规则、笔记检查 v3、重发、清理和开跑前的评分自检沿用 v4。新 Haiku 配置仍指向同一账本，配置上限为 $200，D 线的开跑检查和逐笔预留都执行 $115 硬上限。[本包配置](haiku-5-5.toml)

## 运行顺序

以下命令从 `10_rsiagent_self_improvement` 执行。先设置解释器、包名和结果目录。每个单元单独用一个进程。

```bash
PY=/Volumes/Apple/ResearchRuntime/terminal-bench-v1/venv/bin/python
PKG=rsi_dline_v1_20261125
results="$PWD/rsi_dline_result_v1"
cells=(d1-none-kvgrpc d1-low-chess d1-low-eig d1-medium-lste)
```

1. **写四个单元的锁，准备批准文件，冻结提交。** 每个锁独占创建。Claude 核对单元、先后、预算、预测和判断规则，为每个单元准备 `AUTHORIZATION.<单元>.json`，随后提交运行包、配置、锁和批准文件。批准格式沿用 v4，含 `approved_by_user`、`run_family`（`rsi-ladder`）、`cell_id`、实际授权原话 `user_approval_text`、`cell_limits`。其中 `cell_limits` 含锁里的三项 `limits` 和 `work_seconds`，一份批准覆盖该单元各段。

   ```bash
   for cell in "${cells[@]}"; do
     CLINE_CELL="$cell" LADDER_LEG=1 "$PY" -B -m "$PKG.write_lock" || break
   done
   ```

2. **运行。** 完成冻结后执行下列命令。驱动只选尚无编号运行目录的单元，每段先调用 `runner --check`，再经共同机器锁、预算和批准检查进入原有运行流程。

   ```bash
   "$PY" -B -m "$PKG.drive"
   ```

   一段失败、清理失败或未跑到最后一块时，驱动停在该单元并保留现场。处理故障后可点名单元和下一段，例如 `"$PY" -B -m "$PKG.drive" d1-low-chess:2`。段号用 `LADDER_LEG` 传给子进程。已经开始的坏块照报，从下一块接续。一组里有未知尝试可以正常结束该段，该组退出主比较。

3. **每个单元分别审查并锁定公开记录。** 下面以第一个单元为例。先看该单元各段的 `--show`，再把本次实际审查意见填入 `review_comment`，单独执行 `--lock`。每个单元锁好后提交该单元的 `PUBLIC_REVIEW.json`。

   ```bash
   cell=d1-none-kvgrpc
   CLINE_CELL="$cell" "$PY" -B -m "$PKG.review" --show
   # 填好该单元的 review_comment 后执行
   CLINE_CELL="$cell" "$PY" -B -m "$PKG.review" --lock \
     --out "$results/$cell" --comment "$review_comment"
   ```

4. **先核对公开数，再读分。** 四个单元锁完后，把各自的目录一并传入。`--public` 输出块数、组数、已开始位置、结局、各组用时、笔记数、账本花费和传输事件计数。最后一条命令才读取每个已开始位置的两次原生评分，并独占发布 `ANALYSIS.json`。

   ```bash
   reviews=()
   for cell in "${cells[@]}"; do reviews+=("$results/$cell"); done
   "$PY" -B -m "$PKG.analyze" --public "${reviews[@]}"
   "$PY" -B -m "$PKG.analyze" --out "$results" "${reviews[@]}"
   ```

   若整轮已结束且有单元从未启动，只传入实际锁好的目录。`coverage.missing` 列出缺席单元，全部位置表仍保留它们的计划位置。现场已有编号目录的每一段都必须包含在公开记录里。

## 结果字段

`first_grade` 是主判断。每对取同块 B 减 A 的做对数，在每道题内先对块取均值，再对题等权平均。单侧精确检验保留每道题在完整对里实际观察到的 B 先跑块数。95% 区间在各题内按配对块重抽 10,000 次。

第一步须至少三个单元各有五对。第一步单侧 p ≤ 0.05 后，第二步只看两个 unused 单元，两者各须六对，阈值同为 0.05。已判步骤的区间若整个低于零，优先报 `harm`。其余读法见 `reading` 和 `text`。某个纳入单元只剩一对时，沿用 B 线的区间不可估标记。

`second_grade` 并列给出第二次评分的判断。`grade_agreement` 列两次评分分歧和缺分位置。`descriptive` 给出各范围的用时和两种 token 比，以及 seen 合并和各单元的做对数检验。`all_positions` 给出逐单元、逐组型的全量分母和已花成本，无法归组的请求保留在 `public.ledger`。`peers`、`source_post_hoc` 和 `sensitivity` 分别报告笔记就绪时的同伴、按来源评分分层的描述、未知请求缺分的最好和最坏填法。[交付报告](DELIVERY_REPORT.zh-CN.md)

## 开跑后的改动

- **2026-11-26：内存看守多认一种“容器自己的事”**（[说明](../task_limit_stall_v1_20261126/README.zh-CN.md)）。`d1-low-chess` 第 1 段在第 1 块停下：在途送达那一组第 6 次尝试的容器用满了自己的 2 GiB、被内核杀掉一个进程，看守把它当成虚拟机出事，整段停了（虚拟机 8 GiB 里一直有 5.3–7.4 GiB 可用）。改动只在 `runner.py`：接进这个修复包并记进修复清单；锁定文件、排程、判断规则都没动。
  - 用在 `d1-low-chess` 第 2 段起和之后开的单元；`d1-none-kvgrpc` 已经在没有它时一段跑完（拿它的 2,237 条内存采样重放，新旧规则逐条相同）。
  - chess-best-move 的第 1 块照报不补：在途送达那一组开始了 6 次尝试（2 次已评分，4 次被打断），只给新开始的那一组没开始。这个点最多剩 7 对。
  - 停下时这一轮的分数都还没读。
