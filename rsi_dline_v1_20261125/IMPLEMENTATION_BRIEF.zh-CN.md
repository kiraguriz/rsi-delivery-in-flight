# 实现说明：D 线的运行包（rsi_dline_v1_20261125）

2026-11-25 夜，Claude 写给 Astra。只在本目录里写文件。

## 背景

要在四个题目点上做同一个比较：带停止工具时，在途送达（B，`on_finish`）对只给新开始的（A，`new_only`），只判组内做对数。设计在 [../rsi_dline_design_v1_20261125/DESIGN.zh-CN.md](../rsi_dline_design_v1_20261125/DESIGN.zh-CN.md)，先读它，规则以它为准。

手上有审过、跑过的包，本包在它们上面改：

- `../rsi_cline_v4_20261124`：C 线正式格 `c4-medium-lste` 用的包（检查员 Haiku，写手检查 `writer_concrete_v3_20261124`，`ledger_read_wait_v1_20261124`）。它一块四个组（A、B、C、D）。本包只要其中的 A、B 两组，做法一个字不改。
- `../rsi_cline_v2_20261124`：有执行者档位 `none` 的处理（`EFFORT_NONE` 那条修复记录和 `protocol.NEW_EFFORT`）。本包的 kv-store-grpc 那个点要用。
- `../rsi_checker_compare_v1_20261125`：最近一次跑过的包，`drive.py` 里“组里有一次未知不算没跑干净”的判断照它。
- 判断用的统计在 `../rsi_bline_v2_20261118/judgment.py`（`Pair`、`metric`、`strata`、`bootstrap`、精确配对随机化检验）和 `rsi_cline_v4_20261124/judgment.py` 的 `stop_successes_new`，尽量直接用。

## 要的东西

### 1. plan.py

- `PREFIX = 'rsi-dline1-'`。只有两种组：`NEW = 'new_only'`（A，短名 `nw`）、`FINISH = 'on_finish'`（B，短名 `of`）。不带停止工具的两种组、探查、选题、Muse 本包都不要。
- 四个单元（一个单元一个题目点，一个进程）：

  | 单元 | 题 | 执行者档位 | 题目目录（相对 `tasks.BASE`） | 块数 | 类别 `kind` | 种子 |
  |---|---|---|---|---:|---|---:|
  | `d1-none-kvgrpc` | kv-store-grpc | none | `continuous-memory-v1/tasks/kv-store-grpc` | 8 | `unused` | 2026112601 |
  | `d1-low-chess` | chess-best-move | low | `cline-v1-tasks/chess-best-move` | 8 | `unused` | 2026112602 |
  | `d1-low-eig` | largest-eigenval | low | `tb2-screen15-preparation/tasks/largest-eigenval` | 6 | `seen` | 2026112603 |
  | `d1-medium-lste` | large-scale-text-editing | medium | `cline-v1-tasks/large-scale-text-editing` | 6 | `seen` | 2026112604 |

- `schedule(cell)`：每块两个组。一半的块是 `(NEW, FINISH)`，一半是 `(FINISH, NEW)`；先排成“前一半 AB、后一半 BA”的列表，再用 `random.Random(seed).shuffle` 打乱一次。四个单元的结果在测试里钉住。
- `DRIVE_ORDER = ('d1-none-kvgrpc', 'd1-low-chess', 'd1-low-eig', 'd1-medium-lste')`。
- 旧包的单元名在本包的各个入口一律拒绝。题目照旧先过共用排除清单；只读 `task.toml` 和 `instruction.md`，不读测试和参考解。

### 2. 运行（runner.py、protocol.py 等）

- 一个组怎么跑、四个并发、空位即补、时限、停止工具的规则（不到一半时限不许放弃、最多拒绝 5 次）、写手（Luna high）、来源规则、笔记检查 v3、笔记怎么送、Luna 和 Haiku 的重发规则、未知请求的处理、缓存、清理、虚拟机起停和共用锁、开跑前的评分自检：全部照 `rsi_cline_v4_20261124` 的 A、B 两组，**不改**。
- `d1-none-kvgrpc` 的执行者档位是 `none`：照 `rsi_cline_v2_20261124` 的做法（只在这个单元的进程里让 `none` 成为合法档位，带上那条修复记录）。
- 四个单元都带 `writer_concrete_v3` 的修复记录和 `ledger_read_wait_v1_20261124`。
- 锁文件 `LOCK.<单元>.json`（schema 名 `rsi-dline/1-lock`）里除旧包已有的内容外，写明：`kind`、块数、每块的先后、整轮次序、判断规则（见第 5 节）、设计里“事先的预测”三条（原文照抄成字符串）。
- 每块最坏用时照旧包的算法，按两个组算：`2 * (2 * (agent_seconds + 600) + 300)`。

