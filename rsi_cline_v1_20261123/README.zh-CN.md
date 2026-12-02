# C 线运行包

同一道题练 8 次，最多 4 人同时做，空一个位置补一个。正式单元固定 6 块，每块跑下面四组。试验要回答的是，执行者能否自己放弃，会不会改变把笔记送给在途同伴的效果。

| 组 | 执行者可调用 stop | 笔记送达时机 |
|---|---|---|
| A · `new_only` · nw | 可以 | 只给笔记就绪后开工的人，第一次请求送达 |
| B · `on_finish` · of | 可以 | 也给仍在做的人，下一次请求送达 |
| C · `new_only_free` · nx | 无此工具 | 同 A |
| D · `on_finish_free` · fx | 无此工具 | 同 B |

## 从探查到读分

从研究目录 `10_rsiagent_self_improvement` 执行以下命令。把 `results` 设为本轮结果目录的绝对路径。每个单元的写锁、检查、执行和公开审查各用独立进程。

```bash
PY=/Volumes/Apple/ResearchRuntime/terminal-bench-v1/venv/bin/python
PKG=rsi_cline_v1_20261123
```

1. **探查。** 按 `plan.PROBES` 的次序，每题跑一个带停止工具的 A 组。第一个单元是 `cp-low-relog`。先写单元锁，审过代码、锁和对应批准文件并完成冻结后再检查、启动。每个单元结束就锁公开记录，把审核意见传给 `--comment`。

   ```bash
   cell=cp-low-relog
   CLINE_CELL="$cell" "$PY" -B -m "$PKG.write_lock"
   CLINE_CELL="$cell" "$PY" -B -m "$PKG.runner" --check
   "$PY" -B -m "$PKG.drive" "$cell"
   CLINE_CELL="$cell" "$PY" -B -m "$PKG.review" --lock --out "$results/$cell" --comment "$review_comment"
   ```

2. **选题。** 每次传入截至当时的全部探查记录。先看公开指标，再用首次评分判断来源是否做对、8 人是否都有分。`--progress` 用来决定是否继续探查。凑足 3 个过关新题或用尽候选时，用 `--out` 发布一次最终表。largest-eigenval 固定入选并标为以前用过。总数不足两道，结束本轮。第 7–12 个候选在需要时才取得文件，在 `plan.CANDIDATES` 填对应路径。

   ```bash
   "$PY" -B -m "$PKG.selection" --public "$results"/cp-low-*
   "$PY" -B -m "$PKG.selection" --progress "$results"/cp-low-*
   "$PY" -B -m "$PKG.selection" --out "$results" "$results"/cp-low-*
   ```

3. **试跑。** 给 `ct-low-eig` 按第 1 步写锁、检查、执行和锁公开记录。它只跑一个 C 组。从公开记录的 `groups` 取用时、总花费和检查员花费。
4. **正式轮。** 用探查和试跑的实测成本按入选次序估算。设计给可安排的检查员花费约 $11.50，含已经花掉的部分。为最终要跑的单元在 `budget.py` 填总预算、请求数、token、时钟和检查员上限，再逐个写锁、冻结并检查。余额为零时开跑检查会拒绝。把实际单元名依次传给驱动，例如 `"$PY" -B -m "$PKG.drive" c1-low-eig c1-low-relog`。驱动遇到未干净结束的段会停。核实现场并处理故障后，可用 `单元名:段号` 接续。已经开始过的块计入上限。
5. **锁公开记录，再读分。** 对每个正式单元执行第 1 步的 `review --lock`。分析先校验单元锁、运行摘要和组的实际先后，再核对账本。`--public` 可单独查看这些数。最后一条命令读取两次原生评分，写一次 `ANALYSIS.json`。

   ```bash
   "$PY" -B -m "$PKG.analyze" --public --selection "$results/SELECTION.json" "$results"/c1-low-*
   "$PY" -B -m "$PKG.analyze" --out "$results" --selection "$results/SELECTION.json" "$results"/c1-low-*
   ```

