# 实现说明的补充 2：第二次只读审查之后要改的几处

2026-11-29，Claude 写给 Astra。补充 1 改完之后，Claude 请你和 Neon 各做了一次只读审查，逐条对着代码核过，下面是成立的几条。设计 [DESIGN.zh-CN.md](../rsi_gline_design_v1_20261129/DESIGN.zh-CN.md) 已经跟着改了，先读这几节改后的原文：

- 第 0 步第 4 条；
- 筛查门槛 5；
- “一个筛查组跑到一半撞上上限”和它下面两条；
- “坏组太多”；
- “故障”一节里的“筛查组怎么归类”和“一段开头的评分自检”；
- 预算表里筛查那一行。

其余照旧，只在本目录里写文件。

## 1. `screen.classify` 重写（最要紧）

现在的写法有四处不对：

- 组结构完整、这一段正常结束，只因为 `infrastructure_faults` 里有一条 Docker 告警，就判成 `infra`。
- 这一段明确停在外部下载失败，同时有 Docker 告警，仍判 `infra`（`infrastructure_faults` 排在停因前面）。
- 段首自检 `retryable` 排在基础设施前面：Docker 守护进程出错导致容器起不来，会被判成题自己的“环境不过”。
- `ATTEMPT_MEMORY` 兜底：一段因为不明原因停下，只要这一组早先有任务容器碰到内存上限（正常的 cgroup 回收），就判成 `task`，这道题直接淘汰。`TASK_STOP` 里的三个“unknown request”标记也会把接口中断判成题的问题。

**改成下面的次序**（设计“筛查组怎么归类”的原文）：

1. **干净**：结构原因为空，并且这一段没有停下（没有 `failure`、`abandoned`、硬停的 `pressure`、`preflight_fault`、`stop_reason`）。告警、`infrastructure_faults`、`task_faults` 都只作描述，不影响 `clean`。
2. **评分自检**：`preflight_fault.kind == 'false_positive'` → `task`（“环境不过”）。
3. **撞上限**（`stop_reason` 非空，或 `BudgetError`、`not_started`）：用和开组前同一个算法（第 2 节的 `shortfalls`）看筛查和整轮的上限还放不放得下下一组。
   - 放不下 → 新的类别 `limit`：筛查到此为止，这个点记“没筛完”，`SELECTION.json` 照写。
   - 放得下 → 是这一组自己的看守 → `task`（没入选，不进第二遍）。
4. **停下这一段的那件事**，分别看它指向哪一边：
   - 指向基础设施：停因（`failure`、`abandoned_reason`）里有 `INFRA` 的标记；或者 `infrastructure_faults` 里有 `ledger`、`driver`（这两条本来就取自 `TERMINAL.json` 的停因）；或者 `infrastructure_faults` 里有 `docker_daemon`，而这一段确实停下了。
   - 指向题：内存看守硬停，且停的是这一组自己的任务容器（`pressure_groups` 含这一组，或 `owned_task*`）；或者停因里有任务容器被杀或 OOM、外部下载失败的标记。
   - 只指向一边，就照那一边。
5. **段首自检 `retryable` 而重开用完**：第 4 步里有基础设施的证据 → `infra`；没有 → `task`（“环境不过”）。
6. **段没停但组坏了**：看结构上坏掉的那几个位置（缺公开锁或结束时刻的）自己的 `position_faults`：
   - 有 `task container OOM` 或 `external download failed`，且没有基础设施的证据 → `task`；
   - `task container reached memory limit`（只是碰到上限）不算原因。
7. **其余**（两边都指、都不指）→ 抛错，驱动停下，保留现场。

另外两处删掉：

- 删掉 `ATTEMPT_MEMORY` 的兜底。
- `TASK_STOP` 里删掉 `'unknown request'`、`'unknown attempt request'`、`'unknown writer request'`。

`screen.state`、`replay`、`main` 要认得 `limit`：

- 遇到 `limit` 就停筛查，写 `SELECTION.json`；
- 这个点按设计记“没筛完”，后面没开的点记“没筛”；
- 筛查停在第 P 遍第 Q 个候选。

**测试**（合成记录）：

- 结构完整、段正常结束、只有一条 Docker 告警 → `clean`。
- 停因是外部下载失败，同时有 Docker 告警 → `task`。
- 段首自检 `retryable`，重开用完，有 `docker_daemon` → `infra`；没有 → `task`。
- 停因不明，组里早先有一个任务容器碰到内存上限 → 抛错（不是 `task`）。
- 段没停、组坏在一个位置缺公开锁，那个位置有 `task container OOM` → `task`。
- 撞上筛查上限停下的一段 → `limit`，并且 `SELECTION.json` 写得出来；撞这一组自己的 $5 看守 → `task`。
- 改掉现在钉住旧行为的测试（`test_screen.py` 里“碰到内存上限 → task”那条，以及 `retryable` 先于基础设施的那条）。

## 2. 筛查的上限：留够预留、按运行用时算

**现在的问题**：

