### 审查范围与总评

- **范围说明**：仅审阅本次随提示附上的 17 份材料（设计第 3 稿、核对记录、研究底线、Claude 审查、交付报告、`LOCK.screen.json` 及 11 个 `.py` 文件）。提示提及但**未附入**的文件未作代码级核对：`analyze.py`、`runner.py`、`review.py`、`records.py`、`launch.py`、`write_lock.py`、`pool_audit.py`、`POOL_AUDIT.json`、`TASK_FETCH.json`、`LOCK.h0-low-sched-2.json`、两份 `AUTHORIZATION.*.json`、`TRIAL_SUMMARY.zh-CN.md` 及 `v1/` 代码（下文已标出需另一位审查员联动核对的接口点）。
- **总判断**：**暂不能锁定开筛**。筛查主流程、释放机制、双账本等待、Holm 与句式主体与设计第 3 稿对齐，但存在 **3 处会直接导致筛查停错/判错、正式单元提前死掉或本该能判的时间项被错废的实质缺陷**，以及 **1 组锁前必须堵住的锁外旁路与缺钉项**。

---

### 1. 筛查（`screen.py` / `stage0.py` / `images.py` / `drive.py`）

- **与设计一致的部分**：`screen.gates` 对门槛 1（仅豁免至多 1 个带 `INTERRUPTED_UNKNOWN`、无 `GRADE_FAILED`/`GRADE2_FAILED`/`INTERRUPTED_DOCKER`、且两次均缺分的位置，`missing == unknown and len(missing) <= 1`）、门槛 4（只比有分位置）、在途做错（只计首次为 `0`，缺分不计）、门槛 5（整段 Haiku `<= 0.55`、用时 `<= 2*seconds+600`），以及 `next_effort`（门槛 1、4 全过且有分位置合计 0 对才挪 `medium`，含“7 错 1 未知”，无 `none`）、`state`（每题两遍合计最多顶替 1 次 `infra`，组号 1–3 不越界）、`cleanup_excluded` 保护待升档/入选/共用镜像，均符合设计第 3 稿。（另：Claude 审查误读了第二遍 0 对题的清理时机——`screen.verdict` 在 `step.pass_number != 1` 时已把 `second_pass` 强制写为 `'stop'`，实际会当场清理，不会拖到筛查结束。）
- **缺陷 1（高危，筛查错判与提前停筛）**：`pkg/screen.py::classify`（`if budget_stop:` 分支）与 `pkg/muse_actor.py::Budget.begin_group/reserve` 联动出错：
  1. **本组看守永远先撞账本，绕过 `group_guard` 分支**：`technical_gate` 在 `begin_group()` 之前运行，必然先花掉一点 Haiku/Muse（如 $0.01）。因此对筛查组（`haiku.ledger` 上限 $5 与 `GROUP_USD['haiku']=5` 相同），组内撞自己的 $5/$8 看守时总是 `ledger.reserve` 先抛 `Cash budget cannot admit this request including in-flight/unknown risk`，根本进不了 `stop_reason == 'Group request/token/cost guard reached'`，全部落入 `hits = current_shortfalls(review['cell_id'])`。
  2. **跨维度把本组看守/超时错判成 `'limit'`，提前停掉筛查**：若 51.7h 时一道 1800s 题（下一组需预留 2.67h）在跑 0.4h 后撞了自己的 $5 Haiku 看守或本组时钟 `Original combined deadline reached`，`current_shortfalls` 会因 `51.7+2.67 > 54` 返回 `['hours']`，`classify` 遂把该组错判为 `'limit'`（`partial`），立刻终止整轮筛查——既把坏题记成了“撞上限没筛完”，又截断了后面本放得下的 600s/900s 题。而且 `classify` 查实时账本与时钟，不具纯函数可重放性。
  3. **把槽位占满与硬上限当成 `group_guard`**：`classify` 把任意 `failure_type == 'BudgetError'` 都当 `budget_stop`。若单组内因 Muse 异常出现 6 笔未知占满 `api_cap=6`（`Budget.reserve` 抛 `Shared request lanes are occupied...`）或撞账本硬上限，只要 `current_shortfalls` 为空，就被静默判成 `'task'`（`group_guard`），既不顶替也不停下给 Claude 看。