现场根目录为 `/Volumes/Apple/ResearchRuntime/cline-v1`。整轮上限为 60 小时、$45、70,000 个请求、15 亿 token，其中 Haiku $16，Haiku 全账本上限 $99。探查和试跑的每个单元限 2.5 小时，含 30 分钟收尾，限 $10、4,000 个请求、6,000 万 token，其中 Haiku $8。预检会检查本段剩余额度是否仍放得进整轮余额。费用包含失败请求的预留；Luna 的现金价未知。

## 怎么看分析

- `formal.primary` 比较 D 与 C。用时和 token 报 D/C，做对数报 D−C。题内保持先后个数的精确置换检验，三项做 Holm 校正，token 的两种口径取较大 p。主判断至少需要两题各 5 对。
- `formal.interaction` 只取四组齐全的块。用时报 log(C/D)−log(A/B)，做对报 (D−C)−(B−A)。精确符号翻转需要块内差值在零附近对称。两项做 Holm 校正，至少需要两题各 5 块。两步都给各题相同权重，95% 区间按题重抽配对块 10,000 次。
- `formal.stop` 单列 B 对 A。区间分为完全在预设范围内、部分重叠、完全在外和无法计算。`formal.text` 给出预定读法。`tools`、`peers`、`all_positions` 和 `public.before_note` 分别给出停止工具比较、在途同伴去向、全部位置和笔记就绪前成本。
- `per_cell`、`excluding_eig`、`second_grade` 和 `eig_second_grade` 给出分题、去掉旧题和第二次评分的重算。`grade_agreement` 列出两次都有分的人数和不一致的位置。`sensitivity` 按两种方向填补未知请求造成的缺分。首次评分决定主结果。
- 运行记录的 `safety_ceiling` 统一列为 `limit`。框架的墙钟和轮数保险都可能产生这个值。保留原始 `actor_status` 供复核。无法判定送达或结束时间的位置保留未知值。

## 开跑后的改动

- **11/23 取了第 7–12 个候选。** 前 6 个候选没有一个满足公开的门槛，按设计接着探查后 6 个。`fetch.py` 从 `laude-institute/terminal-bench-2` 的固定版本（和 11/05 取题用的同一个）取这 6 道题的题面、环境和测试，不取参考答案，不显示内容；`plan.CANDIDATES` 第三列填上了文件夹。六道题都是 1 CPU、2G，时限 900 或 1,200 秒。次序、门槛、预算都没动。原来那项“没填文件夹就拒绝”的测试改成在测试里临时清掉一个文件夹来验。

- **11/23 第 7 个候选的第 1 段没开始就停了，补了拉镜像这一步。** 07:29 发起后 6 个探查，chess-best-move 的第 1 段在开跑前的环境检查里停下：虚拟机里没有这道题的 Docker 镜像（`No such image`）。前 6 个候选的镜像是以前的筛查拉过的，后 6 个是新取的题，运行包只检查镜像在不在、不拉取，这一步是 Claude 漏的。那一段没有开始任何一块、没有发任何模型请求、没有花费，照报。`images.py` 在拿着共用锁的情况下按运行包同样的办法起停虚拟机，把 6 个镜像拉进去（`linux/amd64`），只记镜像 id 和大小（`IMAGE_PULL.json`）；镜像里有没有测试、参考答案，仍由每一段开跑前的环境检查来查。之后从 chess-best-move 的第 2 段接着跑，一个单元仍然只跑一块。

