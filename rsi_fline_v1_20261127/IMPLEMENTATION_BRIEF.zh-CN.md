# 实现说明：F 线的运行包（rsi_fline_v1_20261127）

2026-11-27，Claude 写给 Astra。只在本目录里写文件。

## 背景

设计在 [../rsi_fline_design_v1_20261127/DESIGN.zh-CN.md](../rsi_fline_design_v1_20261127/DESIGN.zh-CN.md)，先读它，规则以它为准。一句话：E 线的同组随机分配（笔记落板时把在途的同伴分成“送”“不送”两半）再做一次，这次**不带停止工具**、**来源结束后先等写手再补位**、只在两个点上、判断换成“每组人数固定、比普通比例”的检验，做对和时间两项用 Holm 一起校正。

本包在 `../rsi_eline_v1_20261127`（E 线的包，审过、跑过）上面改。除下面列出的之外，一个组怎么跑**一个字不改**。

## 做法：照抄 `../rsi_eline_v1_20261127`，只改下面列的

把 E 线包的全部 `.py` 和 `haiku-5-5.toml` 复制到本目录（不要复制 `LOCK.*.json`、`AUTHORIZATION.*.json`、`DELIVERY_REPORT`、`REVIEW_CLAUDE`、`IMPLEMENTATION_BRIEF`、`README`），包内相对导入照旧。E 线开跑后在 `runner.py` 里接进去的 `unoffered_item_ending_v1_20261127` 保留。然后：

### 1. plan.py

- `PREFIX = 'rsi-fline1-'`。只有一种组：`SPLIT = 'split_free'`，短名 `sx`。`PARTS = (SPLIT,)`。
- 两个单元，每个 20 块，每块一个组：

  | 单元 | 题 | 执行者档位 | 题目目录（相对 `tasks.BASE`） | 块数 | 种子 |
  |---|---|---|---|---:|---:|
  | `f1-low-eig` | largest-eigenval | low | `tb2-screen15-preparation/tasks/largest-eigenval` | 20 | 2026112752 |
  | `f1-low-sched` | llm-inference-batching-scheduler | low | `nonsecurity-screen2/tasks/llm-inference-batching-scheduler` | 20 | 2026112751 |

- `DRIVE_ORDER = ('f1-low-eig', 'f1-low-sched')`。`PREDICTIONS` 换成设计里“事先的预测”五条（原文照抄成字符串）。
- 分法函数 `draw` 和种子标签的格式（`'{seed}/split/{group}'`）**不改**。测试里钉住的例子按新种子、新组名（`b01-sx`）重算。
- E 线的单元名（`e1-…`）和更早的单元名在本包的各个入口一律拒绝。题目照旧先过共用排除清单；只读 `task.toml` 和 `instruction.md`，不读测试和参考解。

### 2. 不带停止工具（modes.py）

`split_free` 组的执行者没有 `stop` 工具，做法**照 C 线不带停止工具的组**（`../rsi_cline_v1_20261123/modes.py` 里 `free()`、`Luna.recovery_note`、`Luna.generate`、`Luna.fit`，以及那个包里和它们配套的测试）：

- 执行者的请求只有原版的两个工具，从不加 `stop`，也不处理 `ActorStop`（走 `sending.original.Luna.generate`）。
- 没带工具调用的回复之后的那句提示用原版的措辞（`original_protocol.EXAM_RECOVERY_NOTE`）。
- 输入裁剪的边界照 C 线的做法（`fit` 里仍按带 `stop` 的工具表量大小，和 C 线不带停止工具的组、以及带停止工具的组一致）。
- 尝试 id、写手 id 的正则要认得 `sx`；`free()` 认 `sx`。
- 锁文件里 `ours.stop_tool`（E 线是 `dict.fromkeys(PARTS, True)`）改成 `False`。
- 运行目录里不会再有拒绝停止的日志；审查和分析里凡是数“放弃”“被拒绝”的地方，本包里应当恒为 0，不要删字段，照实是 0 就行。结束方式只剩交卷、做到时限、被切断等。

