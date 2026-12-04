# H 线第二份运行包第一轮修复报告

按《第一轮修改说明》和设计第 4 稿修改。验证用合成运行记录、临时 SQLite 账本、假客户端和合成锁。另用修改后的 `workdir()` 逐一解析了本机 39 份候选 Dockerfile，38 份得到 `/app`，`fix-git` 得到 `/app/personal-site`。没有启动虚拟机、Docker 或模型，没有打开真实 `results/` 或读取密钥。所有写入都在本运行包，未暂存、未提交。

## 逐条复现与修复

**1．时间最坏读法。** `test_worst_time_preserves_observed_overrun` 的两个合成例子改前分别算出 0.05 倍和无法估计，按实测下限都应为 1.10 倍。修改 `judgment.endpoint_groups`、`judge` 和 `RULE`。送达侧的未知同伴取实际剩余和预定剩余的较大值，不送侧取实际值。落板晚于预定时限时也能据实计算。

**2．撞上限的归类和正式轮续段。**

- `test_refusal_uses_only_admission_evidence` 改前触发了模拟的事后查余额操作。`test_group_denial_frozen_at_reservation` 找不到拒绝记录。`test_formal_group_guard_leaves_cell_open` 得到整单元停止原因 `Group request/token/cost guard reached`。
- 修改 `budget.provider_allowance/refusal`、`muse_actor.Budget.reserve/begin_group`、`observe_ledger`、`runner.create_clients/run`、`modes.run_block`。首次最终拒绝时写定级别、账本、项目、组、原因和时间。底层账本用拒绝该笔预留的同一事务区分硬上限和本段额度。`test_refusal_at_provider_transaction` 覆盖账本、筛查和整轮的金额上限。
- 核实开组前的技术检查会先花钱。筛查组把预算起点前移到技术检查之前。`test_screen_technical_calls_count_toward_group` 覆盖先花一笔、开组后再撞组上限的情形。`review.collect` 公开拒绝记录，`screen.classify` 按记录分类，缺失或不认识时保留现场。正式轮改了 `drive.cell_limit_stop/ended/run_cell`，一组撞自己的看守后记坏组，在已清理的前提下开下一段。`test_formal_guard_advances_to_next_block` 验证驱动确实启动下一段。

**3．锁、批准、重放与文件复用。**

- `test_replay_rejects_edited_verdict` 改前只翻转已保存的 `passed`，重放仍通过。修改 `screen.history/replay/reading_decision`，用封存的公开记录、两次原生评分和前面已重算的组重新执行 `verdict`，核对整份判定及读分标记。移除了 `LATE_ENVIRONMENT.json` 对入选、第二遍和输出的作用。
- 在 `records.source_sha256/approval_fields/check_binding`、`runner.verify_package/validate_approval`、`screen.main` 和 `write_lock.main` 绑定批准。源摘要覆盖按路径排序的受 Git 跟踪的 Python、TOML 文件及其内容。筛查批准绑定锁、源文件、筛查和整轮上限；正式批准绑定单元锁、源文件和单元上限。`test_approval_binds_tracked_bytes_lock_and_limits` 分别覆盖筛查与正式单元。
- `test_reused_task_checks_file_content` 改前改掉一个已下载文件，复用仍通过。修改 `fetch.fetch_task/verify_folder/pinned_manifests`、`stage0.lock/ensure` 和 `runner.verify_package`，逐文件核对路径、Git 文件模式和内容哈希。`test_pinned_stage0_commands` 使用 39 份合成题目核对锁中两份模型配置、各级上限、本地估算规则、等待与重启参数、工作目录。`test_workdir_requires_resolvable_final_stage` 另复现最终阶段继承未知基础镜像目录时，旧解析器误报可解析。修改 `stage0.workdir` 后，无法确定最终目录会阻止生成锁。镜像摘要仍在第一次拉取时写定。

**4．坏组封存、未知位置和读分恢复。**

- `test_public_review_of_interrupted_publication` 改前因落板后缺少配套的屏障记录抛出 `ValueError`。`test_completed_group_with_inconsistent_roster_is_sealed` 又发现，共用收集函数会先因组名单不一致抛出 `KeyError: b01-sx-a1`。修改 `review.collect/audit_group`、`evidence.audit_inputs/verify_inputs/reasons`、`screen.classify/history` 和 `analyze.load_reviews/validate_cell`。审计异常随该组封存，筛查归题自身，正式轮计坏组。封存后增删或改写有关原始材料，校验会停。
- `test_formal_bad_count_uses_structure_and_cell_limits` 改前给未知位置放一份旧分数，缺分数目由应有的 1 变成 0。`analyze.scored_analysis` 现在对带 `INTERRUPTED_UNKNOWN` 的位置跳过两次读分。
- `test_resume_scores_after_interruption` 改前重启遇到已有读分标记，抛 `FileExistsError`。修改 `analyze.analyze/checkpoint`、`records.once_bytes`，先锁定公开输入，再按位置和评分轮次保存原生评分文件及读出的值。`test_native_score_input_survives_interruption_before_value` 验证刚封存原生文件就中断、原文件随后由 1 改为 0，恢复仍读为 1。

**5．环境故障和未完成的环境检查。**

