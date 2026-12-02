# 实现说明：E 线的运行包（rsi_eline_v1_20261127）

2026-11-27，Claude 写给 Astra。只在本目录里写文件。

## 背景

设计在 [../rsi_eline_design_v1_20261127/DESIGN.zh-CN.md](../rsi_eline_design_v1_20261127/DESIGN.zh-CN.md)，先读它，规则以它为准。一句话：一个组里，笔记写好的那一刻，把当时还在做的同伴按封存的随机数分成“送”和“不送”两半，比这两半同伴各自的结局。

本包在 `../rsi_dline_v1_20261125`（D 线的包，审过、跑过）上面改。D 线的一块是两个组（`new_only`、`on_finish`）；本包一块只有一个组，送法是新的 `split`。除下面列出的之外，一个组怎么跑**一个字不改**。

## 做法：照抄 `../rsi_dline_v1_20261125`，只改下面列的

把 D 线包的全部 `.py` 和 `haiku-5-5.toml` 复制到本目录（不要复制 `LOCK.*.json`、`AUTHORIZATION.*.json`、`DELIVERY_REPORT`、`REVIEW_CLAUDE`、`IMPLEMENTATION_BRIEF`、`README`），包内相对导入照旧。然后：

### 1. plan.py

- `PREFIX = 'rsi-eline1-'`。只有一种组：`SPLIT = 'split'`，短名 `sp`。`PARTS = (SPLIT,)`。`new_only`、`on_finish` 在本包的排程里不出现。
- 三个单元（一个单元一个题目点，一个进程），每个单元 14 块，每块一个组：

  | 单元 | 题 | 执行者档位 | 题目目录（相对 `tasks.BASE`） | 块数 | 种子 |
  |---|---|---|---|---:|---:|
  | `e1-low-sched` | llm-inference-batching-scheduler | low | `nonsecurity-screen2/tasks/llm-inference-batching-scheduler` | 14 | 2026112711 |
  | `e1-low-eig` | largest-eigenval | low | `tb2-screen15-preparation/tasks/largest-eigenval` | 14 | 2026112712 |
  | `e1-low-chess` | chess-best-move | low | `cline-v1-tasks/chess-best-move` | 14 | 2026112713 |

  scheduler 的题目目录请对着旧包核一次（`rsi_original_v1_20261109/protocol.py` 里它的 `dir`）；不一致就以旧包实际用的为准并在交付报告里写明。
- `DRIVE_ORDER = ('e1-low-sched', 'e1-low-eig', 'e1-low-chess')`。`kind` 这个字段不要了。`PREDICTIONS` 换成设计里“事先的预测”五条（原文照抄成字符串）。
- `schedule(cell)`：每块都是 `(SPLIT,)`。
- **分法函数（纯函数，放在 plan.py，运行和审查共用）**：

  ```python
  def draw(cell, group, in_flight):
      """in_flight: 笔记写好时在途的尝试 id。返回 order、coin、deliver、withhold。"""
      rng = random.Random(f"{POINTS[cell]['seed']}/split/{group}")
      order = sorted(in_flight, key=尝试序号 k)
      rng.shuffle(order)
      coin = rng.random() < 0.5          # 人数是偶数时也照抽，只是不用
      m = len(order) // 2 + (1 if len(order) % 2 and coin else 0)
      return dict(order=order, coin=coin, deliver=sorted(order[:m], key=k), withhold=sorted(order[m:], key=k))
  ```

  测试里钉住几个例子（0、1、2、3、4 个人；同一输入结果不变；换组名结果会变）。
- 旧包的单元名在本包的各个入口一律拒绝。题目照旧先过共用排除清单；只读 `task.toml` 和 `instruction.md`，不读测试和参考解。

### 2. 新的送法 `split`（modes.py，必要时加 delivery.py／board.py）

`split` 这种组的调度和 `on_finish`、`new_only` 完全一样（`Mode('split', 'sp', 'on_end', 'on_source', False)`：空一个补一个，第一个来源出现就开始写笔记，笔记之前什么都不传）。不同的只有谁看得到笔记：

