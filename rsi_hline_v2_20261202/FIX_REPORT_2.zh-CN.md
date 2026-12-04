# H 线第二份运行包第二轮修复报告

两处误判均已在改代码前复现。修复后，筛查组用完自己的工作时间只记这道题的坏组。其他运行占用共享名额时，筛查在读分前保留现场，正式轮保留单元供排查后续段。10 个测试文件各用独立的 pytest 进程运行，共 317 项通过。

## 1．截止时刻来自哪一层

**从基础 runner 追到组合预算。** H 线的 `protocol.CELL_WORK_SECONDS` 取自 `budget.work_seconds(cell)`。基础 ladder 的 `cell.before()` 扣除早先各段用时，`runner.state()` 把剩余整秒写入 `p.WORK_SECONDS`。H 线的 `runner.check_room()` 检查筛查及整轮余量，第一段须能容纳整组和清理，续段按尚需的时间检查。通过宿主准入后，`runner.admit_host()` 再按外层绝对截止预留 1,800 秒清理。基础 [runner.main](../rsi_ladder_v1_20261109/runner.py) 随即取工作开始时间，把 `deadline = start + p.WORK_SECONDS` 写入 `WORK_START.json`。它先用这个值构造运行时，零模型预检后又把同一个值传给 `runtime.create_clients(..., deadline=deadline)`，这里已绑定到 H 线的 `runner.create_clients`。

两个提供方按离截止尚余的秒数登记本段。`muse_actor.clients` 把工作截止、Muse 登记截止、Haiku 登记截止三者中的最早值交给 `Budget`。同一运行重新构造预算时还受已有 `COMBINED_LIMITS.json` 的更早截止约束。因此 `Original combined deadline reached` 这句话本身无法判定是哪一层用完了时间。

**改前复现。** `test_screen_clock_refusal_uses_admitted_clock` 分别令组合预算、Muse 账本和运行时在边界拒绝。给足整组时间、宿主准入后由筛查截短、宿主准入后由整轮截短，三种情形的旧记录全是 `('deadline', 'clock')`。第一种因此被筛查读成 `limit`。

**修改。** `budget.screen_hours_left`、`screen.main`、`screen_clock.bind_deadline/deadline_scope` 将外层绝对截止和来源一起传给子进程。`runner.check_room/admit_host/limit_screen_work` 在开段时确定工作时钟归属。筛查组保有全部工作秒数时记 `group`，实际因外层时钟缩短时记 `screen` 或 `round`。宿主准入后的整数秒与外层绝对截止之间若有差值，`screen_clock.work_deadline` 给运行时和客户端取同一截止及来源。

`muse_actor.clients`、`Budget.__init__/reserve`、`observe_ledger`、`Runtime.__init__/guard` 以及 `runner.run` 使用已确定的来源。组合预算在登记时保存 `deadline_level`，准入拒绝时将它写入 `ADMISSION_REFUSAL.json`。测试也覆盖了下一组放不下、父进程传下更早的整轮截止，以及正式单元的时钟耗尽。筛查按 `group → task`、`screen/round → limit` 读取。正式单元的工作截止记为 `process`，驱动照旧停单元。补测为 `test_inherited_round_deadline_keeps_its_owner` 和 `test_formal_clock_refusal_stops_unit`。

## 2．共享名额由谁占用

**改前复现。** `test_lane_refusal_identifies_all_holders` 分别填满组合预算的 6 个名额和 Muse 的 5 个同线名额。全是其他运行的未知请求时，两条路径都误记 `ledger_hard_cap`。本段未知与外段未知或外段在途请求混占时，两条路径都误记 `group`。全是本段未知请求的两个对照原已通过。

`test_shared_lanes_require_a_pre_score_scene_ruling` 给旧筛查器一条合成的 `shared_lanes` 记录，得到 `Missing or unknown admission refusal`，无法进入已有裁定路径。`test_formal_shared_lanes_preserve_leg_for_continuation` 在同样的正式轮记录上得到停单元原因 `shared_lanes`，预期为空。

**修改。** `muse_actor.lane_counts` 同时计数实际占位的请求和其中属于本段的未知请求。`Budget.full_lane_level/reserve` 合并两本账的计数，复查时若已有名额释放就重新准入。`observe_ledger` 在提供方拒绝预留的同一 SQLite 事务内核对占位者。没有本段在途请求时，只有全部占位都是本段未知才记 `group`；有一个属于别的运行就记 `shared_lanes`。本段仍有在途请求时继续等待结算。

`screen.classify/unknown_fault` 将 `shared_lanes` 送入已有裁定流程。测试核对了现场中拒绝文件的 SHA-256、停下时尚无读分标记、有效裁定可以采用，以及晚于读分的裁定会被拒绝。`drive.cell_limit_stop` 对 `shared_lanes` 返回空。正式驱动因此停在当前段保留现场，排查后可显式接下一段。

## 离线验证

| 测试文件 | 通过项数 |
| --- | ---: |
| `test_admission.py` | 32 |
| `test_analysis.py` | 39 |
| `test_barrier.py` | 25 |
| `test_hline.py` | 12 |
| `test_judgment_g.py` | 9 |
| `test_muse_actor.py` | 43 |
| `test_runtime.py` | 34 |
| `test_screen.py` | 75 |
| `test_stage0.py` | 45 |
| `test_trial.py` | 3 |
| **合计** | **317** |

测试使用本目录内的临时账本、合成记录和离线客户端。未打开真实 `results/`、读取密钥、发出模型请求或启动虚拟机及 Docker。未改真实锁、批准或裁定文件，未暂存、未提交。

## 交回 Claude

本轮两项修改均已完成，没有新增待定规则。新生成的记录可按开段时的来源判定。已有记录若只写了旧的 `deadline`，重放沿用原读法，不根据后来的余量重判。