### 3. 新的 Haiku 配置（重要）

- 现在的配置 `../opus_live_round_v1_20261109/haiku-5-5.toml` 里 `ceiling_usd = 100.0`，旧包里另有 `HAIKU_CEILING_USD = 99.`。**这两处都不许改。**
- 本包目录里放一份新的 `haiku-5-5.toml`：从旧文件原样复制，只把 `[budget]` 的 `ceiling_usd` 改成 `200.0`，别的一个字不动（账本文件还是同一个）。测试里核对：新旧两份除了这一个值之外完全相同。
- 本包进程里的 Haiku 客户端、账本的预留和上限检查都用这份新配置。先读清楚旧包是怎么把配置交给客户端的（`opus_live_round_v1_20261109`、`haiku_cache_v1_20261110`、`rsi_cline_v4_20261124/runner.py`、`accounting.py` 等），在本包里做进程内的覆盖，不改任何别的包的文件。
- 本包自己的账本硬上限 `HAIKU_CEILING_USD = 115.`（含在途预留，检查办法照 v4 的 `runner.py`）。也就是说：真正管住这一轮的是 $115，配置里的 $200 只是不再卡在 $100。
- 测试：用临时账本，已用 $99.5 时再预留一笔 $1.08，旧配置会拒绝、新配置放行；已用加预留超过 $115 时本包拒绝启动或拒绝预留。

### 4. budget.py

- 每个单元的上限（时钟 = 块数 × 每块最坏用时 ＋ 30 分钟收尾，按第 2 节的算法算出来，不手写）：

  | 单元 | 花费 | 请求数 | token | 检查员（Haiku）看守 |
  |---|---:|---:|---:|---:|
  | `d1-none-kvgrpc` | $8 | 20,000 | 3 亿 | $6 |
  | `d1-low-chess` | $16 | 30,000 | 5 亿 | $12 |
  | `d1-low-eig` | $10 | 20,000 | 3 亿 | $7 |
  | `d1-medium-lste` | $10 | 20,000 | 3 亿 | $7 |

- 整轮上限：36 小时、$40、80,000 笔请求、12 亿 token、Haiku $18。整轮已用量只数前缀 `rsi-dline1-`（Luna、Haiku 两本账，只读方式打开；运行时间从现场目录汇总），做法照 v4 的 `round_use`。
- 运行现场的根目录新建一个：`/Volumes/Apple/ResearchRuntime/dline-v1`。

### 5. 判断（analyze.py、judgment.py）

- `python -m rsi_dline_v1_20261125.analyze --public <公开记录目录>...`：核对给出的公开记录（单元锁、运行名、摘要、排程、账本，照 v4 的 `analyze --public`），不读分，打印每个单元的公开数（块、组、已开始、结局、组用时、笔记、花费、重发和被切断的计数）。
- `... analyze --out <目录> <公开记录目录>...`：读首次和第二次原生评分，**只写一次** `ANALYSIS.json`（独占创建）。`DRIVE_ORDER` 里每个已有运行目录的单元都必须给了锁好的公开记录，否则拒绝；没开始的单元列在 `coverage.missing`。
- 配对：同一单元同一块的 A、B 两组为一对，量是 B 做对数减 A 做对数。一对算不算完整照 `rsi_bline_v2_20261118.judgment` 的 `eligibility` 规则（两个组都干净、8 次尝试都有首次评分；有未知请求的组不进比较）。
- **第一步**：四个单元合起来，题和题等权，单侧（B 多于 A）精确配对随机化检验，只在实际排程允许的先后分法里重排（照 B 线的 `metric(..., test=True)`），显著性水平 0.05；效应量和 95% 区间（按题对块重抽）。至少 3 个单元各有 5 对完整的才判，否则“配对不足”。
- **第二步**：只算 `kind == 'unused'` 的两个单元，同样的检验。第一步过了才判；两个单元各有 6 对完整的才判。不和第一步一起校正（固定次序）。
- **读法**（文字照设计的表，做成常量）：
  - `both`：第一步过、第二步过。
  - `first_only`：第一步过、第二步没过（含第二步配对不足，文字后面加一句说明是哪种）。
  - `none`：第一步没过。
  - `harm`：第一步的 95% 区间整个在 0 以下，或第二步判了且区间整个在 0 以下（这一条优先于上面三条）。
  - `incomplete`：第一步配对不足。