请确认并在交付报告里写明：`sx` 尝试的执行者请求经过的每一条路都不会带上 `stop`；检查员、写手不受影响。

### 3. 来源结束后先等写手，再补位（新的调度规则）

现在的调度在 `../rsi_ours_v1_20261109/groups.py` 的 `run_group`（由 `../rsi_bline_v1_20261114/modes.py` 的 `ours_part` 调用）；来源和写手在 `../opus_live_round_v1_20261109/campaign.py` 的 `Group.on_end`／`run_writer`；笔记落板在本包的 `delivery.Board.set`。不改旧包的文件；在本包里放自己的 `run_group`（照抄再改）和需要的 `Group`／`Board` 子类，进程内替换（和 E 线 `modes.adopt()` 的做法一样，注意 `ours_part` 是通过模块名 `groups.run_group` 调用的）。

规则（设计“怎么跑”第 2 条）：

- `WAIT_SECONDS = 60`。来源登记的那一刻（`on_end` 里 `group.source` 被设上）起，这个组进入“等写手”：**不登记新的开始**，直到下面三件事里最早的一件：
  1. 笔记落板（`board.note` 不是 `None`）；
  2. 写手结束而没有笔记（`writer_outcome` 已经有了、`board.note` 是 `None`；包括三次都空、三次都没通过、请求未知、被切断这些已有的结局）；
  3. 时钟到了 `deadline = group.source['epoch'] + WAIT_SECONDS`（用来源记录里的结束时刻起算）。
- **超时之后迟到的笔记作废**：`Board.set` 在取到 `ready` 之后先比较，`ready >= deadline` 就不落板：不写 `SPLIT.json`，`board.note` 保持 `None`，在组目录里写一次 `LATE_NOTE.json`（`sha256`、`frozen_at`、`late_epoch`、`deadline`、来源、`utc`；不写笔记正文之外的东西，笔记正文已经在 `notes/<组>/NOTE.json` 里），`writer_outcome` 记 `state='no_note_late'`（带 `seconds`、`sha256`、`replies`）。这个组算没有笔记：之后开始的尝试也不带笔记，没有随机分过的同伴。
- **原子性**（重点）：“能不能登记新的开始”和“笔记能不能落板”必须在同一把锁（`group.cond`）里、用同一个时钟和同一个 `deadline` 判断，使得下面两条恒成立：
  - 笔记落板时，名单上（`starts − ended`）的每个尝试都是在“等写手”开始之前登记的；
  - 超时放行之后登记了新的开始，这个组就再也不会有笔记落板。
  现在 `start(row)` 是先等错峰和内存、再发 `position_start` 事件、再在 `group.cond` 里登记。改成：错峰和内存等完之后，在 `group.cond` 里判断是否还在“等写手”；在等就 `cond.wait(tick)` 后回到循环开头重新判断（`runtime.guard()`、错峰、内存、等写手都重新过一遍）；不在等，才**在同一次持锁里**登记开始。`position_start` 事件挪到登记之后发（时刻用登记的那个时刻）。`run_writer` 结束时已经会 `cond.notify_all()`；`Board.set` 落板后也要通知。
- 写手的线程、三次回复、空笔记再问都不动；等写手不重开写手，等的期间又有别的尝试被放行结束也不换来源。
- 两次开始之间至少隔 40 秒的错峰规则不动（等完写手之后，空出来的几个名额仍然一个一个隔 40 秒补）。
- **公开记录**：
  - `SCHEDULE.jsonl` 里加两条事件：`barrier_start`（组、来源、来源的结束时刻、`deadline`、登记时刻）和 `barrier_end`（组、原因 `note`／`no_note`／`timeout`、时刻、等了多少秒）。
  - 组目录里写一次 `BARRIER.json`：`schema='rsi-fline/1-barrier'`、组、单元、来源、`source_epoch`、`registered_epoch`（来源被登记的时刻）、`deadline`、`released_epoch`、`reason`、`waited_seconds`（`released_epoch − source_epoch`）、`running_at_release`（放行时还在做的尝试 id）、`started_before_source`（已登记开始的尝试 id）、`held_starts`（等写手期间至少有一次因为它而没能登记的次数，或者更简单：放行时空着的名额数和还没开始的尝试数，二者都写）。没有来源的组没有这个文件。
  - `GROUP.json` 里加一个 `barrier` 字段（上面那份的摘要，没有来源时是 `None`）。组用时（`seconds`、`practice_seconds`）的算法不改：等的时间自然算在里面。
  - `SPLIT.json` 的 `schema` 改成 `'rsi-fline/1-split'`，另加 `source_epoch` 和 `registered_epoch`。