- **缺陷 2（中危，`C`/`U` 与发布句自相矛盾）**：`pkg/screen.py::replay`（返回 `C`/`U`/`environment_incomplete`）与 `pkg/judgment.py::NO_FORMAL[1]`。若某题在 `stage0.ensure` 期间撞上限（`screen_clock.Expired`）或基建中断后撞上限，该题既不进 `C` 也不进 `U`，只落入 `environment_incomplete`，导致 `C + U = 38 != 39`；但 `NO_FORMAL[1]` 句子只印 `{C}`、`{X}`、`{U}`，公开发布的结论会凭空少掉 1 道题。
- **缺陷 3（中危，环境检查误把基建故障记“环境不过”）**：
  - `pkg/images.py::call` 只认 5 个 stderr 词（漏了 `stage0.INFRA_ERRORS` 的 `unexpected eof`、`docker daemon unavailable`），且 `images.checked` 抛 `RuntimeError` 时丢弃 `stderr`；`Probes.parallel` 遇瞬时 `unexpected eof` 时，`stage0.check_task` 看不到原始 stderr，会误判为该题 `parallel` 失败。
  - `pkg/stage0.py::observe_container_start` 把 `create()` 的所有 `Exception` 一律包成 `ContainerStartError`，`reverse()` 重试后直接判 `'fail'`；若为未写入 `DOCKER_EVENTS.jsonl` 的瞬时 `OSError`/基建错，会绕过 `check_task` 的基建重抛。
- **小问题**：`screen.ruling` 用 `git log -1 -- SCREEN_RULINGS.json` 取整个文件的最后提交时间；一旦有第 2 条裁定提交，事后重放第 1 条裁定会因 `committed_at > before` 误报 `ValueError`。`Probes.parallel` 被 `Expired`（`SIGUSR1`）打断时，`ThreadPoolExecutor.__exit__` 会同步等 4 个 `docker exec` 最多 300s 才进 `clean_containers()`。

---

### 2. Muse 一侧（`muse_actor.py` / `releases.py`）

- **跳过数 token（`count_decision`、`Client._request`）**：按 `cached(...)` 后的最终生成请求体算 UTF-8 字节，`known_content` 递归检查 `tool_result.content`，阈值 `min(input_hard_cap, context_window - cap) // 2`（436,000），仅作用于 Muse `Client`，不碰 Haiku，符合设计。
  - **必查接口点（未附 `LedgerProxy` / `test_muse_actor.py`）**：`Client._request` 在发 `/messages` 前把 `input_bound` 塞进 `ROUTE`，只在成功返回后写 `result.receipt['input_bound']`。若生成请求**失败（500/502/503/529）或未知**，不会执行该行——必须确认 `LedgerProxy` 写 SQLite `calls.receipt` 时完整保留了 `ROUTE['input_bound']` 而非只写白名单字段，否则违反审查第 9 条。
- **准入与看守（`Budget.reserve`）**：`has_pending()` 已改查双账本，修复了 v1 的跨账本等待问题，`not pending` 时直接抛错也避免死等。但存在两处问题：(1) 如第 1 节所述，因 `technical_gate` 先于 `begin_group()`，筛查组撞自有看守时会绕过 `Group request/token/cost guard reached`；(2) `s['requests']` 结算不会下降，撞请求数上限时有在途请求会每 50ms 轮询开两次 SQLite 直到在途结束（低危性能小毛病）。
- **名额释放（`releases.py`）**：**时机与范围安全**。`after_group` 先验 `GROUP.json` 与 `run_id`，SQL 严格限定 `WHERE run_id=? AND state IN ('unknown','unknown_released')`（绝不碰 `pending`），再以 `LANE.fullmatch` 过滤 `group == completed_group`，不会释放仍可能有结果的请求或其他组/其他段的请求；`after_leg` 校验 `drive.ended()['secured']`（`TERMINAL+CLEANUP` 通过，或经 `interruption.py` 验死 PID 且停 VM 的 `ABANDONED.json`），逐笔写审计且重入幂等。注：若进程被硬杀留下 `state='pending'`，需人工核查后再转未知，程序不会误释放。

---

### 3. 正式判断（`judgment.py`；`analyze.py` 未附）

