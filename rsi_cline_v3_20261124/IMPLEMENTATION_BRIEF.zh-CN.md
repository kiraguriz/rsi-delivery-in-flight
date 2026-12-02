# 给 GPT 6.2 Astra 的实现说明：C 线第二批里用 Muse Ember 当检查员的运行包

2026-11-24，Claude 写。这份说明是规格。你觉得哪条不对，照你的判断写，但要在交付报告里逐条说明偏离了什么、为什么。

## 背景和目标

检查员一直是 Claude Haiku 5.5 high，它的账本上限是 $100，现在记到 $87.32，C 线第二批跑完一道题左右就用完。用户 11/24 定了：“Haiku 上限不提，按 $100 以内跑。同时及时准备好切换到 Muse Ember，Haiku 一用完就能接上。”

规则在[第二批的设计](../rsi_cline_design_v2_20261124/DESIGN.zh-CN.md)的“放不进 Haiku 的题：整格改用 Muse Ember 当检查员”一节：一格（一道题的 6 块、四个组）从头到尾用同一个检查员；一道题改用 Muse 之前先用 Muse 重新探查一组；第一次用之前先在 largest-eigenval × low 上试跑两个组。

你要做的：在本目录 `rsi_cline_v3_20261124/` 里写出运行包，让上面这些单元能用 Muse Ember 当检查员跑，分析能把三种单元放在一起算。离线测试通过。**不发起任何真实运行，不发任何联网请求。**

这个包是 [`rsi_cline_v2_20261124`](../rsi_cline_v2_20261124/README.zh-CN.md) 的下一版。做法和 v2 对 v1 一样：把 v2 的代码文件抄进本目录再改，v2 和更早的包磁盘上一个字节不动。**改动越少越好**，Claude 会用 `diff -ru ../rsi_cline_v2_20261124 .` 逐行审。执行者（Luna）和写手这一侧一行不改。

## 硬约束

1. **只在本目录里新建、修改文件。** 别的目录不改，也不留新文件（包括 `__pycache__`，跑 Python 一律带 `-B`）。
2. **不提交、不暂存、不推送。**
3. **不调用模型，不联网，不启动虚拟机或 Docker，不往 `/Volumes/Apple/ResearchRuntime` 写任何东西。** 那里可以只读地看目录结构、账本的表结构和记录、已结束运行的公开记录。不要打开任何评分文件（`SCORE.json`、`RESULT.json`、`grading*/`），不要读任何题的隐藏测试、参考答案。排除清单上的题不读题面。
4. **不读、不打印任何 key 或凭据文件**（`~/.config/research-muse/api-key`、`~/.config/research-cpa/api-key`、Haiku 的 key）。测试用假的客户端和临时账本，不用真 key。
5. 测试只跑离线的，不并行，本包的测试文件分开跑：

   ```bash
   cd /Users/haitianzhu/Projects/Research/10_rsiagent_self_improvement
   env -u CLINE_CELL -u BLINE_CELL -u LADDER_LEG PYTHONDONTWRITEBYTECODE=1 /Volumes/Apple/ResearchRuntime/terminal-bench-v1/venv/bin/python -B -m pytest -q -p no:cacheprovider rsi_cline_v3_20261124/<测试文件>
   ```

## 先读什么

1. 第二批的设计（上面的链接）和 `../rsi_cline_v2_20261124/` 的全部代码、README、交付报告。
2. Muse 的客户端和它的 README：`../muse_platform_v1_20261118/`（`MuseClient`、账本、预留、429 重试、不支持历史压缩、回执里抹掉 key）。
3. 现在的检查员是怎么接上的，一层一层看清楚：
   - 客户端在哪里造出来：`rsi_cline_v2_20261124/runner.py` 的 `create_clients` → `rsi_ladder_v2_20261110` / `rsi_ladder_v1_20261109` 的 `create_clients` → `opus_transfer_hybrid_20261102/transport.py` 的 `ClaudeClient` → `claude_platform_v2`（`client.py`、`backend.py`、`accounting.py`）。
   - 上面叠的几层：`haiku_cache_v1_20261110`（缓存标记）、`haiku_error_resend_v1_20261113`（500/502/503/529 重发）、检查员回复被输出上限切断时原样再发的那一层、`rsi_bline_v2_20261118/haiku_unknown.py` 和 `haiku_unknown_ending_v1_20261113`（没有结果的请求只结束发它的那次尝试）。
   - 检查员的花费、预留、上限在哪些地方被读：各包的 `budget.py`（`LEDGERS['haiku']`、`haiku_left`、`HAIKU_CEILING_USD`、整轮的 `haiku_usd`）、`runner.py` 的 `haiku_room`、开跑检查（`preflight`，含开跑前让检查员答一次的技术自检）、`review.py` / `accounting.py` 里每组的 `haiku_usd`、`selection.py` 的第五条门槛。