- `screen.shortfalls` 只看 `usage[k] >= cap`。比如 Haiku 已用 $13.20、上限 $14，检查放行；下一组第一笔检查员请求预留 $1.08，就撞上 `BudgetError`。之后 `classify` 不认识这种停法，抛未知故障。重跑 `drive --screen` 时运行目录已经在，又跳过检查，再死在 `classify`，`SELECTION.json` 永远写不出来。
- `round_use(screening=True)` 的用时是墙钟（`now - min(starts)`）。筛查停下、等 Claude 排查的时间也会吃掉 24 小时。

**要改成**：

- `shortfalls` 要给下一组留够最坏的预留：
  - Haiku：剩下的至少 $4.32（4 笔同时预留，每笔 $1.08）；
  - Luna：剩下的至少 $1.53（4 个尝试加 1 个写手同时预留，每笔 $0.306，F 线账本里的实际预留）；
  - 用时：剩下的至少一组的最坏用时（`BLOCK_WORST_SECONDS` 加清理）；
  - 请求数和 token：剩下的至少一组的上限。
  - 放不下就是撞上筛查的上限：第 1 节里的 `limit`；开组前就放不下的，照现在写“没筛”。
- 筛查的用时改成和整轮一样，把各段的 `elapsed_seconds` 相加（没结束的段算到现在）；`round_use` 里 `screening` 时的墙钟写法删掉。
- 重跑 `drive --screen` 时，最后一段运行目录已经在、并且停在撞上限：走第 1 节的分类得到 `limit`，写入选记录，不再抛错。

**测试**：

- Haiku 已用 $13.20 时，`shortfalls` 报 Haiku 不够。
- 两段之间隔 10 小时，筛查用时只算两段的运行用时。
- 撞上限停下后重跑 `drive --screen`，写出 `SELECTION.json`。

## 3. 门槛 2 和门槛 5

- **门槛 2 的“在途”**：来源结束**之前**开始。和来源结束同一时刻开始的不算（`start < source_epoch`，现在是 `<=`）。
  - 这只改筛查门槛里的数。`evidence.peers` 里正式分析用的 `started_after_source` 不动，F 线的分析口径不变。
- **门槛 5 的检查员花费**：用这一组那一段在 Haiku 账本上的全部请求（`process['cost_by_provider']['haiku']`），不只是已经标上组名的。
  - 筛查一段只有一个组，这样没标上组名的预留也算进去。
  - 门槛记录里两个数都写：组内的和整段的。判用整段的。
- **测试**：
  - 已标组名的 $0.39，加一笔同一段里没标组名的 $0.02 → 门槛 5 不过。
  - 一个和来源结束同一时刻开始的同伴不算在途。

## 4. 第 0 步 import 的结局

设计已写明：import 没成功、但没有容器被杀也没报警，记“没测成”，不算不过；没有 Python、内存看守读数无效，也记“没测成”。

- 现在普通的 `ImportError`（包括 `ModuleNotFoundError`）即使没有被杀、没有报警，也判失败。要改：
  - 退出码非 0，但 `memory.events` 没有 `oom_kill`、也没有内存看守报警 → `untestable`；
  - 原因写成 `import failed without kill or alarm`。
- 压力样本有 `valid` 字段，判定现在只看 `mode`。要改：这道题检查期间有任何一个样本 `valid` 为假 → 这一项 `untestable`，原因写 `pressure samples invalid`。真的报警（`mode` 是 `soft` 或 `hard`，样本有效）照旧 `fail`。
- `stage0.lock()` 的规则常量加上这两条，和已有的“缺 curl／python → untestable”并列。
- 顺手一处：每道题 `stall.adopt()` 重复调用，要么只调一次，要么每道题开始时把 60 秒的窗口重置。选一种，写测试。
- **测试**：
  - `ModuleNotFoundError`，没有 kill、没有报警 → `untestable`，整题通过；
  - 有一个样本 `valid=False` → `untestable`；
  - 有 `oom_kill` → `fail`。

`LOCK.stage0.json` 已经生成过一次，没提交。改完 `stage0.lock()` 后我会删掉它重新生成，你不用动。

## 5. 正式单元：没开的组、评分自检、什么时候能读分

**现在的问题**：

- 一个单元第 1 段跑完 10 组，第 2 段开头的评分自检得 1 停下。第 11–20 组没开、`last['stop']` 是 `None`，`analyze` 把坏组数记成 0，这个单元按 `complete` 进了判断。
- 第 1 段就自检得 1（0 组开始），又被误写成 `not_started`（“整个单元没开”）。
- 一段因为普通故障停下、单元还等着接段时，`analyze` 也能读分。
- “只读一次”只在同一个输出目录写出后成立：换 `--out`，或者写出之前中断，都能再读一次。
- 整轮不完整时，正文只列被去掉或没开的单元，其余单元的坏组数只留在数据里。

**要改成**（设计“坏组太多”的原文）：