- **未附文件提示**：未见 `pkg/analyze.py`，无法核实未知位置抽取、坏组组装与单元结局；需另一位审查员确认 `analyze.py` 对干净组中所有 `ended_before_ready == False` 的未知位置均给出正有限的 `remaining_seconds`、`start_epoch`、`ready_epoch` 和 `unknown_request=True`。
- **不会说反结论，Holm/无法估计/句式主体正确**：`correct` 精确超几何卷积、`timing` 主读法与 `time_worst` 复用同一随机种子序列（配对置换）、方向先于 Holm、`unavailable` 在 Holm 中取 `p=1` 且不触发 `BOTH_FAILED`、全部新种子（`2026120251–53`/`62–64`/`71–73`）和中文句式均与设计第 3 稿逐字一致。
- **缺陷 4（高危，最坏读法既可能算短、又可能误废本可判的时间项）**：`pkg/judgment.py::endpoint_groups` 与 `judge()`（`invalid` 判断）：
  - Claude 审查中假设“预定时限已到的未知位置实际不会在途”，**在 Muse 上不成立**：Muse 单笔请求可耗时 76–117 秒乃至超时。若 `deliver` 侧同伴在 `t=0` 启动（900s 题），`t=850` 发起一笔慢请求直到 `t=1050` 以 `unknown_request` 结束：
    1. **若 `ready_epoch = 500`**：实测 `remaining_seconds = 550s`，但 `time_worst` 代入 `0 + 900 - 500 = 400s < 550s`，反而比实测更短！当同单元存在多个 `deliver` 未知同伴时，这个被算短的值会抵消其他未知同伴的保守惩罚。
    2. **若 `ready_epoch = 910`**：该同伴确在途且实测 `remaining_seconds = 140s > 0`，但 `start + 900 <= 910` 会触发 `judge()` 的 `invalid = True`，把**整项时间检验废成 `unavailable`**（Holm `p=1`），让本该能判的时间项判不了。
  - **改法**：改为 `max(p['remaining_seconds'], p['start_epoch'] + plan.POINTS[cell]['seconds'] - p['ready_epoch'])`，严格保守且永不为非正（同步微调设计与锁中的公式表述）。

---

### 4. 预算、时钟与正式单元启停（`budget.py` / `screen_clock.py` / `drive.py`）

- **数值与时钟累计**：`budget.py` 全部上限（开发 3h/$3/$5，筛查 54h/$50/$22/30 亿，正式 $20/$14/$16，整轮 146h/$115/$66/70 亿，每组 $8/$5/1 亿/6250，硬上限 $140/$185，开组线 $4.32/$2.46，前缀 `rsi-hline2-` 隔离 v1）与设计一致；`round_use` + `screen_clock.union_seconds` 正确合并了 `screen driver`、`environment`、`cleanup` 与 `hs-*` 的重叠区间，停下排查不计时。
- **缺陷 5（高危，单组看守可能杀死整个正式单元）**：`pkg/drive.py::cell_limit_stop` 将 `detail == 'Group request/token/cost guard reached'` 识别为整单元停止信号，导致 `drive.run_cell` 直接退出且 `drive.check_leg` 禁止续跑后续段（`Earlier leg already closed the cell`）。在 20/24 组的正式单元中，除非 `runner.py`（未附）在单组循环内拦截了该 `BudgetError` 而不写入 `TERMINAL.json['failure']`，否则**单单 1 个组撞上 $8/$5 看守就会永久关闭整个正式单元**（变成 `unit_incomplete`，而非只计 1/3 个坏组）。
- **小问题**：(1) 筛查撞 54h 后，`screen.main` 末尾的 `cleanup_excluded` 在 `images.cleanup` 内对每道未入选的题各自 `colima start/stop` 一次，若留存十余题待二遍，收尾会多花 5–15 分钟并略超 54h（且计入整轮 146h 时钟）；(2) 若开发组花满 $5 Haiku 且筛查花满 $22，3 单元 × $14 会触碰整轮 $66（实际开发组约 $0.1，风险低）；(3) macOS 若发生休眠，`screen_clock` 运行中按 `ACTIVE` 的 `mtime`（墙钟）而结束后按 `monotonic`，休眠会造成运行期短时高估（建议确认驱动跑在 `caffeinate` 下）。

---

### 5. 锁（`LOCK.screen.json` / `stage0.py` / `screen.py`）