- 8 次都已经开始之后才出现来源：没有东西可挡，照样写 `BARRIER.json`（`held` 为 0）。

### 4. 运行（runner.py、protocol.py 等）

- 四个并发、错峰、时限、写手（Luna high，空笔记再问）、来源规则、笔记检查 v3、Luna 和 Haiku 的重发规则、未知请求的处理、缓存、清理、虚拟机起停和共用锁、开跑前的评分自检、`ledger_read_wait_v1_20261124`、`task_limit_stall_v1_20261126`、`unoffered_item_ending_v1_20261127`：全部照 E 线的包，**不改**。
- 修复记录（`fixes`）：`task_limit_stall` 和 `unoffered_item_ending` 两个单元都从第 1 段起带上；E 线包里“空笔记再问”的那条照留（包名仍指它实际所在的地方）；另加两条本包的（日期 2026-11-27，两个单元都从第 1 段起，包名是本包），各用英文一两句：不带停止工具；等写手再补位。
- 每块最坏用时照 E 线的公式。
- 锁文件 `LOCK.<单元>.json`（schema 名 `rsi-fline/1-lock`）里除 E 线已有的内容外，写明：块数、整轮次序、`stop_tool` 为否、等写手的规则（`WAIT_SECONDS`、三种放行原因、迟到作废）、判断规则（见第 7 节，含检验的次数和种子）、设计里“事先的预测”五条。
- 运行现场的根目录新建一个：`/Volumes/Apple/ResearchRuntime/fline-v1`。
- Haiku 配置：本目录的 `haiku-5-5.toml` 必须和 `../rsi_eline_v1_20261127/haiku-5-5.toml` 逐字节相同（测试里核对）。本包自己的账本硬上限 `HAIKU_CEILING_USD = 125.`。

### 5. budget.py

- 每个单元的上限（时钟照 E 线的算法算出来，不手写）：

  | 单元 | 花费 | 请求数 | token | 检查员（Haiku）看守 |
  |---|---:|---:|---:|---:|
  | `f1-low-eig` | $14 | 25,000 | 3 亿 | $7 |
  | `f1-low-sched` | $18 | 20,000 | 4 亿 | $7 |

- 整轮上限：40 小时、$40、80,000 笔请求、10 亿 token、Haiku $14。整轮已用量只数前缀 `rsi-fline1-`。

### 6. 公开审查（review.py）

照 E 线（公开事实，不读分，`PUBLIC_REVIEW.json` 只写一次），另加：

- 每个组：`BARRIER.json` 的内容（没有则 `None`）；`LATE_NOTE.json` 有没有；没有笔记的原因里多一种“写手超时”。
- 核对（不一致就报错）：
  - 有 `SPLIT.json` 时必有 `BARRIER.json` 且 `reason == 'note'`、`ready_epoch < deadline`；
  - `in_flight` 里每个尝试的开始时刻早于 `registered_epoch`；
  - `reason == 'timeout'` 的组没有 `SPLIT.json`、`GROUP.json` 的 `note` 是 `None`，组里没有任何一次请求带过笔记；
  - `released_epoch` 之前（`registered_epoch` 之后）这个组没有登记过新的开始。
  - E 线已有的核对（用 `plan.draw` 重算分法等）照留。