- **只报不判**（都写进 `ANALYSIS.json`）：
  - `seen` 两个单元合起来的效应量、区间、单侧 p；每个单元各自的效应量、区间、单侧 p。
  - 用时（B／A 的比）和 token（两份算法，照旧）的效应量和区间：全部、`unused`、`seen`、每个单元。
  - 第二次评分下第一步、第二步的结果和读法；两次读法是否一致；两次评分不一致的位置清单。
  - 笔记写好那一刻还在做的同伴：按单元、按组的类型，各自的去向（交卷、放弃、撞时限）和做对几个（v4 的公开记录里有 `peers_at_ready`）。
  - 按“来源的首次评分对／错／没有来源”分开的 B 对 A（每类的对数和平均差），标明是事后的描述。
  - 每个单元 A、B 各自的：组数、已开始、有分、做对、每组做对数的列表、组用时合计、token、有笔记的组数、来源做对的组数。
  - 全部已开始位置的表：计划、已开始、做对、已知失败、未知、没开始，以及已花的成本。
  - 缺分时最好、最坏两种填法下第一步的结果（照 v4 的 `sensitivity`）。
- 不新增依赖。

### 6. drive.py、review.py、write_lock.py、launch.py

- 照 v4：`drive` 不带参数时按 `DRIVE_ORDER` 跑**还没有运行目录**的单元，也可以点名 `单元[:段号]`；每个单元先 `runner --check`；一段没有干净结束就停下、保留现场。“干净”的判断照 `rsi_checker_compare_v1_20261125/drive.py`（组里有一次未知的尝试不算没跑干净），多块的单元上“最后一块跑完了”照 v4。
- `review --show`、`review --lock --out <目录> --comment <意见>` 照 v4（公开事实，不读分；`PUBLIC_REVIEW.json` 只写一次）。
- 环境变量名沿用 `CLINE_CELL`、`LADDER_LEG`，批准文件格式沿用旧包（`AUTHORIZATION.<单元>.json`）。

### 7. 测试（都离线：不联网、不用真 key、临时账本）

- 计划：四个单元、各自的题、档位、块数、类别、钉住的排程（每个单元 AB、BA 各一半）、`DRIVE_ORDER`、旧单元名被各入口拒绝。
- 运行：脚本化的一块（两个组）走完共享调度、补位、写手、笔记送达（A 组在途的人收不到、B 组收得到）、公开审查；`none` 档位只在 kv 那个单元的进程里合法；锁和 `LEG.json` 带上第 2 节说的内容。
- Haiku 配置：第 3 节的两条。
- 预算：单元上限、整轮上限、只数本前缀、超限时拒绝、时钟按公式。
- 判断：用构造的公开记录和评分，核对第一步、第二步的检验值（和手算或穷举的结果一致）、五种读法各至少一个例子、第二步只在第一步过了才判、配对不足、第二次评分并排、`--out` 只写一次、缺公开记录时拒绝。
- 旧包里和本包仍然相关的运行期测试（重发、未知请求、被切断、清理等）搬过来改到新单元名上，要过。

### 8. 文档

- `README.zh-CN.md`：用法（写锁 → 备批准文件 → 冻结提交 → `drive` → 每个单元 `review --show` 再单独 `review --lock` → 四个都锁完后 `analyze --public` 再 `analyze --out`），和 v4 的差别。
- `DELIVERY_REPORT.zh-CN.md`：做了什么、和本说明的差异、测试命令和结果、要 Claude 亲手核对的事。

## 不要做的事

- 不联网，不读任何 key（`~/.config/research-muse/`、`~/.config/research-cpa/`、Haiku 的 key 都不碰），不启动虚拟机或容器，不发模型请求，不打开真实评分文件，不读被排除的题，不读题目的测试和参考解。
- 不 `git add`、不提交；不改本目录之外的任何文件（别的包只读）。
- 不生成 `LOCK.*.json` 和 `AUTHORIZATION.*.json`（Claude 来写）。
- 不改一个组的做法、重发规则、记账规则。
- 不新增依赖。

## 测试命令（从 `10_rsiagent_self_improvement` 目录执行）

```bash
PY=/Volumes/Apple/ResearchRuntime/terminal-bench-v1/venv/bin/python
PKG=rsi_dline_v1_20261125
mkdir -p "$PKG/.offline-tmp"
env -u CLINE_CELL -u BLINE_CELL -u LADDER_LEG TMPDIR="$PWD/$PKG/.offline-tmp" \
  PYTHONDONTWRITEBYTECODE=1 "$PY" -B -m pytest -q -p no:cacheprovider "$PKG"
rm -rf "$PKG/.offline-tmp"
```