- **笔记落到板上的那一刻**（现在是 `opus_live_round_v1_20261109.positions.Board.set`，由 `campaign.Group.run_writer` 调用），同时登记“在途的同伴”：这个组里已经记了开始（在 `group.starts` 里）、还没记结束（不在 `group.ended` 里）的尝试。用 `plan.draw` 分成 `deliver`、`withhold`。
- 这两件事（笔记可见、名单和分法定下来）必须是**原子的**：不能有哪个请求在笔记已可见、分法还没定的空档里看到笔记。建议的做法：给 `split` 组用一个板的子类，`set` 里先拿组的条件锁（`group.cond`）、再拿板的锁，在两把锁里取时刻、算名单和分法、放上笔记；`view(position)` 在板的锁里读：有笔记而 `position` 在 `withhold` 里，就当没有笔记。现有代码里没有“先拿板的锁再拿组的锁”的路径（请自己再核一遍并在交付报告里写结论），所以这个次序不会死锁。板要拿到组对象，可以换掉 `rsi_ours_v1_20261109.groups` 里的 `Group`／`Board`（进程内替换，和旧包 `adopt()` 的做法一样），不改旧包的文件。
- 结果：
  - `withhold` 里的尝试自始至终看不到笔记（之后每一次请求都看不到）。
  - `deliver` 里的尝试在下一次请求时收到（就是 `on_finish` 现在的行为）。
  - 笔记落板之后才记开始的尝试，第一次请求就带着笔记（两种旧做法在这一点上相同）。
  - 来源自己已经结束，不在名单里。
- 当场写公开记录 `groups/<组>/SPLIT.json`（只写一次）：`schema='rsi-eline/1-split'`、组名、单元、种子标签（上面那个字符串）、`ready_epoch`（和笔记的 `ready_epoch` 是同一个数）、`in_flight`（按序号）、每个在途尝试的开始时刻、`order`、`coin`、`deliver`、`withhold`、`utc`。`BOARD.jsonl` 里照旧有 `note_ready`，另加一条 `split` 事件。没有笔记的组没有 `SPLIT.json`。
- 请确认：执行者的请求拿到笔记的每一条路都经过 `view(position)`（`delivery.Delivery.inject`）；检查员、写手不受影响。
- **送达审计**（尝试上锁时做的那一步，现在是 `campaign.delivery.audit`）：`split` 的尝试用新规则：
  - 在 `withhold` 里：`DELIVERY.jsonl` 里没有一次注入、每一条的 `visible_note_hashes` 都是空的，没有 `DELIVERED.json`。
  - 其余（在 `deliver` 里、或笔记之后才开始、或组里没有笔记）：照 `rsi_ours_v1_20261109.delivery.audit` 原样。
  - 对不上就照旧抛错。
- 尝试 id 和写手 id 的正则要认得 `sp`（否则这种尝试会不带停止工具、写手会用错档位；D 线的 `modes.adopt()` 里有同样的处理）。

### 3. 写手的修补（空笔记再问）

现在 `rsi_ours_v1_20261109.notes.write_note` 里：写手回了合法的 `{"note":""}` 就直接记 `NO_NOTE.json`（`reason='empty'`）结束。本包里改成：

- 空笔记算一次没通过的回复：在这一次回复的目录里写 `NOTE_REJECTED.json`（`reason='empty note'`，`retry` 照旧表示后面还有没有机会），下一次请求带上 `previous_reply_rejected`，文字用现有的模板，其中的理由是：

  `the note was empty although the source attempt ended done after passing its independent verification, so its record does show an approach to write down`

- 仍然最多 `WRITER_ATTEMPTS`（3）次回复。最后一次回复还是空的：`NO_NOTE.json`，`reason='empty'`，`replies=3`。别的（不具体的回复再问、三次都没通过记 `no valid reply`、笔记的锁文件、`writer_replies`）不变。
- 在本包里放新的 `write_note`，进程内替换掉运行时实际调用的那一个（先查清 `ctx.write` 是在哪里绑的），不改旧包的文件。
- `CELL_FIXES` 里加一条（日期 2026-11-27，三个单元都从第 1 段起，包名是本包），用英文一两句说明这条改动。

### 4. 运行（runner.py、protocol.py 等）