- `peers` 每行另加：`age_at_ready`（落板时已经做了多久）、`started_after_source`（开始时刻是否晚于 `source_epoch`；只列出，不报错）。
- 干扰的公开数：每个 `withhold` 的同伴在自己结束之前，组里有没有落板之后才开始的尝试（`met_later_start`）。
- `summary` 里另加：等写手的组数、三种放行原因各几个、等的秒数（最短、中位、最长）。

### 7. 判断（judgment.py、analyze.py）：整个换成下面这一套

`analyze --public`、`analyze --out`（只写一次 `ANALYSIS.json`，`DRIVE_ORDER` 里每个已有运行目录的单元都必须给了锁好的公开记录）的用法照 E 线。E 线那套“两步、固定次序”的统计量**不要了**（不要留着并排算）。

- **单位**：干净的组里的 `peers`。先去掉公开记录里 `end_epoch <= ready_epoch` 的（`ended_before_ready`；另外列出，不进任何数）。剩下的人按 `arm` 分两边；每个组两边的人数 `(n_g1, n_g0)` 就是剩下的人里实际的数。
- **做对**（`y` = 首次评分 1／0）：
  - 主分析只用有首次评分的同伴，每个组两边的人数取有分的人里实际的数。
  - 统计量：单元 c 里 `d_c = S_c1 / n_c1 − S_c0 / n_c0`（S 是做对的人数，n 是人数，都是该单元各组合起来的）；`T1 = 两个单元 d_c 的平均`。这也是报告的效应量。
  - 零分布：每个组里把这些人重新分，**保持 `(n_g1, n_g0)` 不变**，同一组内所有分法等可能。**精确算**：一个组里“送”的一边做对的人数服从超几何分布（组里 `n_g` 人、做对 `s_g` 人、抽 `n_g1` 人），同一单元的组做卷积得到 `S_c1` 的分布；`d_c` 是 `S_c1` 的线性函数（`n_c1`、`n_c0`、`S_c` 都是常数）；两个单元再合起来。全程用整数和 `fractions.Fraction`。`p = P(T1* ≥ T1 − 1e-12)`，单侧。
  - **最坏的填法**：把没有首次评分的同伴也算进来，“送”里缺的记 0、“不送”里缺的记 1，同样算一遍 `p_worst`。**拿去判的 `p1 = max(p_main, p_worst)`**；没有缺分时两者相同。最好的填法也算、只报。
- **收尾用的时间**（`r` = `remaining_seconds`，公开数，去掉 `ended_before_ready` 之后每个同伴都有且大于 0）：
  - 统计量：单元 c 里 `l_c = log(mean_r(deliver) / mean_r(withhold))`；`T2 = 两个单元 l_c 的平均`。报告的效应量是 `exp(l_c)` 和 `exp(T2)`（几何平均的比）。
  - 零分布：同样保持各组两边人数不变地重分 200,000 次（种子 2026112762）。`p2 = (1 + #{T2* ≤ T2 + 1e-12}) / 200001`，单侧（更短）。
- **够不够判**：每个单元都要满足：至少 6 个两边都有人的组；每边至少 10 个同伴（做对那一项按有首次评分的人数，时间那一项按全部）。任何一个单元不满足 → `incomplete`，两项都不判（数照算照写，标明没有判）。
- **Holm**：`p1`、`p2` 里小的那个 ≤ 0.025 才算过；它过了，另一个 ≤ 0.05 也算过。另外要求过的那一项点估计在预定方向（`T1 > 0`；`T2 < 0`）。
- **95% 区间**：每个单元里按组有放回重抽 10,000 次（做对种子 2026112763，时间种子 2026112764；抽的是全部干净的、有同伴的组），哪个单元有一边空了就丢掉重抽（记下丢了几次），取 2.5／97.5 百分位。每个单元各自的区间也报。
- **读法**（文字照设计“读完分后怎么写”的表，做成常量；每种后面接上设计里那句固定的话）：
  - `harm`：做对的 95% 区间整个在 0 以下，或时间比的 95% 区间整个在 1 以上（优先于下面四条；写明是哪一项）。
  - `incomplete`：人数不够。
  - `both`、`correct_only`、`time_only`、`none`：按 Holm 的结果。