## 要交付的东西

### 1. 检查员换成 Muse 的接法（建议放在 `muse.py`）

对用 Muse 的单元，检查员的每一笔请求都走 `MuseClient`（配置 `muse_platform_v1_20261118/muse-ember-1-0.toml`，模型 `muse-ember-1.0`，档位 high），记在 Muse 的账本上。要求：

- **请求内容和现在发给 Haiku 的一样**：系统提示、工具、对话、输出上限都不改。缓存标记那一层：先从 Muse 的 README 和验证记录判断 Muse 认不认同样的标记；认就照发，不认或拿不准就不发标记，在交付报告里写明依据。
- **历史压缩**：Muse 不支持。先数一下以前用到过几次：从 Haiku 账本的回执里数最近几轮（运行名以 `rsi-cline1-`、`rsi-bline2-`、`rsi-bscreen-`、`rsi-ladder-` 开头）有多少笔压缩请求，写进交付报告。用 Muse 时，检查员的对话长到现有逻辑要压缩的地方，就按现有代码里“压缩没做成”的那条已有路径处理（查清那条路径最后怎样结束这次检查、这次尝试之后怎样），不新造一种结束方式；在交付报告里用大白话写清楚这时会发生什么。
- **重发**：
  - 500/502/503/529 的重发**不接**。那是用户只对 Haiku 开的例外。Muse 没有结果的请求照研究底线记未知、不重发、按预留记账，只结束发它的那次尝试（现有 `haiku_unknown` 的做法照搬到 Muse 上）。
  - `MuseClient` 自己对明确的 429 限速的重试保留。
  - 回复被输出上限切断时原样再发（结果是已知的，不是未知）：照现在对 Haiku 的做法接上，次数上限相同。
- **记账和上限**：
  - 用 Muse 的单元里，凡是读检查员花费、预留、余额的地方都读 Muse 的账本。Muse 一笔生成请求的预留比 Haiku 小（约 $0.30–0.35），按 `MuseClient` 实际的预留算，不要写死 Haiku 的 $1.08。
  - Muse 账本的硬上限 $140（配置里已有）。这一轮给 Muse 的上限 `ROUND_CAPS['muse_usd'] = 20.`，和 Haiku 的 $16 分开算；整轮的总花费、请求、token、机器时间上限照旧，Muse 的花费、请求、token 也算进去。
  - 用 Haiku 的单元一点不受影响：它们不在本包运行（见下一节）。
- **开跑检查**：技术自检里让检查员答一次的那一步，在用 Muse 的单元里发给 Muse。检查 key 文件在不在、权限对不对可以做，但不读内容、不打印。
- **记录要诚实**：锁定文件、每一段的 `LEG.json`、公开记录里写明检查员是 `muse-ember-1.0`、档位 high、哪个账本、没有 5xx 重发、压缩怎么处理。字段名里原来带 `haiku` 的，用 Muse 的单元不要把 Muse 的钱记在叫 `haiku_usd` 的字段下：加一个通用的 `checker_usd` 和 `checker` 字段，Haiku 单元的旧字段照旧可读。

### 2. 点和单元（`plan.py`）

- `PREFIX = 'rsi-cline3-'`。`POINTS` 里每个单元带两项：`checker`（`'haiku'` 或 `'muse'`）和 `ran_in`（哪个包跑的）。
- 已有的单元留在表里只供分析用，本包不运行它们（运行入口拒绝）：`c1-low-eig`（v1 跑的，Haiku）、v2 的 9 个探查 `cq-*` 和 9 个正式 `c2-*`（v2 跑的，Haiku）。`run_id` 对它们给出各自包的名字。
- 本包运行的单元（都是 Muse 当检查员），对 v2 的 9 个候选点各有：
  - Muse 探查 `mq-<档位>-<短名>`：和 `cq-*` 一样的一组（带停止工具的 `new_only`，8 次尝试）。
  - Muse 正式 `m2-<档位>-<短名>`：和 `c2-*` 一样的 6 块 2×2，种子用同一个点的正式种子（`2026112400 + 次序`），排法因此相同。
- 两个试跑单元，largest-eigenval × low，各一块一个组，不进任何判断：`mt-low-eig-a`（`new_only`，带停止工具）、`mt-low-eig-c`（`new_only_free`，不带）。
- 档位 none 的登记照 v2 的做法。

