# 实现说明的补充 1：Claude 审代码后要改的四处

2026-11-29，Claude 写给 Astra。设计 [DESIGN.zh-CN.md](../rsi_gline_design_v1_20261129/DESIGN.zh-CN.md) 的“故障”一节和第 0 步的 valgrind 一条已经改过，先读改后的原文。其余照旧，只在本目录里写文件。

## 1. 坏组的原因改回照 F 线（最要紧）

**现在的问题**：`evidence.reasons` 在 F 线的五种结构原因之外，又加了四种：

- `task_faults`（包括任务容器 `memory.events` 的 `max` 计数，也就是碰到自己的内存上限）；
- `unknown writer request`；
- `unknown attempt request`；
- `attempt reached task time limit`（`actor_status == 'safety_ceiling'`）。

**后果**：在 F 线里，`safety_ceiling` 就是正常的“做到时限”（`review.ending` 把它映射成 `limit`）。照现在的写法：

- 筛查里，只要有一次做到时限，这一组就成了 `task` 坏组，这个点直接没入选、也不进第二遍；
- 正式轮里，这样的组都算坏组，单元会因为坏组太多被去掉。

这是 Claude 设计初稿写错了，你照原文做的，设计已更正。

**要改成**：

- `evidence.reasons` 恢复成 F 线的样子，只有结构原因：
  - `missing GROUP.json`；
  - `missing public attempt locks or end times`；
  - `missing or failed delivery audit`；
  - 分法、落板对不上的两条（筛查组对应 `HOLD`）。
- 这四种都**不是**坏组的原因：做到时限、单次请求未知（写手的或尝试的）、任务容器碰到自己的内存上限、任务容器 OOM 但这一段照常跑完。
  - `task_faults` 照样收集、写进公开记录，只作描述，并作为下面第 2 点的证据。
  - 请求未知的位置没有分：筛查里因此过不了门槛 1（现有的“8 个位置都有两次评分”已经管住）；正式里走最坏填法，和 F 线一样。
- 正式轮的坏组数（`analyze` 里单元超过 3 个坏组被去掉）只数这些结构原因造成的坏组，再加因撞上单元上限没开始的组。

## 2. `screen.classify` 的次序

`classify` 只在组**已经坏了**（结构原因非空），或者这一段有 `failure`、`abandoned`、`infrastructure_faults` 时才往下判；不然就是 `clean`。往下判时，以**把这一段停下的那一件事**为准，次序是：

1. **段开头的评分自检**：`preflight_fault` 是假阳性或可重试，照现在的写法处理。
2. **基础设施**：进程级的外部证据（`infrastructure_faults` 非空，或进程 `failure` 里有设计列的五种基础设施标记）→ `infra`。
3. **题自己**：进程级的证据显示这一段是被这道题停下的 → `task`。
   - 一种是内存看守的硬停（`pressure`），并且停的对象是这个组自己的任务容器；
   - 一种是 `abandoned_reason`、`failure` 里有任务容器被杀或外部下载失败。
4. **尝试级的 `task_faults`**（容器 OOM、碰到内存上限）：只在前三步都没有结论、而这一段确实停下了时才用 → `task`。
5. **别的** → `unknown`：驱动停下、保留现场。

“单次请求未知”不能单凭自己把一组判成 `task`。只有在这一段确实因此停下、又没有基础设施证据时，才归 `task`。

**测试**：

- 一个干净的组里有 3 次做到时限、1 次尝试请求未知、2 个任务容器碰到内存上限：
  - `classify` 是 `clean`；
  - 门槛 1 因为那个未知的位置没有分而不过；
  - 第二遍分类是 `stop`。
- 同样的组但没有未知的位置：门槛 1 过。
- 虚拟机重启停下的一段，里面还有一个任务容器碰到内存上限：`infra`。
- 内存看守因为这个组的任务容器硬停：`task`。
- 正式单元里有 5 个组各有做到时限的尝试：坏组数是 0，单元照常纳入。
- 把现在钉住“做到时限 → task”的那条测试改掉。

## 3. valgrind 不在镜像里不算不过

设计已改成：

- 镜像里没有 valgrind（`valgrind --version` 退出码 127）：记 `not_in_image`，**不算不过**。
- 有的话再跑 `valgrind /bin/true`，退出码不是 0 才 `fail`。

`stage0.lock()` 里的规则常量同步改（`valgrind_missing='not_in_image, not a failure'`），测试同步改。

## 4. 两处运行上的

- **筛查组的 Haiku 看守降到每组 $5**：门槛 $0.40，加 4 笔同时预留 $4.32。现在是 $14，一个出毛病的组就能用掉整个筛查的 Haiku 额度。筛查整体的 Haiku 上限 $14 不变。
- **正式单元的续段**：照 F 线，加一个入口 `drive <单元>:<段号>`。
  - 一段没有干净结束时，`drive` 停下；Claude 查明原因、按规则做最小修复后，用这个入口从下一段接着跑。
  - 规则照 F 线：前面的段必须已经收好（有 `TERMINAL.json`、清理通过）；段开头评分自检的重开每个单元最多 2 次；不能跳号。
  - 加测试。

## 交付

- 改完跑全部离线测试，都要过。
- `DELIVERY_REPORT.zh-CN.md` 末尾加一节“补充 1”，写明改了什么、新加的测试、测试结果。
- 其余约束照旧：
  - 不联网，不读 key，不运行 colima、docker，不发模型请求；
  - 不打开真实评分，不读测试和参考解；
  - 不提交，不生成锁和批准文件。