- 四个并发、空位即补、时限、停止工具的规则、写手（Luna high）、来源规则、笔记检查 v3、Luna 和 Haiku 的重发规则、未知请求的处理、缓存、清理、虚拟机起停和共用锁、开跑前的评分自检、`ledger_read_wait_v1_20261124`：全部照 D 线的包，**不改**。执行者档位三个单元都是 `low`，D 线里 `none` 档位的那段处理本包不要。
- `task_limit_stall_v1_20261126`（内存看守的修补）三个单元都从第 1 段起带上，修复记录里 `cells` 写三个单元各 `1`。
- 每块最坏用时按一个组算：`2 * (agent_seconds + 600) + 300`。
- 锁文件 `LOCK.<单元>.json`（schema 名 `rsi-eline/1-lock`）里除旧包已有的内容外，写明：块数、整轮次序、`split` 的分法规则（文字加种子标签的格式）、写手的修补、判断规则（见第 6 节，含检验的次数和种子）、设计里“事先的预测”五条。
- 运行现场的根目录新建一个：`/Volumes/Apple/ResearchRuntime/eline-v1`。
- Haiku 配置：本目录的 `haiku-5-5.toml` 必须和 `../rsi_dline_v1_20261125/haiku-5-5.toml` 逐字节相同（测试里核对）。本包自己的账本硬上限 `HAIKU_CEILING_USD = 120.`（含在途预留，检查办法照 D 线）。

### 5. budget.py

- 每个单元的上限（时钟 = 块数 × 每块最坏用时 ＋ 30 分钟收尾，按第 4 节的算法算出来，不手写）：

  | 单元 | 花费 | 请求数 | token | 检查员（Haiku）看守 |
  |---|---:|---:|---:|---:|
  | `e1-low-sched` | $12 | 30,000 | 5 亿 | $7 |
  | `e1-low-eig` | $10 | 20,000 | 3 亿 | $6 |
  | `e1-low-chess` | $16 | 30,000 | 5 亿 | $10 |

- 整轮上限：30 小时、$40、80,000 笔请求、13 亿 token、Haiku $16。整轮已用量只数前缀 `rsi-eline1-`，做法照 D 线的 `round_use`。

### 6. 公开审查（review.py）

照 D 线（`review --show`、`review --lock --out <目录> --comment <意见>`，公开事实，不读分，`PUBLIC_REVIEW.json` 只写一次），另加：

- 每个组：有没有笔记、写手回了几次、其中几次是空笔记被再问、笔记多久写好（`note_ready_seconds`）、`SPLIT.json` 的内容、在途人数。
- 审查时用 `plan.draw` 按记录里的 `in_flight` **重算一遍**，和记录的 `order`、`coin`、`deliver`、`withhold` 不一致就报错；并核对 `in_flight` 里每个尝试的开始时刻不晚于 `ready_epoch`、结束时刻（公开锁里的 `ended_epoch`）不早于 `ready_epoch`（差在 2 秒以内的边界情况列出来，不报错）。
- `peers`：每个随机分过的同伴一行：`id`、组、块、`arm`（`deliver`／`withhold`）、开始时刻、结束时刻、`ready_epoch`、`remaining_seconds`（结束时刻减 `ready_epoch`，小于 0 记 0）、怎么结束的（`actor_status`）、`received`（有没有 `DELIVERED.json`）、收到时距笔记写好多少秒、笔记写好之后发了几次请求。
- 一个组 `clean`：跑完（有 `GROUP.json`）、8 次尝试都上了公开锁、送达审计都过、有笔记时有 `SPLIT.json` 且重算一致。没有笔记的组也可以是干净的（它没有 `peers`）。
- `summary` 里：已开始的块、干净的组、有笔记的组、随机分过的同伴总数和两边各多少、未结束或不干净的组的清单和原因。D 线遗留的 `cell_has_its_pairs`、`pairs_needed` 这类字段不要了。

### 7. 判断（judgment.py、analyze.py）