- **只报不判**（都写进 `ANALYSIS.json`）：
  - 每个单元各自的两项：两边的分子、分母、比例、差、精确 p；两边平均剩余秒数、比、p（单元内同样的重分，种子另取并写明）；区间。
  - 第二次评分下做对那一项（同样的检验，含最坏填法）和按它重做 Holm 的读法；两次读法是否一致；两次评分不一致的位置清单。常量文字里备一句：首次过、第二次没过时写“结论对评分波动敏感”。
  - 实际收到笔记的同伴（`deliver` 且 `received`）对 `withhold` 里落板后还发过请求的同伴：比例和人数。
  - 两边各自怎么结束的（按 `actor_status` 计数），每种里做对几个。
  - 每个同伴整次尝试的 token（照旧包的两份算法），两边的平均和比。
  - 按 `age_at_ready` 不到 60 秒／60 秒以上分开的两边比例（标明是事后的描述）；`started_after_source` 的人数。
  - 干扰：`withhold` 里 `met_later_start` 的人数。
  - 等写手：三种放行原因的组数、等的秒数。
  - 和 E 线并排的那几个常数（设计里写的 36/38 对 14/28、等权差 0.465，标明是 E 线做到一半的同伴、不同轮次、只作描述；写成常量，不去读 E 线的文件）。
  - 按“来源的首次评分对／错”分开的两边比例（事后的描述）。
  - 每个组一行：8 次里做对几次、组用时、笔记多久写好、等写手多久和放行原因、在途几人、两边各几人、来源的首次评分、写手回了几次、有没有笔记。
  - 写手：用上“空笔记再问”的组数、其中写出笔记的组数、没有笔记的组数和原因（含写手超时）。
  - 全部已开始位置的表：计划、已开始、做对、已知失败、未知、没开始，以及已花的成本（照 E 线）。
- 不新增依赖（没有 numpy，用标准库）。`rsi_eline_check_v1_20261127` 不再需要（它那种检验现在就是主检验），不要导入它。

### 8. drive.py、write_lock.py、launch.py、cleanup.py、accounting.py、evidence.py

照 E 线，只改单元名、前缀、根目录。`drive` 不带参数时按 `DRIVE_ORDER` 跑；每个单元先 `runner --check`；一段没有干净结束就停下、保留现场。环境变量名沿用 `CLINE_CELL`、`LADDER_LEG`，批准文件格式沿用（`AUTHORIZATION.<单元>.json`）。

### 9. 测试（都离线：不联网、不用真 key、临时账本）

- 计划：两个单元、各自的题、档位、20 块、每块一个 `split_free` 组、`DRIVE_ORDER`、旧单元名被各入口拒绝、`draw` 的钉住例子。
- 不带停止工具：`sx` 尝试的执行者请求里没有 `stop`、没带工具调用时的提示是原版的措辞、裁剪边界和 C 线不带停止工具的组一致；写手和检查员的请求不变（把 C 线包里对应的测试搬过来改到 `sx`）。
- 等写手（重点；用可控的时钟和脚本化的组走完共享调度、补位、写手、`split`）：
  - 来源结束、写手写了 15 秒：这 15 秒里没有登记任何新的开始；落板时名单只有来源结束前开始的尝试；落板后空位照错峰规则补上，新开始的第一次请求就带笔记；`BARRIER.json` 的 `reason == 'note'`。
  - 写手三次都空（或返回 `None`）：写手一结束就放行，`reason == 'no_note'`，之后开始的尝试不带笔记，没有 `SPLIT.json`。
  - 写手 61 秒后才交回合格的笔记：第 60 秒放行（`reason == 'timeout'`），新的尝试登记了开始；迟到的笔记不落板，有 `LATE_NOTE.json`，`writer_outcome.state == 'no_note_late'`，组里之后没有任何请求看到笔记，没有 `SPLIT.json`。
  - 边界：笔记恰好在 `deadline` 前落板 → 落板有效、之前没有新开始；恰好在 `deadline`（`ready >= deadline`）→ 作废。
  - 并发：多个线程同时不停地尝试登记开始和落板（时钟在 `deadline` 附近抖动），跑若干轮，两条不变式都不破。
  - 等写手期间在途的尝试照常结束，它空出的名额同样被挡住，直到放行。
  - 8 次都已开始之后才出现来源：不出错，`BARRIER.json` 照写。
  - `position_start` 事件只在真正登记开始时发一次。
