# 给 GPT 6.2 Astra 的实现说明：C 线（停止工具 × 在途送达）的运行包

2026-11-23，Claude 写。这份说明是规格。你觉得哪条不对，照你的判断写，但要在交付报告里逐条说明偏离了什么、为什么。

## 目标

按[设计](../rsi_cline_design_v1_20261123/DESIGN.zh-CN.md)，在本目录 `rsi_cline_v1_20261123/` 里写出运行包和分析代码，离线测试通过。**不发起任何真实运行。**

这个包是 [B 线正式轮的包](../rsi_bline_v2_20261118/README.zh-CN.md)的下一版：导入它、在本进程里替换要变的部分，磁盘上的旧文件一个字节不动。上一份说明在 `../rsi_bline_v2_20261118/IMPLEMENTATION_BRIEF.zh-CN.md`，写法照它。

## 硬约束

1. **只在本目录里新建、修改文件。** 别的目录不改，也不留新文件（包括 `__pycache__`，跑 Python 一律带 `-B`）。
2. **不提交、不暂存、不推送。** 提交由 Claude 审过之后做。
3. **不调用模型，不启动虚拟机或 Docker，不往 `/Volumes/Apple/ResearchRuntime` 写任何东西。** 那里可以只读地看目录结构、账本的表结构、已结束运行的公开记录。不要打开任何评分文件（`SCORE.json`、`RESULT.json`、`grading*/`），不要读任何题的隐藏测试、参考答案。排除清单（`cleanup_followup_20261103/TASK_EXCLUSIONS.json`）上的题不读题面。
4. 测试只跑离线的，不并行。命令：

   ```bash
   cd /Users/haitianzhu/Projects/Research/10_rsiagent_self_improvement
   env -u CLINE_CELL -u BLINE_CELL -u LADDER_LEG PYTHONDONTWRITEBYTECODE=1 /Volumes/Apple/ResearchRuntime/terminal-bench-v1/venv/bin/python -B -m pytest -q -p no:cacheprovider rsi_cline_v1_20261123/<测试文件>
   ```

   一个进程只能绑定一个包的单元，本包的测试单独跑。
5. 不读 API key，不打印任何凭据文件。

## 先读什么

1. [设计](../rsi_cline_design_v1_20261123/DESIGN.zh-CN.md)。
2. `rsi_bline_v2_20261118` 整个包：`plan.py`、`modes.py`、`protocol.py`、`budget.py`、`runner.py`、`launch.py`、`drive.py`、`review.py`、`accounting.py`、`analyze.py`、`judgment.py`、`haiku_unknown.py`、两个测试文件。本包绝大部分是它的改写。
3. 停止工具在哪里装上去：`rsi_ours_v1_20261109/sending.py`（`Luna.generate`、`refusal`）、`rsi_ours_v1_20261109/protocol.py`（`own`、`ATTEMPT`、`WRITER`、`STOP_REFUSAL_*`）、`rsi_original_v1_20261109/routing.py`（不带停止工具的那条路）、`opus_hard_screen_v7_20261104/cpa_refusal.py`（`FrozenLuna`、`ActorStop`、`actor_turn`）。
4. 题表：`rsi_bline_v1_20261114/tasks.py`。
5. 检查员克隆容器清临时目录的那一步：`rsi_share_v33/tb2.py` 的 `CLEAN_TMP` 和 `_run_isolated`。

## 要交付的东西

### 1. 点、单元和排程（`plan.py`）

三种单元，档位都是 `low`：

| 种类 | 单元名 | 一块跑什么 | 块数 |
|---|---|---|---|
| 探查 | `cp-low-<短名>` | 一个 `new_only` 组（带停止工具） | 1 |
| 试跑 | `ct-low-eig` | 一个 `new_only_free` 组（不带停止工具） | 1 |
| 正式 | `c1-low-<短名>` | 四个组：`new_only`、`on_finish`、`new_only_free`、`on_finish_free` | 6 |