- `analyze --public <公开记录目录>...`：核对公开记录，不读分，打印每个单元的公开数（照 D 线，加上第 6 节的数）。
- `analyze --out <目录> <公开记录目录>...`：读首次和第二次原生评分，**只写一次** `ANALYSIS.json`（独占创建）。`DRIVE_ORDER` 里每个已有运行目录的单元都必须给了锁好的公开记录，否则拒绝。
- 单位：干净的组里的 `peers`。`y` 是这次尝试的首次评分（1／0）；没有首次评分的同伴不进第一步（另算两种填法）。`z` 是分到 `deliver`（1）还是 `withhold`（0）。每个同伴被分到 `deliver` 的概率都是 1／2。
- **第一步（做对）**：
  - 统计量：对每个单元 c（有分的同伴 N_c 个，N_c ≥ 1），`h_c = (2 / N_c) * (S_deliver − S_withhold)`，S 是该边做对的人数；`T1 = 各单元 h_c 的平均`（单元等权）。
  - 检验：单侧（`deliver` 更高）。零分布是在每个组里按实际分法重新分：偶数 n 时在所有大小为 n／2 的子集里均匀；奇数 n 时大小 (n−1)／2 和 (n+1)／2 各占 1／2、同一大小内均匀。**精确算**：每个组枚举所有分法得到整数 `S_deliver − S_withhold` 的分布，同一单元的组做卷积，三个单元再合起来（用 `fractions.Fraction`）。`p1 = P(T1* ≥ T1 − 1e-12)`。显著性水平 0.05。
  - 够不够判：全部单元合起来每边有分的同伴不少于 24 个，且至少两个单元每边不少于 6 个；否则“人数不够”。
  - 报的效应量：每个单元两边各自的做对比例（普通的比例）和差；合起来是各单元差的平均。95% 区间：在每个单元里按组有放回重抽 10,000 次（种子 2026112701），哪个单元有一边空了就丢掉重抽（记下丢了几次），取 2.5／97.5 百分位。
- **第二步（收尾用的时间，第一步过了才判）**：
  - 量是 `remaining_seconds`（公开数，每个随机分过的同伴都有，不看有没有分）。
  - 统计量：单元 c 里 `t_c = (2 / N_c) * (Σ_deliver r − Σ_withhold r) / r̄_c`，`r̄_c` 是该单元全部随机分过的同伴的平均；`T2 = 各单元 t_c 的平均`。
  - 检验：单侧（`deliver` 更短），`p2 = (1 + #{T2* ≤ T2 + 1e-12}) / (1 + 200000)`，零分布是照同样的分法规则重分 200,000 次（种子 2026112702）。显著性水平 0.05，不和第一步一起校正（固定次序）。
  - 报的效应量：每个单元两边平均剩余秒数的比（`deliver`／`withhold`），合起来是各单元比值的几何平均；95% 区间照第一步的重抽办法（种子 2026112703）。
  - 第一步没过或人数不够时，第二步的数照算照写，标明“没有判”。
- **读法**（文字照设计的表，做成常量）：
  - `both`：第一步过、第二步过。
  - `first_only`：第一步过、第二步没过。
  - `none`：第一步没过。
  - `harm`：第一步的 95% 区间整个在 0 以下（优先于上面三条）。
  - `incomplete`：第一步人数不够。
  - 每种读法的文字后面都接上设计里那句固定的话（“整组 8 次的总数上，B 线和 D 线两轮事先定的检验都没测出差别；这一轮量的是受影响的那几个同伴，不是整组。”）。
- **只报不判**（都写进 `ANALYSIS.json`）：
  - 每个单元各自的第一步、第二步（统计量、p、效应量、区间）。
  - 实际收到笔记的同伴（`deliver` 且 `received`）对 `withhold`：比例和人数。
  - 两边各自怎么结束的（按 `actor_status` 计数），以及每种结束方式里做对几个。
  - 每个随机分过的同伴整次尝试的 token（照旧包的两份算法），两边的平均和比。
  - 第二次评分下第一步的结果和读法；两次读法是否一致；两次评分不一致的位置清单。
  - 按“来源的首次评分对／错”分开的两边比例（标明是事后的描述）。
  - 没有首次评分的同伴两种填法下第一步的结果（最好：`deliver` 里缺的填 1、`withhold` 里缺的填 0；最坏反过来）。
  - 每个组一行：8 次里做对几次、组用时、笔记多久写好、在途几人、两边各几人、来源的首次评分、写手回了几次、有没有笔记。
  - 写手：用上“空笔记再问”的组数，其中最后写出笔记的组数，没有笔记的组数和原因。
  - 全部已开始位置的表：计划、已开始、做对、已知失败、未知、没开始，以及已花的成本（照 D 线）。
- 不新增依赖（这个环境里没有 numpy，用标准库）。

### 8. drive.py、write_lock.py、launch.py、cleanup.py、accounting.py