- **已钉好的**：39 题名称/次序/时限/指令与 Dockerfile 哈希、取题提交与 `fetch_sha256`、`pool_sha256`、`design_sha256`、正式分配与检验种子、`judgment.RULE`、`screen_caps`/`round_caps`、事前预测；且 `screen.main()` 每次启动重算 `stage0.lock()` 强制比对。
- **缺陷 6（中高危，锁定后仍有改入选或改规则的口子）**：
  1. **`LATE_ENVIRONMENT.json` 是未授权的锁外旁路**：`screen.py::late_environment` 在 `main()` 中直接读取该文件，但设计第 3 稿和 `LOCK.screen.json` 均未提及，且代码不验锁、不验读分前时间。锁定后提交该文件即可静默把任意题踢出第二遍，改变入选名单。
  2. **`AUTHORIZATION.screen.json` 校验没绑锁哈希和整轮上限**：`screen.py::main` 只查 `approved_by_user`、`user_approval_text`、`screen_caps`、`cell_id == 'screen'`，**漏查 `lock_sha256 == records.digest(plan.STAGE0)` 与 `round_caps`**，批准签字与具体锁文件脱节。
  3. **`LOCK.screen.json` 漏钉关键配置与 `workdir` 规则**：未钉 `muse-ember-1-0.toml`/`haiku-5-5.toml` 哈希、估上界阈值（`limit // 2`、`KNOWN_BLOCKS`）、组看守与账本硬上限（`$8/$5/1e8/6250/$140/$185`）、`WAIT_SECONDS`/`PREFLIGHT_RESTARTS`、正式单元上限（`$20/$14/$16`、24 未知停线）；`rules` 字典漏列 `workdir` 规则，且 `stage0.lock()` 未在锁前调用 `workdir()` 预检 39 份 Dockerfile（若含行尾注释会在实跑时才抛 `ValueError`）。另需另一位审查员核实 `records.verify_sources()` 是否把包内代码与锁绑定。

---

### 6. 锁定前必须改的（按严重程度）与可不改的小问题

#### 锁定前必须改
1. **[P0] 修复筛查停因归类与组看守先撞账本的冲突**（`screen.py::classify`、`muse_actor.py::Budget.reserve`）：区分本组看守 vs 筛查/整轮上限 vs 槽位占满/硬上限，`classify` 依据公开记录中的真实停因分类，不再用事后的 `current_shortfalls` 反推本组死因；槽位占满与非预期 `BudgetError` 交停机排查。
2. **[P0] 修正时间最坏读法公式**（`judgment.py::endpoint_groups` & `judge`，同步 `DESIGN_H` 与 `LOCK.screen.json`）：改为 `max(p['remaining_seconds'], start_epoch + limit - ready_epoch)`，防止跨时限未知请求既算短最坏时间又误废整项时间检验。
3. **[P1] 核实并修复正式轮单组撞看守关闭整单元的风险**（`drive.py::cell_limit_stop` / `check_leg`，联动查 `runner.py`）：确保单组撞 $8/$5 看守只坏这一组而不锁死整个 20/24 组正式单元。
4. **[P1] 堵住锁外旁路并补全锁与批准绑定**（`screen.py::late_environment/main`、`stage0.py::lock`、`LOCK.screen.json`）：移除或用事前规则锁死 `LATE_ENVIRONMENT.json`；`AUTHORIZATION.screen.json` 校验补上 `lock_sha256` 和 `round_caps`；`LOCK.screen.json` 补钉模型 `.toml` 哈希、组看守/硬上限/估上界/正式单元上限及 `workdir` 规则，并在 `stage0.lock()` 预跑 `workdir()`。
5. **[P1] 修复 `environment_incomplete` 导致结论句 `C + U < 39`**（`screen.py::replay`、`judgment.py::NO_FORMAL[1]`）：把未完环境检查数明确写入停机句式或统一口径，保证总数闭合为 39。
6. **[P2] 收紧环境检查基建报错穿透**（`images.py::call/checked`、`stage0.py::observe_container_start`）：统一 `INFRA_ERRORS`、保留 `checked` 的截断 `stderr`，`observe_container_start` 不吞 `InfrastructureError`/`OSError`。

#### 需另一位审查员顺带核对（未附文件）
- `LedgerProxy` 在生成请求**失败或未知**时是否把 `ROUTE['input_bound']` 写入 SQLite `calls.receipt`；
- `analyze.py` 对干净组内未知位置的时间与 `unknown_request` 字段、坏组规则、24 未知停线；
- `review.py --show` 与 `--lock` 输出是否完全确定（无实时时间戳破坏 `FAULT_SCENE.json` 哈希校验）；
- `records.verify_sources()` 与 `POOL_AUDIT.json`/`TASK_FETCH.json`/`LOCK.h0-low-sched-2.json`。

#### 可以不改的小问题
- 筛查结束后 `cleanup_excluded` 逐题开关 Colima VM 导致轻微超 54h；`Budget.reserve` 撞请求数上限时 50ms 轮询等待在途；`screen.ruling` 的 `git log -1` 对多条裁定事后重放不兼容；`stage0` 专项探针仅覆盖 G 线原定 5 题（`ptcli`/`ptrec` 等新入池 ML 题留待筛查首组暴露）；`gates` 在 `known` 为空时 `stable=True`；`time_worst` 无法估计时 `adverse['time']` 仍可能输出描述句。