- 运行名 `rsi-cline1-<单元名去掉前缀连字符后的部分><段号>`（照 B 线的写法取一个不会和旧运行撞名的规则），现场根目录 `/Volumes/Apple/ResearchRuntime/cline-v1`。
- 题：

| 题 | 短名 | 题目文件夹（在 `/Volumes/Apple/ResearchRuntime/terminal-bench-v1` 下） | 探查次序 |
|---|---|---|---|
| largest-eigenval | eig | 题表里已有 | 不探查，直接有正式单元和试跑单元 |
| regex-log | relog | `real-pilot01/tasks/regex-log` | 1 |
| kv-store-grpc | kvgrpc | `continuous-memory-v1/tasks/kv-store-grpc` | 2 |
| query-optimize | qopt | `continuous-memory-v1/tasks/query-optimize` | 3 |
| sqlite-with-gcov | gcov | `continuous-memory-v1/tasks/sqlite-with-gcov` | 4 |
| modernize-scientific-stack | modsci | `continuous-memory-v1/tasks/modernize-scientific-stack` | 5 |
| fix-git | fixgit | `continuous-memory-v1/tasks/fix-git` | 6 |
| chess-best-move | chess | 还没取到本机 | 7 |
| constraints-scheduling | constr | 还没取 | 8 |
| gcode-to-text | gcode | 还没取 | 9 |
| headless-terminal | hterm | 还没取 | 10 |
| large-scale-text-editing | lste | 还没取 | 11 |
| write-compressor | wcomp | 还没取 | 12 |

  - 新题用 `tasks.TASKS.setdefault(...)` 在本进程里登记（B 线第 2 版对 build-pmars 就是这么做的）。第 7–12 个的文件夹先留空，包要做到：文件夹没填的单元一绑定就报清楚的错；Claude 取到文件后只填一个路径就能用。
  - 每道题用题目自己的时限（`task.toml` 里的 agent 时限）。
  - 每个新题都要有探查单元和正式单元两个名字；哪些正式单元真跑，等探查的选题结果。
- **正式单元每块的先后**（A=`new_only`，B=`on_finish`，C=`new_only_free`，D=`on_finish_free`），固定用这 6 种，每个单元按种子把它们均匀随机地分给 6 个块号，写进锁定文件：

  ```
  A B D C
  B C A D
  C D B A
  D A C B
  B A C D
  D C A B
  ```

  测试要查：每个组在四个位置上都出现过；A 在 B 前、后各 3 次；C 在 D 前、后各 3 次；同种子同排程，不同单元排程不同。

### 2. 两个不带停止工具的组（`modes.py` 和发请求的那一层）

- 新方式 `new_only_free`（短名 `nx`）和 `on_finish_free`（短名 `fx`）。排法、补位、写手、来源规则、笔记检查、送达和核对分别和 `new_only`、`on_finish` 完全一样。
- **唯一的差别**：这两种组里的执行者请求不带停止工具。执行者不能自己放弃，一次尝试只在检查员放行交卷、或撞上单次尝试已有的保险上限时结束。没有“拒绝停止”这回事，`STOP_REFUSALS.jsonl` 里不该出现它们的位置。
- 要求请求体和带停止工具的组相比，**只少停止工具的定义**，其余完全一样：档位、系统提示、恢复提示（`recovery_note`）、缓存键、写手用 high、送达的笔记措辞和放法。原版那条路如果还带了别的差别（提示、档位、上限），不要把那些差别带进来。在交付报告里写明你核对了哪些字段。
- 认短名的地方都要补上 `nx`、`fx`：尝试名和写手名的模式、公开记录的位置名模式、分析里的短名表、送达核对。
- 测试：在假环境里各跑一个组，查 (a) `nx`、`fx` 的执行者请求没有停止工具，`nw`、`of` 的有；(b) 四种组的写手请求都是 high；(c) `nx` 的送达和 `nw` 一样（只有笔记就绪后才开始的尝试、在第一个请求拿到），`fx` 和 `of` 一样；(d) 假执行者在 `nx` 里“想放弃”时没有可调的工具。