照 D 线，只改单元名、前缀和“一块一个组”。`drive` 不带参数时按 `DRIVE_ORDER` 跑还没有运行目录的单元，也可以点名 `单元[:段号]`；每个单元先 `runner --check`；一段没有干净结束就停下、保留现场。环境变量名沿用 `CLINE_CELL`、`LADDER_LEG`，批准文件格式沿用旧包（`AUTHORIZATION.<单元>.json`）。

### 9. 测试（都离线：不联网、不用真 key、临时账本）

- 计划：三个单元、各自的题、档位、块数、每块一个 `split` 组、`DRIVE_ORDER`、旧单元名被各入口拒绝、`draw` 的钉住例子。
- 送法（重点）：脚本化的一个组走完共享调度、补位、写手、`split`：
  - 笔记落板时在途的尝试被分成两半，`SPLIT.json` 和 `plan.draw` 重算一致；
  - `withhold` 的尝试之后的每一次请求都没有笔记，`deliver` 的尝试下一次请求收到，之后才开始的尝试第一次请求就有；
  - 来源不在名单里；笔记落板时没有人在途时 `SPLIT.json` 的名单是空的；没有笔记的组没有 `SPLIT.json`；
  - 送达审计：把一个 `withhold` 尝试的日志改成收到过笔记，审计要抛错；
  - 并发：多个线程在笔记落板的同时不停地 `view`，不会有 `withhold` 的尝试看到笔记（跑若干轮）。
- 写手：第一次回空笔记、第二次回合格的笔记 → 有笔记、`writer_replies == 2`、第一次的目录里有 `NOTE_REJECTED.json`；三次都空 → `NO_NOTE.json`（`reason='empty'`、`replies=3`）；第一次不具体、第二次空、第三次合格 → 有笔记。
- 预算：单元上限、整轮上限、只数本前缀、超限时拒绝、时钟按公式。Haiku 配置逐字节相同、`HAIKU_CEILING_USD` 的检查。
- 判断：用构造的公开记录和评分核对：
  - 第一步的精确 p 和暴力枚举全部分法的结果一致（小例子，含奇数人数的组和只有 1 人的组）；
  - 第二步的 p 在小例子上和暴力枚举的精确值接近；
  - 五种读法各至少一个例子；第二步只在第一步过了才判；人数不够；第二次评分并排；缺分的两种填法；`--out` 只写一次；缺公开记录时拒绝。
- 审查：`SPLIT.json` 被改过（`deliver` 和重算不一致）时 `review` 报错。
- D 线包里仍然相关的运行期测试（重发、未知请求、被切断、清理、内存看守修补等）搬过来改到新单元名上，要过。

### 10. 文档

- `README.zh-CN.md`：用法（写锁 → 备批准文件 → 冻结提交 → `drive` → 每个单元 `review --show` 再单独 `review --lock` → 三个都锁完后 `analyze --public` 再 `analyze --out`），和 D 线包的差别。
- `DELIVERY_REPORT.zh-CN.md`：做了什么、和本说明的差异、锁的次序核对的结论、测试命令和结果、要 Claude 亲手核对的事。

## 不要做的事

- 不联网，不读任何 key（`~/.config/research-muse/`、`~/.config/research-cpa/`、Haiku 的 key 都不碰），不启动虚拟机或容器，不发模型请求，不打开真实评分文件，不读被排除的题，不读题目的测试和参考解。
- 不 `git add`、不提交；不改本目录之外的任何文件（别的包只读）。
- 不生成 `LOCK.*.json` 和 `AUTHORIZATION.*.json`（Claude 来写）。
- 除第 2、3 节之外，不改一个组的做法、重发规则、记账规则。
- 不新增依赖。

## 测试命令（从 `10_rsiagent_self_improvement` 目录执行）

```bash
PY=/Volumes/Apple/ResearchRuntime/terminal-bench-v1/venv/bin/python
PKG=rsi_eline_v1_20261127
mkdir -p "$PKG/.offline-tmp"
env -u CLINE_CELL -u BLINE_CELL -u LADDER_LEG TMPDIR="$PWD/$PKG/.offline-tmp" \
  PYTHONDONTWRITEBYTECODE=1 "$PY" -B -m pytest -q -p no:cacheprovider "$PKG"
rm -rf "$PKG/.offline-tmp"
```