- **11/24 只跑 largest-eigenval × low 这一个正式单元。** 12 个候选没有一个入选（[选题结果](../rsi_cline_probe_result_v1_20261123/SELECTION.json)，[总结](../rsi_cline_probe_result_v1_20261123/SUMMARY.zh-CN.md)），按规则正式轮不开。Claude 把结果告诉用户并问“要不要只在 largest-eigenval × low 这一道题上把 2×2 跑完（6 块、24 个组，约 7–8 小时，检查员约 $3.5，结果只作描述）？”，用户选了“跑这 6 块”。这是对“只有 1 道就不开”的偏离，照实记在这里：
  - 运行的规则不改。`c1-low-eig` 照固定的 6 块、封存好的排法跑，坏块照报不补。
  - 判断的规则不改。主判断和条件判断都要 2 道题各 5 对，所以这一个单元的读法固定是“配对不足，判断不完整”；效应量、区间、p 值、同伴去向表照算，只作描述，写明“只在这一道题上”。分析时不传 `--selection`（选题结果没有开正式轮，传了会被拒绝）。
  - `budget.py` 填了这个单元的上限：$22、30,000 个请求、6 亿 token、检查员 $12、时钟 22.5 小时（6 块 × 每块最坏 3.67 小时，加 30 分钟收尾）。依据是试跑那一组的实测（606 个请求、1,150 万 token、$0.296，其中检查员 $0.158）乘 24 组再翻倍，加上在途请求的预留。预计实际约 7–8 小时、约 $7，其中检查员约 $3.8；上限只为防失控。
  - 测试改了一处：原来验“正式单元没填上限就拒绝”，现在先核对填好的数，再在测试里临时清零来验拒绝。离线测试仍是 13 + 19 项通过。

- **11/24 `c1-low-eig` 第 1 段在第 1 块停下，补了“读账本遇到忙时多等一会儿”。** 01:47 发起，02:13 停，报错“database is locked”。第 1 块的先后是 B、A、C、D：B 组完整跑完；A 组第 1 次尝试做完后，读账本的一步遇到账本忙，等满 5 秒就放弃，这次尝试没评分，同组其余 7 次照常跑完并评了分；C、D 两组没开始。没有发出去后没结果的请求。这一段 24 分钟、$0.27（检查员 $0.11）。
  - **第 1 块照报，不补、不重跑。** 它不给任何比较提供配对，全部 16 个已开始的位置进总表。还剩第 2–6 块，D 对 C 最多 5 对。
  - 原因和改动见 [ledger_read_wait_v1_20261124](../ledger_read_wait_v1_20261124/README.zh-CN.md)：没有自己指定等待时间的 sqlite 连接，等锁从 5 秒改成 60 秒（写账本的连接本来就等 30 秒）。不重试、不动账本、不改尝试所处的条件。`c1-low-eig` 从第 2 段起用，登记在 `runner.py` 的修复表里。
  - 改动是在没有读过这个单元任何分数的情况下做的。

## 文件

| 文件 | 用处 |
|---|---|
| `plan.py`、`protocol.py`、`__init__.py`、`write_lock.py` | 题表、单元绑定、固定排程、冻结 |
| `modes.py`、`cleanup.py` | 请求工具、调度、送达核对、清理失败记录 |
| `budget.py`、`runner.py`、`launch.py`、`drive.py` | 预算、开跑检查、启动、串行接续 |
| `review.py`、`accounting.py`、`selection.py` | 锁公开记录、逐组记账、五条选题门槛 |
| `analyze.py`、`judgment.py` | 首次评分、两步判断、分题和敏感性分析 |
| `test_runtime.py`、`test_analysis.py` | 离线测试，命令及结果见交付报告 |
| `fetch.py`、`TASK_FETCH.json` | 取第 7–12 个候选的题目文件（固定版本，逐个文件核对，不取参考答案）和取到的记录 |
| `images.py`、`IMAGE_PULL.json` | 把新取的 6 道题的镜像拉进虚拟机和拉到的记录 |

[实验设计](../rsi_cline_design_v1_20261123/DESIGN.zh-CN.md) · [交付报告](DELIVERY_REPORT.zh-CN.md)
