# 第二份运行包的第一轮修改说明（Claude 写给 Astra，2026-12-02）

锁定前两位审查员（你和 Neon）各审了一遍这个包。Claude 对着代码核过，要改的列在[核对记录](../hline_pkg_review_check_v1_20261202/README.zh-CN.md)的表里（第 1–9、11、12 条），设计已改成[第 4 稿](../rsi_hline_design_v1_20261202/DESIGN.zh-CN.md)。你的报告在 `../hline_pkg_review_check_v1_20261202/ASTRA_REPORT.md`，Neon 的在同目录 `NEON_REPORT.md`。

## 规矩

- 只在这个目录里改代码和测试。不碰 `results/`、`AUTHORIZATION.*.json`、`LOCK.*.json`、`POOL_AUDIT.json`、`TASK_FETCH.json`、`SCREEN_RULINGS.json`、`REVIEW_CLAUDE.zh-CN.md`、`DELIVERY_REPORT.zh-CN.md`、`IMPLEMENTATION_BRIEF.zh-CN.md`。`LOCK.screen.json` 由 Claude 改完后重新生成；测试里要用锁就用合成的。
- 不提交，不发起真实运行（不起虚拟机、不调 Docker、不发模型请求），不读评分（`results/` 不要打开），不读任何 key（`~/.config/research-*` 一律不碰；测试只用假的客户端和临时账本）。
- 第一份包 `../rsi_hline_v1_20261202` 和别的旧包不改。
- 最小的完整改动，照周围代码的写法。

## 每条怎么做

每条**先写一个能重现问题的测试**（改之前跑一次，确认它失败），再改代码，再确认它过。报告里逐条写：测试名、改前的失败输出摘要、改了哪几个函数。如果某条你重现不出来，就写重现不出来、为什么，不要硬改。

1. **时间最坏读法**：送的一边结束在未知请求上的同伴，剩余时间取 `max(实际剩余, 开始 + 时限 − 落板)`；删掉 `judge` 里“落板时预定时限已到 → 整项无法估计”那一段。不送的一边照实际。`RULE` 里对应的文字一起改。
2. **撞上限的分法**：准入被拒（`Budget.reserve` 和账本 `reserve` 抛 `BudgetError`）的当时，把“哪一级（group／process／screen／round／ledger_hard_cap／deadline）、哪个账本、哪一项（requests／tokens／usd／lanes／clock）”写进公开记录能读到的地方（终止记录或单独一份只写一次的文件）。
   - 筛查 `classify` 按这份记录分，不再调 `current_shortfalls()` 反推：group 级、筛查组自己的整段额度（筛查组一段就是一组）、这一组的未知请求占满名额（没有本段在途请求时 lanes 满）→ `task`；screen、round、ledger_hard_cap、筛查截止 → `limit`。记录缺失或级别不认识 → 停下（`RuntimeError`，保留现场），不猜。
   - Neon 指出开组前的检查（`technical_gate`）在 `begin_group()` 之前花钱，筛查组撞自己的看守时总是账本先拒。核实这一点；如果属实，让这一组的看守和这一组的起点对齐（开组前检查的花费要么算进这一组，要么起点记在检查之前），保证撞这一组的额度时记下的级别是 group。
   - 正式轮：`drive.cell_limit_stop` 不再把这一组的看守当单元停下。一组撞自己的看守 → 这一组记坏组，驱动从下一组接着开一段（照现有的续段办法），单元余量放不下下一组时才停。单元级、轮级、账本硬上限照旧停单元。