- 送法：E 线的 `split` 测试搬过来改到 `sx`（`withhold` 的尝试自始至终看不到笔记、送达审计、并发 `view`）。
- 写手：E 线的三个空笔记测试照留。
- 预算：单元上限、整轮上限、只数本前缀、超限时拒绝、Haiku 配置逐字节相同、`HAIKU_CEILING_USD`。
- 判断：用构造的公开记录和评分核对：
  - 做对的精确 p 和暴力枚举全部“保持各组人数”的分法的结果一致（小例子，含奇数人数的组、只有 1 人的组、两边人数不等的组）；
  - 时间的 p 在小例子上和暴力枚举的精确值接近；
  - **人数不等时不会说反**：构造“送的一边人多、做对人数多、但比例更低”的例子，`T1 < 0`、p 大；
  - Holm 的四种结果各一个例子；`harm`；`incomplete`（某个单元两边都有人的组不到 6 个、某边不到 10 人各一个）；点估计方向不对时不算过；
  - 缺分：最坏填法使 `p1` 变大的例子；`ended_before_ready` 的人被去掉后两边人数按剩下的算；
  - 第二次评分并排、读法不一致时的标记；`--out` 只写一次；缺公开记录时拒绝。
- 审查：`SPLIT.json` 被改过时报错；`BARRIER.json` 和事件对不上（放行前有新的开始、`timeout` 的组却有 `SPLIT.json`）时报错。
- E 线包里仍然相关的运行期测试（重发、未知请求、被切断、清理、内存看守修补、没提供的输出项等）搬过来改到新单元名上，要过。

### 10. 文档

- `README.zh-CN.md`：用法（写锁 → 备批准文件 → 冻结提交 → `drive` → 每个单元 `review --show` 再单独 `review --lock` → 两个都锁完后 `analyze --public` 再 `analyze --out`），和 E 线包的差别。
- `DELIVERY_REPORT.zh-CN.md`：做了什么、和本说明的差异、锁的次序和两条不变式的核对结论、`sx` 的请求不带 `stop` 的核对结论、测试命令和结果、要 Claude 亲手核对的事。

## 不要做的事

- 不联网，不读任何 key（`~/.config/research-*` 都不碰），不启动虚拟机或容器（不运行 `colima`、`docker`），不发模型请求，不打开真实评分文件，不读被排除的题，不读题目的测试和参考解。
- 不 `git add`、不提交；不改本目录之外的任何文件（别的包只读）。
- 不生成 `LOCK.*.json` 和 `AUTHORIZATION.*.json`（Claude 来写）。
- 除第 2、3 节之外，不改一个组的做法、重发规则、记账规则。
- 不新增依赖。

## 测试命令（从 `10_rsiagent_self_improvement` 目录执行）

```bash
PY=/Volumes/Apple/ResearchRuntime/terminal-bench-v1/venv/bin/python
PKG=rsi_fline_v1_20261127
mkdir -p "$PKG/.offline-tmp"
env -u CLINE_CELL -u BLINE_CELL -u LADDER_LEG TMPDIR="$PWD/$PKG/.offline-tmp" \
  PYTHONDONTWRITEBYTECODE=1 "$PY" -B -m pytest -q -p no:cacheprovider "$PKG"
rm -rf "$PKG/.offline-tmp"
```