### 3. 预算（`budget.py`）

- 整轮上限照 v2，另加 `muse_usd=20.`。`RUN_PREFIXES` 把三个包的前缀都算进去。
- 试跑和 Muse 探查单元的上限：2.5 小时、$10、4,000 个请求、6,000 万 token，Muse $4。Muse 正式单元留零，等 Claude 填。

### 4. 选题和分析

- `selection.py`：加一个办法，对指定的一个 `mq-*` 单元按同样的五条门槛判过没过（检查员花费取 Muse 账本的数），先公开后读分的两步照旧，结果写成只写一次的 `MUSE_PROBE.<单元>.json`。v2 的 `SELECTION.json`（Haiku 探查选出来的次序）是输入，不重写。
- `analyze.py`：正式单元可以来自三处：`c1-low-eig`（v1 的锁和前缀）、`c2-*`（v2 的锁和前缀）、`m2-*`（本包）。每个单元按它自己的包核对锁、运行摘要和账本，检查员花费按它自己的检查员的账本算。同一个点不会既有 `c2-` 又有 `m2-`（两个都传进来就报错）。
  - `formal`、`new_only`、`stop_successes_new`、`final` 的算法和 v2 完全一样，只是新题可以是 `c2-*` 或 `m2-*`。
  - `per_cell` 里每个单元标明 `checker`；另加一项 `checkers`，列出每道题用的检查员。
- 试跑的对照（`trial_compare.py`，只读公开记录和账本，不读分）：对一个 Muse 试跑组，列出：交卷多少次、其中被放行多少、放弃多少、到时限多少、笔记有没有、多少秒就绪、检查员花费、检查员请求数、被输出上限切断的次数、没有结果的请求数；旁边列出 Haiku 在同一道题同一档位、同一种组上的同样的数（`c1-low-eig` 的 A 组和 C 组，按组列出范围和中位数）。读分之后的对照（放行的里面做对多少）由 Claude 另做，这里留一个读首次评分的可选开关，默认不读。

### 5. 测试

- 用假的 Muse 客户端和临时账本，测：Muse 单元里检查员的请求走 Muse、记在 Muse 账本、Haiku 账本一笔不动；5xx 不重发、记未知、只结束那次尝试；429 的重试保留；输出被切断时再发；到了要压缩的地方走“压缩没做成”的路径；预留按 Muse 的数；`muse_usd` 上限和 $140 硬上限生效；锁和 `LEG.json` 里写的是 Muse。
- 运行入口拒绝 `c1-*`、`cq-*`、`c2-*`。
- 分析：合成数据里 `c1-low-eig` + 一个 `c2-*` + 一个 `m2-*` 能一起算；同一个点两种都传时报错；`checkers` 正确。
- v2 的测试改到本包上仍然全部通过。

## 交付

- 代码和测试。
- `README.zh-CN.md`：本包怎么用（试跑、Muse 探查、Muse 正式单元、锁公开记录、读分、对照的命令），和 v2 不同的地方列清楚。
- `DELIVERY_REPORT.zh-CN.md`：做了什么；检查员这条路上每一层（客户端、缓存、压缩、三种重发、未知请求、预留和上限、开跑自检、记账字段）各自怎么处理的，一层一段；以前压缩用到过几次；测试命令和结果；偏离本说明的地方；你拿不准要 Claude 定的地方；真实运行前 Claude 还应该亲手验证哪几件事。

写法要求：中文说明用直白的话，不用黑话；代码注释用英文，和 v2 一致。

## 补充（2026-11-24 19:30，在你开工之后加的，以这一节为准）

上面“重发”一节的第一条改了。用户 11/24 定：“Muse 也照 Haiku 的做法，遇到服务器报错（500/502/503/529）可以重发。”

- 用 Muse 的单元里，检查员的请求收到服务器明确回的 500、502、503、529 时，照 `haiku_error_resend_v1_20261113` 对 Haiku 的做法重发：失败的那一笔记为失败，花费按预留上限记，名额当场释放，最多重发 3 次，逐笔写进这一段的重发记录。
- 没有回应的、504 和别的状态照旧：记未知、不重发、按预留记账，只结束发它的那次尝试。
- 测试相应改：这四种状态重发并计数；504 和没有回应的不重发、记未知。
- 锁定文件和 `LEG.json` 里写明这条重发规则和用户这句话的日期。

如果你交付时已经按“不接”写完了，不用返工：在交付报告里写明，Claude 自己补。