3. **锁和重放**：
   - `screen.history()`／`replay()`：每组从 `PUBLIC_REVIEW.json` 和两次评分重算判定（调 `verdict` 同一套），和 `SCREEN_VERDICT.json` 逐项比，不一致就停。
   - 批准文件绑定：`AUTHORIZATION.screen.json` 要有 `lock_sha256`（`LOCK.screen.json` 的哈希）、`source_sha256`（包里所有被 git 跟踪的 `.py`、`.toml` 按路径排序后的内容哈希，写一个函数算）、`screen_caps`、`round_caps`；开跑前（`runner --check`）和每段开头都核对，任何一项对不上就不开。正式单元的批准照样绑定（锁哈希、代码哈希、单元上限）。
   - 删掉 `LATE_ENVIRONMENT.json` 对入选和第二遍的作用（`late_environment` 和它的调用处）；`replay` 的输出里不再有这一项。
   - `stage0.lock()` 补钉：两个模型配置 `.toml` 的哈希；各级看守和硬上限（每组 Muse $8、Haiku $5、1 亿 token、6,250 请求；账本硬上限 $140、$185）；本地估上界的规则（阈值公式、已知块型清单）；`WAIT_SECONDS`、`PREFLIGHT_RESTARTS`；正式单元的上限（Muse $20，Haiku $14／$16，24 个未知停线）；工作目录规则。锁前对 39 份 Dockerfile 各跑一次 `workdir()`，结果钉进锁；有算不出的就让生成锁失败。
   - 复用本地题目文件夹时，按 `TASK_FETCH.json` 逐个核文件哈希（或树），对不上就停。
   - 镜像摘要维持“第一次拉取时钉下、写定后才发请求”，不改。
4. **一组的记录对不上**：公开审查遇到分组、落板、送达审计前后对不上时，不要让整段抛错；把它封成这一组的坏因（筛查：归 `task`、不顶替；正式：坏组），封好之后材料再被改照样报错。正式分析对带 `INTERRUPTED_UNKNOWN` 的位置一律当没有分（即使有分数文件）。写完读分标记后中断，能从封好的读分进度续算，不能重新读一次已读过的分去改结果。
5. **环境故障**：
   - `images.call` 的基础设施报错清单和 `stage0.INFRA_ERRORS` 统一；`images.checked` 抛错时带上截断的 stderr；`observe_container_start` 不吞 `InfrastructureError`／`OSError`，保留原始异常和出在哪一步。
   - 宿主机或虚拟机磁盘满算基础设施，要有当时记下的磁盘余量（或守护进程状态）作证据；只凭段失败文字里有 “no space left on device” 不算。
   - 一段开头的评分自检没过单列（新的计数，比如 `late_self_check_failed`），不混进环境检查不过的 X。
   - `judgment.NO_FORMAL[1]`：把“开始了环境检查、没做完”的数也写进句子，做过的、没做完的、没轮到的三个数合起来是 39；设计第 4 稿有这句话的意思，措辞你定，交给 Claude 审。
   - `classify` 走到最后：只缺文件、没有新报错的组 → `task`（不交 `ruling`）；只有出现没收录的新报错、又没有任何题自身证据时才交 `ruling`。
6. **续段和截止**：`runner.check_room` 对续段按这一段实际还要的时间准入（已开始的组剩下的部分），不是再要一整组；环境检查、逐题清理、最终清理和运行时钟共用同一个绝对截止时刻（筛查截止），各自不能越过。现有的重叠区间去重保留。
7. 不改（在途同伴的定义维持登记名单，和 F 线、正式轮的随机分组一致）。
8. **送达**：`received` 只认第一笔真的发出去、带着笔记的生成请求（`DispatchRecorder` 那一层能看到）；构造提示、数 token 失败而没发出生成请求的不算收到。
9. **裁定时间**：`screen.ruling` 按每条裁定自己被提交的时间核先后（比如每条一个文件，或用 `git log` 找加入这一条的提交），不按整个文件最后一次提交。
11. **补两组测试**：跳过数 token 的生成请求如果失败或未知，账本那一笔仍留着字节上界（`input_bound`）；`analyze.py` 对干净组里没在落板前结束的未知位置，给出正的有限 `remaining_seconds`、`start_epoch`、`ready_epoch` 和 `unknown_request=True`。不对就改。
12. `test_trial.py:41`：开发组已批准开跑，测试改成不再要求它是草稿。

## 交付

- 全部离线测试逐个文件跑，报每个文件的项数和结果。
- 写 `FIX_REPORT_1.zh-CN.md`（中文、直白）：逐条的测试名、改前失败摘要、改动的函数；重现不出来的写原因；有没有碰到这份说明没想到、需要 Claude 定的事（列出来，不要自己定规则）。