### 3. 单元设定、运行器、驱动、预算（`protocol.py`、`runner.py`、`launch.py`、`drive.py`、`budget.py`、`write_lock.py`）

- 照 B 线第 2 版接到同一个运行器上，各项修复照旧（Luna、Haiku 的重发层，检查员未知请求只结束那次尝试，`FAILURE_TRACE.txt`，每个单元单列检查员上限等）。环境变量用 `CLINE_CELL`。
- 配对：`free = (on_finish_free, new_only_free)`，`stop = (on_finish, new_only)`。一对里两组都干净就成立。探查和试跑单元没有对。
- 一块的最坏用时：正式单元按四个组算，`nx`/`fx` 组里每次尝试都可能做满时限。
- 预算：
  - 整轮上限（探查、试跑、正式合计，只数 `rsi-cline1-` 开头的运行）：60 小时、$45、7 万个请求、15 亿 token，其中检查员 Haiku $16。Haiku 账本的硬上限 $99.00。
  - 探查和试跑单元的上限现在就定：时钟 2.5 小时，$10，其中检查员 $8（四个检查员同时在途光预留就占 $4.32，上次定 $4 坏过一块），4,000 个请求，6,000 万 token。
  - 正式单元的上限和时钟放明确标注的占位值（零），Claude 在探查结束后填。占位值是零的单元，开跑检查要拒绝。
- 驱动和 B 线一样：按给定次序一个单元接一个单元跑，可以指定段号接着跑，哪一段没干净结束就停、保留现场。

### 4. 多存一份记录：检查员清临时目录失败时的错误输出

上一轮坏过一块：`rsi_share_v33/tb2.py` 的 `_run_isolated` 里，`CLEAN_TMP` 那一步返回非零就抛 `InfrastructureFailure('Private verifier temporary cleanup failed')`，输出没存，原因不明。

- 在本进程里包一层：这一步返回非零时，把退出码、标准输出、标准错误（各截到 4,000 字符）、时间、位置写进这一段目录里的 `CLEAN_TMP_FAILURES.jsonl`，然后照旧抛同一个异常。
- 不重试，不改任何判断，成功时什么都不写。输出里不应有题的隐藏内容（那是克隆容器的 `/tmp`），照样只截断保存、不打印。
- 测试：假克隆返回非零时文件里有这一条，异常照旧；返回零时没有文件。

### 5. 公开记录（`review.py`）

B 线第 2 版已有的全部内容，另加（都不涉及评分）：

- 每个尝试：是哪种组、带不带停止工具、被拒绝停止的次数（没有就是 0）、怎么结束的（交卷、放弃、撞时限、其他）。
- 每组：笔记就绪那一刻还在跑的同伴名单，以及其中每个人后来怎么结束、从笔记就绪到结束用了多久、有没有收到笔记。
- 每组的检查员花费和总花费（账本，按组归类；探查的第 5 条要用）。

### 6. 选题（`select.py` 或并进 `analyze.py`）

输入：各探查单元锁定的公开记录、账本、首次评分。两步，和以前一样先公开后读分：

- `--public`：只用公开记录和账本，列每个候选的第 1（“干净跑完”的部分）、2、3、5 条。
- 读分后：补第 1 条里“8 次都有首次评分”和第 4 条，写一次 `SELECTION.json`。

五条（全部满足才过关）：

1. 这一组干净跑完，8 次尝试都有首次评分。
2. 写手交出了通过检查的笔记。
3. 没带笔记就开始的尝试里，至少 2 次以“放弃”结束。
4. 来源那次尝试的首次评分是对的。
5. 这一组的检查员花费不超过 $0.25。

选法：按探查次序取前 3 个过关的新题；largest-eigenval × low 不经探查、固定在内，标 `used_before`。`SELECTION.json` 里每个候选都列出每一条的数和过没过，没探查的候选标“没探查”。连 largest-eigenval 在内不到 2 道题时写明“不开正式轮”。

