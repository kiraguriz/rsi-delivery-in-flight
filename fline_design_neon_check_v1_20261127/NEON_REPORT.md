以下是对 F 线设计与实现说明的只读审查（基于 [DESIGN_F.zh-CN.md](file:///private/tmp/claude-501/-Users-haitianzhu-Projects-Research/2cb455ea-4b1d-42ab-99f7-2d9a909e7cf5/scratchpad/design_neon_f2/DESIGN_F.zh-CN.md)、[IMPLEMENTATION_BRIEF_F.zh-CN.md](file:///private/tmp/claude-501/-Users-haitianzhu-Projects-Research/2cb455ea-4b1d-42ab-99f7-2d9a909e7cf5/scratchpad/design_neon_f2/IMPLEMENTATION_BRIEF_F.zh-CN.md) 及 `code/`）。整体方向干净，但在**读法互斥规则、并发状态机、缺分/坏组边界**上有几处开跑前必须修的硬漏洞。

---

### 1. 锁定判断规则的漏洞

- **去掉落板前已结束者（`end_epoch <= ready_epoch`）后按剩余人数重分**：**数学上成立、不致说反**。落板前结束是分配前事件，与 `arm` 独立，条件于剩余各组人数 $(n'_{g,1}, n'_{g,0})$ 的超几何重分保持精确第一类错误控制；剔除后变单边的组在重分中自动固定、差值中抵消。唯一需注意：单边/奇数不平衡组使合并点估计在零假设下期望未必为 0，极端时可能与精确 $p$ 方向微弱错位（配合下方方向门控即可防误报）。
- **做对取 `p1 = max(p_main, p_worst)`**：**无误报漏洞，但漏了方向检查与假阴性区分**。在含缺分的完整名单上，各配置分母 $(n_{c1},n_{c0})$ 固定，$S_{g1}^*-S_{g1}=\sum_{i\in g}y_i(A_i^*-A_i)$ 对 `deliver` 项系数 $\le 0$、对 `withhold` 项 $\ge 0$，故“送缺=0、不送缺=1”经耦合严格是全部 $2^m$ 种补全里 $p$ 的最大值；取 `max` 也防住了主分析删缺分改变两题权重比。两处缺口：① [IMPLEMENTATION_BRIEF_F.zh-CN.md](file:///private/tmp/claude-501/-Users-haitianzhu-Projects-Research/2cb455ea-4b1d-42ab-99f7-2d9a909e7cf5/scratchpad/design_neon_f2/IMPLEMENTATION_BRIEF_F.zh-CN.md#L115) 只检 `T1 > 0`（主分析），漏检 `T1_worst > 0`（[ASTRA_REPLY.md](file:///private/tmp/claude-501/-Users-haitianzhu-Projects-Research/2cb455ea-4b1d-42ab-99f7-2d9a909e7cf5/scratchpad/design_neon_f2/ASTRA_REPLY.md#L27) 要求的最小效应为正）；② 若 `p_main` 过而 `p_worst` 因大量缺分没过，现规则会直接落入 `none`（“差别没有重现”），详见第 5 题。
- **时间统计量 `T2 = mean_c log(mean_r1/mean_r0)`**：**设计合理，不会说反**。用均值比的对数避开了 `mean(log r)` 对 0.5 秒极小剩余时间的爆炸；固定 $(n_{g1},n_{g0})$ 重分时 $n_{c1},n_{c0}$ 在 $l_c^*-l_c$ 中抵消，20 万次蒙特卡洛在 $p=0.025$ 处标准误仅 $0.00035$。次要特性是单题内早落板组（剩余可达 1600 秒）权重远高于晚落板组（剩余约 200 秒），会使区间偏宽，但不破坏精确性。
- **Holm 的实现漏洞（必须改）**：[DESIGN_F.zh-CN.md](file:///private/tmp/claude-501/-Users-haitianzhu-Projects-Research/2cb455ea-4b1d-42ab-99f7-2d9a909e7cf5/scratchpad/design_neon_f2/DESIGN_F.zh-CN.md#L65) 未写方向要求，[IMPLEMENTATION_BRIEF_F.zh-CN.md](file:///private/tmp/claude-501/-Users-haitianzhu-Projects-Research/2cb455ea-4b1d-42ab-99f7-2d9a909e7cf5/scratchpad/design_neon_f2/IMPLEMENTATION_BRIEF_F.zh-CN.md#L115) 补了 `T1 > 0; T2 < 0` 却写在 Holm 之后。若较小 $p\le 0.025$ 却方向不对，不能用它给另一项解锁 $0.05$——**必须先做方向门控（方向不对即置有效 $p=1$），再跑 Holm**。
- **“每点 $\ge 6$ 个双边组、每边 $\ge 10$ 人”门槛（会让本该能判的时间项变不能判）**：[IMPLEMENTATION_BRIEF_F.zh-CN.md](file:///private/tmp/claude-501/-Users-haitianzhu-Projects-Research/2cb455ea-4b1d-42ab-99f7-2d9a909e7cf5/scratchpad/design_neon_f2/IMPLEMENTATION_BRIEF_F.zh-CN.md#L114) 规定做对按有分人数、时间按全部人数，但“任一不满足 $\to$ 两项都不判”。因 `有分人数 <= 全部人数` 恒成立，**时间门槛成了死代码**，且哪怕某点 10/10 人中仅缺 1 个分（跌到 9 人），也会连带废掉零缺失的公开时间检验！此外未写明“6 个双边组”对做对项是否也按有分人数算。另：6 组/20 组的下限允许 70% 坏组仍下完整结论（见第 5 题）。
- **重抽区间与 `harm` 判定（两处硬 bug）**：
  1. **死循环风险**：[IMPLEMENTATION_BRIEF_F.zh-CN.md](file:///private/tmp/claude-501/-Users-haitianzhu-Projects-Research/2cb455ea-4b1d-42ab-99f7-2d9a909e7cf5/scratchpad/design_neon_f2/IMPLEMENTATION_BRIEF_F.zh-CN.md#L114-L116) 规定 `incomplete` 时“数照算照写”，同时规定重抽遇空臂“丢掉重抽”至 10,000 次。若某单元某臂真为 0 人，**程序会死循环**；需先判空臂并返回 `None` 且加重试上限。
  2. **`harm` 吞掉正面结论、且与 `incomplete` 优先级不清**：[IMPLEMENTATION_BRIEF_F.zh-CN.md](file:///private/tmp/claude-501/-Users-haitianzhu-Projects-Research/2cb455ea-4b1d-42ab-99f7-2d9a909e7cf5/scratchpad/design_neon_f2/IMPLEMENTATION_BRIEF_F.zh-CN.md#L118-L120) 把 `harm` 列在 `incomplete` 之上且与 `correct_only`/`time_only` 互斥。一是 `incomplete` 必须绝对优先于 `harm`；二是若**做对显著提升（如 +30pp, $p=0.001$）而时间比区间整个 $>1$（如 `[1.05, 1.50]`，类似 E 线 `eig`）**，单标签 `harm` 会吞掉做对的正面结论，甚至把结论说反！另，做对的 `harm` 只看主分析未填补区间，未检查最好填法是否跨 0。
  3. [DESIGN_F.zh-CN.md](file:///private/tmp/claude-501/-Users-haitianzhu-Projects-Research/2cb455ea-4b1d-42ab-99f7-2d9a909e7cf5/scratchpad/design_neon_f2/DESIGN_F.zh-CN.md#L69) 写“按组重抽”，而说明写“全部干净的、有同伴的组”，需统一并明确做对项是“有评分同伴的组”还是“有任意同伴的组”。

---

### 2. “等写手再补位”对着现有 `code/` 的并发与卡死路径

**锁序检查**：[eline_delivery.py](file:///private/tmp/claude-501/-Users-haitianzhu-Projects-Research/2cb455ea-4b1d-42ab-99f7-2d9a909e7cf5/scratchpad/design_neon_f2/code/eline_delivery.py#L19-L42) 中 `Board.set` 顺序为 `group.cond -> board.mutex`，`Board.view` 只拿 `board.mutex`；只要新代码永不在 `board.mutex` 内拿 `group.cond`，不会出现锁序死锁。但有 **6 条具体的竞态/崩溃/滞留路径**：

1. **`LiveGroup.run_writer` 会无条件覆盖 `no_note_late` 且锁外写状态（必现 bug）**：[live_group_class.py](file:///private/tmp/claude-501/-Users-haitianzhu-Projects-Research/2cb455ea-4b1d-42ab-99f7-2d9a909e7cf5/scratchpad/design_neon_f2/code/live_group_class.py#L27-L48) 第 30–31 行在 `board.set(material)` 返回后无条件写 `self.writer_outcome = dict(state='note', ...)`，若只改 `Board.set` 不改 `run_writer`，`no_note_late` 会被盖成 `state='note'`。且第 28、31、37、41、46–47 行均在 `self.cond` 锁外写 `writer_outcome` 与 `writer_error`：若写手出错，主线程在 46–47 行之间被 `tick` 唤醒，会看到 `writer_outcome` 非空而 `writer_error` 仍为 `None`，直接放行并多开一次新尝试。**必须覆写 `run_writer` 并将所有状态写入收进 `with self.cond:`**。
2. **`Board.set` 仅凭 `ready >= deadline` 防迟到，NTP 回调会破坏不变式 #2（名单混入新人）**：[IMPLEMENTATION_BRIEF_F.zh-CN.md](file:///private/tmp/claude-501/-Users-haitianzhu-Projects-Research/2cb455ea-4b1d-42ab-99f7-2d9a909e7cf5/scratchpad/design_neon_f2/IMPLEMENTATION_BRIEF_F.zh-CN.md#L52-L55) 只靠 `ready >= deadline` 拦截迟到笔记。若 `start(row)` 在 `time.time() == deadline` 放行并登记新人，随后系统墙钟因 NTP 回拨数毫秒，`Board.set` 读到 `ready < deadline` 就会落板并把刚登记的新人收进 `SPLIT.json`！**必须在 `group.cond` 内维护显式单调状态 `barrier_released`（`note`/`no_note`/`timeout`）并用同一单调时钟判 60 秒超时；一旦 `timeout` 置位，`Board.set` 永不落板**。
3. **`BARRIER.json` / `barrier_end` 无人写或重复 `claim` 崩溃（含“8 次全开始后出现来源”）**：若 8 次均已开始，[ours_groups.py](file:///private/tmp/claude-501/-Users-haitianzhu-Projects-Research/2cb455ea-4b1d-42ab-99f7-2d9a909e7cf5/scratchpad/design_neon_f2/code/ours_groups.py#L92-L96) 主线程已离开 `start(row)` 进入 `wait_until(all ended)`。若超时放行只写在 `start(row)`：① 写手耗时 75 秒返回 `None`，`Board.set` 不被调用，最终 `BARRIER.json` 要么缺失、要么写成 `reason='no_note'` 且 `waited_seconds=75 > 60`，违背 60 秒规则；② 正常情况下写手线程与主线程在 60 秒边界同时触发释放，两次 `claim(BARRIER.json)` 会直接抛文件已存在异常。**必须抽成锁内幂等的 `release_barrier()`，且 `wait_until` 循环每 tick 也检查 `deadline` 触发释放**。
4. **`start(row)` 等屏障期间漏检 `writer_error` 与在途异常，且 `writer_thread.join()` 无保护**：[ours_groups.py](file:///private/tmp/claude-501/-Users-haitianzhu-Projects-Research/2cb455ea-4b1d-42ab-99f7-2d9a909e7cf5/scratchpad/design_neon_f2/code/ours_groups.py#L56-L74) 的 `start(row)` 不像 [live_group_class.py](file:///private/tmp/claude-501/-Users-haitianzhu-Projects-Research/2cb455ea-4b1d-42ab-99f7-2d9a909e7cf5/scratchpad/design_neon_f2/code/live_group_class.py#L61-L65) 的 `wait_until` 那样检查 `writer_error` 和 `everything` 异常——写手致命报错时，`start(row)` 看到 `writer_outcome` 非空后会白启动下一个尝试才报错；同理若等待期间某在途尝试抛异常，`start` 也要先检再起。此外第 94 行 `writer_thread.join()` 不检 `runtime.guard()`，且 [eline_writer.py](file:///private/tmp/claude-501/-Users-haitianzhu-Projects-Research/2cb455ea-4b1d-42ab-99f7-2d9a909e7cf5/scratchpad/design_neon_f2/code/eline_writer.py#L26-L53) 重试循环不看 `deadline`：若第 1 次写手请求超过 60 秒，仍会白发第 2、3 次 Luna 请求并拉长 `practice_seconds`（第 102 行）。建议写手重试前若已过 `deadline` 直接返回，且用 `wait_until` 替代裸 `join()`。
5. **`deadline` 从 `source['epoch']` 起算会被检查员收尾延迟吃掉**：因 `on_end` 在检查员会话关闭后才调用，`registered_epoch - source_epoch` 若遇 Haiku 重发拖慢几十秒，会直接扣掉写手的 60 秒预算（极端时写手未发请求就已超时）。建议超时改用 `registered_epoch + 60`（且 `source_epoch` 到 `registered_epoch` 之间若有空槽启动的新人属已知窄窗，说明第 6 节的 `started_after_source` 已合理记录）。
6. **等待期间所有在途尝试都结束**：**不会卡死**（写手线程独立完成或 60 秒超时后照常放行补位），但此时 `Board.set` 会写出 `in_flight = []` 的 `SPLIT.json`！说明第 9 节测试漏了这条，必须确认 `plan.draw(..., [])`、`review.py` 及 `judgment.py`（不能把有 `SPLIT.json` 等同于“有同伴的组”）均能正确处理空名单。

---

### 3. 去掉停止工具后设计里低估或漏掉的风险

1. **正确率把握度在 Holm 下可能低于预期，且“做到时限也过原生评分”会压缩正确率差**：[E_SUMMARY_ADDENDUM_1.zh-CN.md](file:///private/tmp/claude-501/-Users-haitianzhu-Projects-Research/2cb455ea-4b1d-42ab-99f7-2d9a909e7cf5/scratchpad/design_neon_f2/E_SUMMARY_ADDENDUM_1.zh-CN.md#L27) 显示 E 线做到时限的同伴中，送达边 **8/10 过原生评分**（工作区已有对解只是未过检查员）。去掉 `stop` 后，原不送边 23 名放弃者被迫做到 900/1800 秒，一部分既可能过检也可能在时限处直接过原生评分；若真差缩至 15–20pp，按 [ASTRA_REPLY.md](file:///private/tmp/claude-501/-Users-haitianzhu-Projects-Research/2cb455ea-4b1d-42ab-99f7-2d9a909e7cf5/scratchpad/design_neon_f2/ASTRA_REPLY.md#L17) 估算，在 Holm 首步 $\alpha=0.025$ 下检出率仅约 **30%–52%**（除非时间先以 0.025 通过再解锁 0.05）。
2. **时限截断与 `deliver` 卡检对时间项的影响**：不送失败者被截断在 `timeout - age_at_ready`，方向上是保守的（压近 1，不反转符号）。但 **`largest-eigenval` 时限仅 900 秒**，E 线落板时中位已用 277 秒（剩余上限仅 ~623 秒），而 E 线 `deliver` 收到后中位仍需 ~307 秒、且全轮有 10 名 `deliver` 做到时限——若 `deliver` 也有不少卡在 Haiku 复检撞到 900 秒，`eig` 的时间比可能只有 0.75–0.95 倍，拉低两点几何平均。
3. **检查员（Haiku）行为变化与 `budget.py` 上限核对**：去掉 `stop` 省掉了求停拒绝的 Haiku 调用，但卡住的不送者在 30 分钟内可能反复 `submit`，既增加 Haiku 费用，也相当于多拿拒检反馈（对称但更常发生在不送边，进一步缩小正确率差）。另外：
   - [IMPLEMENTATION_BRIEF_F.zh-CN.md](file:///private/tmp/claude-501/-Users-haitianzhu-Projects-Research/2cb455ea-4b1d-42ab-99f7-2d9a909e7cf5/scratchpad/design_neon_f2/IMPLEMENTATION_BRIEF_F.zh-CN.md#L81-L82) 中 `f1-low-sched`（1800 秒时限）请求上限是 **20,000**（平均每尝试 125 轮），反而低于 `f1-low-eig`（900 秒时限）的 **25,000**；无 `stop` 后 `sched` 撞时限尝试容易跑满 150–180 轮，需核对 20,000 是否偏紧。
   - **最坏组用时与时钟上限**：按 4 并发 + 40 秒错峰 + 60 秒写手屏障，最坏组时 `eig` 约 $2\times 900+120+60=1980$ 秒（含收尾 ~36 分），`sched` 约 $2\times 1800+120+60=3780$ 秒（含收尾 ~66 分）。且无 `stop` 后 `sched` 只要每组 1–2 个不送者里有 1 人失败，组用时就钉在 31–38 分（E 线均值仅 23.4 分），20 组 `sched` 实际很易跑到 12–15 小时。说明第 70、77 行直接沿用 E 线“每块最坏用时”和“单元时钟上限”算法，开跑前须核实其算出值已含 +60 秒屏障且不会在 `sched` 第 17 组误触停机。
   - 核实 [cline_modes_nostop.py](file:///private/tmp/claude-501/-Users-haitianzhu-Projects-Research/2cb455ea-4b1d-42ab-99f7-2d9a909e7cf5/scratchpad/design_neon_f2/code/cline_modes_nostop.py#L30-L36) 切到 `sending.original.Luna.generate` 时，不会绕过 `unoffered_item_ending_v1_20261127` 修复，且执行者 system prompt 里没有残留引导调用 `stop` 的文字。
4. **几乎全为 3 人奇数在途组 + 持续高 CPU 争用**：无 `stop` 后首批 4 个里来源结束时另 3 个多半都在跑，多数清洁组将是 $n_g=3$（奇数），总人数略多于 E 线中段，同时不送失败者在 Docker 里持续满载跑矩阵/调度测试直到 900/1800 秒，可能放大 `eig` 的评分波动（属设计固有，但说明里未提）。

---

### 4. 事先预测与“读完分后怎么写”表的诚实度审查

- **事先预测（[DESIGN_F.zh-CN.md](file:///private/tmp/claude-501/-Users-haitianzhu-Projects-Research/2cb455ea-4b1d-42ab-99f7-2d9a909e7cf5/scratchpad/design_neon_f2/DESIGN_F.zh-CN.md#L84-L90)）**：整体诚实克制，明写了“真差 <15pp 多半测不出”。小瑕疵：第 3 条写 E 线 `eig` 是 1.67 倍，其实同口径（中段同伴）是 [2.82 倍](file:///private/tmp/claude-501/-Users-haitianzhu-Projects-Research/2cb455ea-4b1d-42ab-99f7-2d9a909e7cf5/scratchpad/design_neon_f2/E_SUMMARY_ADDENDUM_1.zh-CN.md#L19)。
- **“读完分后怎么写”表（[DESIGN_F.zh-CN.md](file:///private/tmp/claude-501/-Users-haitianzhu-Projects-Research/2cb455ea-4b1d-42ab-99f7-2d9a909e7cf5/scratchpad/design_neon_f2/DESIGN_F.zh-CN.md#L92-L105)）有 5 处措辞漏洞或事后挑话余地**：
  1. **缺“一项过、另一项区间在不利侧”的组合行**（见第 1 题），目前实现说明硬压成单标签 `harm` 会掩盖权衡。
  2. **“只有做对过 / 只有时间过”两行漏了“在这两个选定的配置上”**（仅第 1 行写了），且不利侧行写了“送达”而非“分到送达”（违反 E 线补充 1 的口径更正）。
  3. **“第二次评分敏感”不在表里，且未锁反向情况**：只放在第 74 行“只报不判”里容易在摘要时脱落；须把敏感句并入读法表，并明写“首次没过而第二次过时，仍按首次判不改写正面结论”。
  4. **未封死“合判没过时拿单点 $p$ 说事”**：第 73 行报各点各自的 $p$，但第 105 行“不能说明的”未明写“合判未过时不得宣称单个配置有效”。
  5. **“两项都没过”写“E 线看到的差别没有重现”**：若是因缺分导致 `p_worst` 没过或坏组过多，这样写反而成了不实的阴性结论；且第 103 行固定句宜补上半句“同组共用算力与名额（存在组内干扰）”。另须明写不利侧区间指的是**两点合并**的 95% 区间。

---

### 5. 对两条未采纳意见的回应

1. **缺分超 5%、坏组超 15% 记不完整（[EXCHANGE_RECORD.zh-CN.md](file:///private/tmp/claude-501/-Users-haitianzhu-Projects-Research/2cb455ea-4b1d-42ab-99f7-2d9a909e7cf5/scratchpad/design_neon_f2/EXCHANGE_RECORD.zh-CN.md#L26)）：不接受 Claude 的理由，需拆开修。**
   - **坏组部分完全不能接受**：`p_worst` **根本不碰坏组**（[IMPLEMENTATION_BRIEF_F.zh-CN.md](file:///private/tmp/claude-501/-Users-haitianzhu-Projects-Research/2cb455ea-4b1d-42ab-99f7-2d9a909e7cf5/scratchpad/design_neon_f2/IMPLEMENTATION_BRIEF_F.zh-CN.md#L105) 只在“干净的组”里算）。无坏组上限时，只要剩余每点 $\ge 6$ 组，哪怕 30%–50% 的长难组因主机/内存故障崩溃被剔除，也会产生**选择偏倚**（专剩容易组）或**把握度腰斩却输出“差别没有重现”**。**必须对运行故障导致的坏组（不含正常无笔记/写手超时组）设上限（如单点 >3/20 或整轮 >6/40 记 `incomplete`）**。
   - **缺分部分接受一半、反对另一半**：若缺分 >5% 时连 `p_worst` 都过了 Holm，确实不该判不完整（数学上绝对过关，Claude 这一点对）；但若 **`p_main` 过了 Holm 而 `p_worst` 没过**（例如评分故障缺了 10%），现规则会强行输出 `none`（“E 线差别没有重现”），把数据缺失说成阴性结果！应改为：**做对项拆出 `inconclusive_missing`（“因缺分无法确认”），且不连坐公开的时间项**。
2. **第二次评分设成门槛（[EXCHANGE_RECORD.zh-CN.md](file:///private/tmp/claude-501/-Users-haitianzhu-Projects-Research/2cb455ea-4b1d-42ab-99f7-2d9a909e7cf5/scratchpad/design_neon_f2/EXCHANGE_RECORD.zh-CN.md#L27)）：接受，但附两个小条件。**
   - 理由合理：双评分合取会平白损失把握度，且 `eig` 评分噪声在两臂间对称、不制造系统偏倚，也与 E 线口径一致。
   - 条件：① 在 [DESIGN_F.zh-CN.md](file:///private/tmp/claude-501/-Users-haitianzhu-Projects-Research/2cb455ea-4b1d-42ab-99f7-2d9a909e7cf5/scratchpad/design_neon_f2/DESIGN_F.zh-CN.md#L74) 对齐说明第 123 行的口径（用第二次评分完整重跑 Holm + `p_worst` + 方向门控），并把“结论对评分波动敏感”直接拼进锁定的读法字符串；② 明写“首次不过、二次过仍算不过”。

---

### 6. 开跑前必须改的（按严重程度排序）与可不改的小问题

#### 必须改（锁定前）
1. **P0 — 修复等写手状态机的 4 处并发硬伤**：① 覆写 `run_writer`，防止 `no_note_late` 被覆写成 `note`，并把 `writer_outcome`/`writer_error` 写入全部放进 `group.cond`；② 在 `group.cond` 内维护单调显式状态 `barrier_released`（`Board.set` 先判是否已 `timeout` 再看时钟，防 NTP 回拨破不变式）；③ 抽成锁内幂等 `release_barrier()`，并在 `wait_until` 中同样检查 `deadline`（解决“8 次已开始后超时”和双重 `claim(BARRIER.json)` 崩溃）；④ `start(row)` 等待循环里同步检查 `writer_error` 和 `everything` 异常，写手重试前检查 `deadline` 并用 `wait_until` 替代裸 `writer_thread.join()`。
2. **P0 — 修复 `incomplete`、`harm`、Holm 与重抽死循环**：① 优先级固定为 `incomplete`（含故障坏组上限：单点 >3 组或整轮 >6 组）最高；② 把做对与时间两项的读法改成**可组合**（支持“一项过 + 另一项不利侧”，且做对因缺分不够门槛或 `p_main` 过而 `p_worst` 不过时，仅做对记缺分不完整/无法确认，**不连坐时间项、不输出“差别没有重现”**）；③ 先做方向门控（含 `T1_worst > 0`）再跑 Holm；④ 重抽函数先判空臂并返回 `None`、加重试上限，避免 `incomplete` 时死循环。
3. **P1 — 同步设计与实现说明、堵住表里挑话口子**：对齐方向门控、重抽组池定义、合并区间 `harm` 口径、二次评分敏感句并入读法表、“在这两个选定的配置上”与“分到送达”措辞统一、明写“合判未过不得凭单点 $p$ 宣称有效”。
4. **P1 — 补齐 4 个关键离线测试与 3 项开跑前核对**：测试补上 `peers == []`（等写手期间在途全结束）、写手抛未预期异常、`8 次已开始 + 60 秒超时（迟稿与无稿各一）`、单臂 0 人重抽不死循环；核对 `budget.py` 自动算出的 `sched` 时钟上限与 20,000 请求上限、`unoffered_item_ending` 不被 `sending.original.Luna.generate` 绕过、以及 `deadline` 改从 `registered_epoch` + 单调钟起算。

#### 可以不改的小问题
- 时间检验用 20 万次蒙特卡洛而非精确枚举（标准误 $0.00035$ 可忽略）。
- 第二次评分维持并排敏感性报告而不做硬门槛（完成上述措辞绑定即可）。
- `source_epoch` 到 `registered_epoch` 之间极罕见的 `started_after_source` 窗口（现有日志记录已够）。
- `fit` 裁剪沿用含 `STOP_TOOL` 的尺寸计算、以及不动上游生图工具（保跨轮可比）。
- 单题重抽与合并重抽共享丢弃条件（20 组/点时丢弃率近 0）、预测第 3 条里 1.67 倍 vs 中段 2.82 倍的表述微差。