- `test_checked_preserves_stderr_and_infrastructure_step` 改前只看到退出码，丢了 `unexpected EOF`。`test_create_preserves_original_infrastructure_error` 检查基础设施异常和系统异常的原始类型、出错步骤。修改 `images.call/checked`、`stage0.observe_container_start/check_task/ensure`，共用基础设施错误清单，保留 stderr 末尾和步骤。
- `test_disk_failure_text_needs_observation` 改前只有磁盘满文字也得到基础设施归类。`test_pin_disk_failure_requires_evidence` 另复现镜像检查会把缺少余量证据的报错记为 `image_infrastructure`。修改 `images.storage_state/storage_full/record_host_enospc`、`cleanup.Docker.call`、`runner.run/preflight_run`、`review.infrastructure_faults` 和 `screen.classify`。磁盘满使用事发时宿主机或虚拟机余量为零的证据；单独的报错文字不能触发基础设施顶替。
- `test_only_missing_files_do_not_need_ruling` 改前因缺少组文件就转交裁定。现在只有没有题自身证据、又遇到未收录新报错时，才转交裁定。修改 `screen.classify/replay` 和 `judgment.NO_FORMAL/no_formal`，段首评分自检失败单列为 `late_self_check_failed`。环境检查分为做完、开始但没做完、没轮到三类，合计 39 道。`test_late_self_check_and_incomplete_environment_are_separate` 检查三类计数及报告文字。

**6．续段与绝对截止时刻。** `test_resume_admission_uses_remaining_work` 改前报 `Screen limit: hours`，尽管余量足够完成本段和清理。修改 `runner.check_room/admit_host/shell`、`screen.shortfalls/main/cleanup_excluded` 以及 `screen_clock.bind_deadline/deadline_scope/timeout/measure`。续段只要求尚需的工时及清理余量，宿主准入、环境检查、运行和清理沿用同一绝对截止。`test_screen_deadline_covers_admission_and_cleanup` 验证截止前只剩 0.25 秒时命令最多取 0.25 秒，截止时不启动清理。`test_driver_clock_counts_active_intervals_once` 核对重叠时段只计一次。

**7．在途同伴。** 依说明保留登记名单，没有需复现的缺陷。`test_public_peer_age_and_encounter_use_registered_starts` 和屏障测试继续覆盖登记及落板边界。

**8．送达。** `test_count_failure_does_not_deliver` 改前只发出一笔 `/count_tokens`，生成请求未发，审查却给出 `received=True`。修改 `delivery.Delivery.inject/dispatched`、`audit_note`、`muse_actor.Actor.wire_text`、`DispatchRecorder.open` 和 `review.delivery_row/check_delivery`。第一次携带笔记的生成请求进入发送层时记录请求 ID、时间和笔记哈希，审查按发送日志核对。`test_unknown_dispatched_generation_delivers_once` 验证已发出而回复未知的生成仍算一次送达。

**9．裁定时间。** `test_ruling_time_belongs_to_one_row` 中，本条裁定在时刻 3 提交、时刻 5 读分。另一条裁定在时刻 9 加入，旧代码因此报 `Ruling lacks matching evidence`。修改 `screen.ruling/ruling_time/reading_decision`，沿 Git 第一父提交历史确定当前这条完整内容的加入时间，并把它的摘要写进读分标记。测试用合成提交历史。

**11．两组补测。** 两项原行为都未复现缺陷。`test_failed_generation_receipt_keeps_input_bound` 在改前用假客户端分别返回 400 和 504，两次账本的 `input_bound` 都等于发送正文的字节数。`test_formal_bad_count_uses_structure_and_cell_limits` 的两个用例在改前也都得到正且有限的 `remaining_seconds`、正确的 `start_epoch` 和 `ready_epoch`，以及 `unknown_request=True`。同一用例随后暴露的旧分数问题已按第 4 条修复。保留原有字节上界和计时实现。

**12．开发组已批准。** `test_fresh_trial_lock_and_check` 改前把合成批准设为已批准，原断言 `approved_by_user is False` 立即失败。改为验证已批准可通过准入，并验证未签的草稿仍被拒绝。`test_trial.py` 的锁和批准全部取自临时目录。

## 离线验证

每个测试文件单独启动一个 pytest 进程。评分用例只读合成分数。

| 文件 | 通过项数 |
| --- | ---: |
| `test_admission.py` | 17 |
| `test_analysis.py` | 39 |
| `test_barrier.py` | 25 |
| `test_hline.py` | 12 |
| `test_judgment_g.py` | 9 |
| `test_muse_actor.py` | 35 |
| `test_runtime.py` | 34 |
| `test_screen.py` | 74 |
| `test_stage0.py` | 45 |
| `test_trial.py` | 3 |
| **合计** | **293** |

## 交回 Claude

- 真实筛查锁和批准文件保持原样。重建筛查锁时，现有取题收据给的是包含已省略参考解目录的整树 ID。本地的文件子集无法反推这棵整树。因此生成新锁时需要从固定提交取得一次公开 Git 树元数据，核对收据后封存各文件的模式与哈希。运行时复核使用锁内清单。本轮用合成 Git 树验证了流程。
- 绝对截止时，清理命令也会被截住。若还有镜像未清，驱动会明确报告延后清理。说明没有授权额外的清理时段，后续处置由 Claude 定。
- 第 5 条的无正式轮句子已写入 `judgment.NO_FORMAL[1]`，供 Claude 审措辞。没有改动入选门槛或开启正式轮。