### 7. 分析（`analyze.py`、`judgment.py`）

输入、先公开后读分、只写一次 `ANALYSIS.json`、一组算不算数的规矩，都照 B 线第 2 版。做对数只用第一次评分，另列两次评分的一致情况。

**第一步，主判断：`on_finish_free` 对 `new_only_free`。**

- 三项：用时、组内做对数、token（两份口径，取较大的 p）。统计量、题内平均再对题平均、单侧精确随机化检验（各题内保持“哪几块在途送达先跑”的个数不变地重排）、Holm（三项，α = 0.05）、效应量和 95% 区间（按题对块重抽 10,000 次，固定种子），都照 B 线第 2 版的主判断。
- 门槛：至少 2 道题各有 5 对，否则读作“不完整”。

**第二步，条件判断：差别之差。**

- 只用 A、B、C、D 四组都算数的块。每块算 `I = 好处(D 对 C) − 好处(B 对 A)`：用时用 `log(C/D) − log(A/B)`，做对用 `(D−C) − (B−A)`。
- 检验：块内正负号翻转的精确检验（原假设下 `I` 关于零对称），题内平均再对题平均，单侧（`I > 0`）。用时、做对两项 Holm。效应量和区间照上面。
- 门槛：至少 2 道题各有 5 块。
- 在输出里写明这一步的检验假定对称，和第一步的随机化检验不是同一种。

**`on_finish` 对 `new_only`（带停止工具）只报不判**：三项的效应量和区间；并标出是否落在事先说好的范围内（用时比的区间在 0.85–1.15 之内，做对差的区间在正负 1 次之内）。

**读法**：照设计里“读完分后怎么写”的四行表，输出里给出对应的那一行文字。只有 2 道题时加一句“在这两道题上”。

**次要的（只报）**：

- 笔记就绪那一刻还在跑的同伴，四种组各自：人数、交卷／放弃／撞时限各几个、做对几个、到结束的中位用时、实际收到笔记的几个。
- 停止工具本身：`new_only` 对 `new_only_free`、`on_finish` 对 `on_finish_free` 的用时比、做对差、token 比，带区间。
- 全部已开始位置的表（每个单元、每种组）：计划、已开始、做对、已知失败、未知、没开始，请求数、token、花费。
- 每道题分开的结果；去掉 largest-eigenval 的结果；按第二次评分重算的结果。
- 未知结局的敏感性，照 B 线第 2 版的两种填法。
- 到笔记就绪为止的用时和 token（C 和 D、A 和 B 按设计应当各自一样，当核对项）。

### 8. 离线测试（可以分几个文件）

除了上面各节点名的，还要有：

- 三种单元各自绑定、写锁、开跑检查在假环境里走通；占位预算的正式单元被拒绝；文件夹没填的单元报错清楚。
- 一块按封存的次序跑完四个组；“完整”“成对”算对；某一组坏了时另一对照样成立。
- 选题：造几组假记录，五条逐条能挡住；次序和“取前 3 个”对；不到 2 道题时的输出。
- 两步判断：造已知答案的假数据（全部同向、全部反向、只在不带停止工具时有差别、两处差别一样大、缺块、只有一道题），p 值、门槛和读法都对。
- 账本归类照 B 线第 2 版的测试（Haiku 重发、504）。

### 9. 说明（`README.zh-CN.md`）

用简单的中文，短句，先说这是什么、怎么跑（探查 → 选题 → 试跑 → 正式 → 锁公开记录 → 读分），再列文件。

## 交付报告

写到本目录的 `DELIVERY_REPORT.zh-CN.md`，短一点：改了哪些文件；测试命令和结果；和这份说明不一样的地方及理由；你发现的、这份说明没想到的问题；第 2 节要求的“请求体只少停止工具”的核对结果。

## 不用你做的

批准文件、锁定文件的提交、发起运行、取第 7–12 道题的文件、AGENTS.md 和当前进度的记录。
