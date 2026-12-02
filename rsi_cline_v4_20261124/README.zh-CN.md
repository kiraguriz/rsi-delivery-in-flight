# C 线第二批补探查包

本包在 large-scale-text-editing × Luna medium 上补探查一组。五条门槛全部通过后，用本包跑这道题的 6 块正式格，再与第一版已完成的 largest-eigenval × low（`c1-low-eig`）合判。执行者用 Luna medium，写手用 Luna high，检查员用 Haiku high。

## 与 v2 的三处差别

1. **写手检查换成 v3。** 旧探查 `rsi-cline2-cq-medium-lste-1` 的 `b01-nw` 组里，来源用 Python 写 Vim 脚本，多了一层反斜杠。写手三次回复各只数出 2 项具体内容，均未达到 3 项门槛。v3 保留 v2 认可的内容，对代码和路径还会把两边的反斜杠去掉再比一次，同样排除题面已有的内容。每个单元从第一段起在 `LEG.json` 记录这项修复。
2. **候选只有一道。** `cr-medium-lste` 是对 `cq-medium-lste` 的新探查，种子为 `2026112462`。选题只用这次补探查的公开记录。正式单元 `c4-medium-lste` 沿用 v2 对这道题的种子 `2026112402` 和六块排程。两个单元的运行名前缀都是 `rsi-cline4-`。
3. **整轮用量多计两个前缀和 Muse 账本。** 在原有的 `rsi-cline1-`、`rsi-cline2-` 上增加 `rsi-cline3-`、`rsi-cline4-`。四个前缀的运行时间都从同一现场目录汇总。Luna、Haiku 按四个前缀计费，Muse 账本中 v3 的费用、请求和 token 加进整轮总数。Haiku 分项只计 Haiku。

## 探查、选题与正式格

下列命令供 Claude 在实际运行时使用。从 `10_rsiagent_self_improvement` 目录执行，先将 `results` 设为本批独立结果目录的绝对路径。每个单元写公开记录前，将 `review_comment` 设为对该单元的实际审查意见。

```bash
PY=/Volumes/Apple/ResearchRuntime/terminal-bench-v1/venv/bin/python
PKG=rsi_cline_v4_20261124
probe=cr-medium-lste
formal=c4-medium-lste
eig=rsi_cline_eig_result_v1_20261124/c1-low-eig
```

1. **探查一个 A 组。** 上限为 2.5 小时（含收尾）、$10、4,000 个请求、6,000 万 token，Haiku 看守为 $8。Claude 写探查锁，备好对应的 `AUTHORIZATION.cr-medium-lste.json`，冻结代码、锁和批准文件，再做开跑检查。整轮沿用 60 小时、$45、70,000 个请求、15 亿 token、Haiku $16，Haiku 全账本硬上限为 $99。

   ```bash
   CLINE_CELL="$probe" "$PY" -B -m "$PKG.write_lock"
   # 备好本单元批准文件并完成冻结后执行
   CLINE_CELL="$probe" "$PY" -B -m "$PKG.runner" --check
   "$PY" -B -m "$PKG.drive" "$probe"
   ```

2. **锁探查的公开记录，再选题。** `review --show` 供审查。写入公开记录后，先用 `selection --public` 核对公开证据，再用 `--out` 读首次评分并写一次 `SELECTION.json`。五条门槛是组干净且 8 个位置都有首次评分、笔记通过检查、开工时没有笔记的人中至少 2 人自己放弃、来源首次评分正确、检查员花费至多 $0.25。任何一条未过，本轮到此结束。

   ```bash
   CLINE_CELL="$probe" "$PY" -B -m "$PKG.review" --show
   CLINE_CELL="$probe" "$PY" -B -m "$PKG.review" --lock --out "$results/$probe" --comment "$review_comment"
   "$PY" -B -m "$PKG.selection" --public "$results/$probe"
   "$PY" -B -m "$PKG.selection" --out "$results" "$results/$probe"
   ```

3. **填上限、写锁和批准，再跑正式格。** 当 `open_formal` 为真时，`taken` 为 `c1-low-eig` 和 `c4-medium-lste`。Claude 按探查实测及整轮余量，在 `budget.py` 填正式格的美元、请求、token、小时和 Haiku 看守上限，初值均为零。沿用 v2 的估法，正式格检查员费用按探查实测 × 24 × 1.5 估，至少 $1.20，核对额度时计入在途预留。只启动新正式格。

   ```bash
   CLINE_CELL="$formal" "$PY" -B -m "$PKG.write_lock"
   # 备好 AUTHORIZATION.c4-medium-lste.json 并冻结后执行
   CLINE_CELL="$formal" "$PY" -B -m "$PKG.runner" --check
   "$PY" -B -m "$PKG.drive" "$formal"
   ```

   正式格共 6 块，每块四组，每组 8 次尝试，最多 4 人同时做，空位即补。A、B 能自己放弃，C、D 不能。A、C 只把笔记送给就绪后开工的人，B、D 也在下一次请求时送给还在做的人。已开始的坏块照报。故障修复后可按实际段号接续，例如 `"$PY" -B -m "$PKG.drive" "$formal:2"`。

4. **锁正式格的公开记录，再与旧格合判。** 重新填写本单元的审查意见。`analyze --public` 核对两格各自的单元锁、运行名、摘要、排程和账本，其中旧格经 v1 核对。最后一条命令读取两次原生评分并写一次 `ANALYSIS.json`。

   ```bash
   CLINE_CELL="$formal" "$PY" -B -m "$PKG.review" --show
   CLINE_CELL="$formal" "$PY" -B -m "$PKG.review" --lock --out "$results/$formal" --comment "$review_comment"
   "$PY" -B -m "$PKG.analyze" --public --selection "$results/SELECTION.json" "$eig" "$results/$formal"
   "$PY" -B -m "$PKG.analyze" --out "$results" --selection "$results/SELECTION.json" "$eig" "$results/$formal"
   ```

## 合判怎么读

`formal` 按原规则合并两格，先看 D 对 C 的用时、做对数和 token，再看 D 对 C 与 B 对 A 的差别。每道题等权，仍须满足原配对门槛。`new_only` 只看新题，`stop_successes_new` 单独看带停止工具时 B 对 A 的做对数。本包最多一道新题，即使 6 块全齐，这两项也只能报“配对不足，判断不完整”。`final` 采用 `formal` 的实际读法，并注明 largest-eigenval 的分在定第二批之前已经读过。

[第二批设计](../rsi_cline_design_v2_20261124/DESIGN.zh-CN.md) · [v2 运行包](../rsi_cline_v2_20261124/README.zh-CN.md) · [本包实现说明](IMPLEMENTATION_BRIEF.zh-CN.md) · [交付报告](DELIVERY_REPORT.zh-CN.md)