- **没开的组**：已开跑的单元里，计划了、没开始的组都算坏组，不管为什么没开始。`not_started` 只用于一组都没开、开跑前的检查就放不下的单元。
- **评分自检得 1**：正式单元任何一段开头 `preflight_fault.kind == 'false_positive'` → 这个单元记 `unit_incomplete`，两项都不纳入，数照算照写。
- **单元的结局**：`analyze` 读分前，每个已开跑的单元都要有下面之一，不然拒绝读分，并列出哪个单元在等什么：
  - 跑完（计划的组都开始了，最后一段 `TERMINAL.json` 和清理都在）；
  - 撞上限停下（`NOT_STARTED.json`，或最后一段的 `stop_reason` 是上限）；
  - 评分自检得 1；
  - 评分自检的重开用完（`check_leg` 已有的 2 次）；
  - `UNIT_END.json`：加一个入口 `drive --end <单元> --reason "<一句话>"`。
    - 它只在最后一段已经收好（有 `TERMINAL.json`、清理通过）时写，写一次；
    - 内容是单元名、最后一段号、理由、时间；
    - 这个文件要提交，和公开记录一起进读分前的提交检查。
- **只读一次**：
  - 输出目录固定在包里（`results/ANALYSIS/` 之类），去掉 `--out`，或者只允许等于这个固定目录。
  - 第一次读分之前，先原子地建一个 `SCORES_READ.json`（提交号、时间）；已经有了就拒绝。
  - 建了之后才打开评分。这样中途中断也不能再读。
- **整轮不完整的正文**：列出所有单元的坏组数和原因，不只列被去掉的。

**测试**：

- 第 1 段 10 组、第 2 段自检得 1 → `unit_incomplete`，不纳入；不是 `complete`，也不是 `not_started`。
- 第 2 段因为普通故障停下、没有续段也没有 `UNIT_END.json` → `analyze` 拒绝读分。
- 写了 `UNIT_END.json` 之后，没开的组算坏组；超过 3 个，这个单元不纳入。
- 第二次跑 `analyze`（包括换输出目录）→ 拒绝。
- 改掉 `test_analysis.py` 里把旧行为写进断言的那条。

## 6. 端到端：组用时传到门槛 5

我核过 F 线真实的公开记录，`groups[i]` 里有 `seconds`（f1-low-sched 第 0 组 1955.8 秒），所以门槛 5 应该能拿到。但 `test_screen.py` 是手造的字典，没走 `review.collect`。

- 加一个测试：用 `test_runtime.py` 那样的合成运行目录，走 `review.collect` → `screen.gates`（或 `verdict`），断言组用时等于调度器写出的 `GROUP.seconds`、门槛 5 用的就是它。
- 如果你发现 `collect` 其实没把 `seconds` 带出来，在 `review.py` 里显式写上，并在交付报告里说明。

## 7. 写手的发送检查：补一个 `inner is None` 的测试

我核过真实对象：

- `RefusalAwareHTTP` 有 `.profile` 和 `.inner`（`opus_hard_screen_v7_20261104/cpa_refusal.py` 第 66–71 行）；
- `HTTPClient` 有 `.opener`（`model_providers_v2/http.py` 第 118–120 行）；
- `.patience` 来自 `luna_unsent_retry_v1_20261110.adopt`。

所以这条路径本身没问题。但现有测试都传了非空的 `inner`。

- 加一个 `inner=None` 的测试：用真实的 `RefusalAwareHTTP` 类，把 `writer` 模块里的 `HTTPClient` 和 `load_key` 换成假的。**不能读真实的 key。**
- 断言：
  - 写手重试过期时，在打开连接前抛出 `NotSent`；
  - 没过期时照常调用。

## 8. 两处小的

- `judgment.py` 里人数不够那句缺逗号：“……分到送达的在途同伴这一项人数不够，没有判。”前面拼接处补上标点。
- `screen.gates` 里 `v in (0, 1)` 改成 `type(v) is int and v in (0, 1)`（不收 `True`、`False`）。

## 不改的（核过，照旧）

- Luna 已知不完整回复、Haiku 写满输出上限的再问：F 线起一直这样用（11/12–11/13 的修复）。这两种是收到了结果，不是没有结果，不属于研究底线里“结果未知”的重发。
- 第一遍 low 上第一个组 8/8 过了门槛、第二个组和它的顶替都坏在基础设施上：第二遍用 low 上有效的那个组（8/8）判挪到 none。这和设计一致：“用这道题在 low 上有效的筛查组”。
- 筛查和三个正式单元最坏单段上限之和略超整轮上限：开跑前的检查（`room`）和 `NOT_STARTED.json` 已经管住。

## 交付

- 改完跑全部离线测试，都要过。
- `DELIVERY_REPORT.zh-CN.md` 末尾加一节“补充 2”，按上面 1–8 写明改了什么、新加的测试、测试结果。
- 约束照旧：
  - 不联网，不读 key，不运行 colima、docker，不发模型请求；
  - 不打开真实评分，不读测试和参考解；
  - 不提交，不生成锁和批准文件。
