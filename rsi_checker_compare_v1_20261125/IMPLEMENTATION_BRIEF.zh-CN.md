# 实现说明：检查员对照的运行包（rsi_checker_compare_v1_20261125）

2026-11-25，Claude 写给 Astra。只在本目录里写文件。

## 背景

要在同一道题上比四种检查员：Haiku high、Muse low、Muse high、Muse max。设计在 [../checker_compare_design_v1_20261125/DESIGN.zh-CN.md](../checker_compare_design_v1_20261125/DESIGN.zh-CN.md)，先读它，规则以它为准。

手上有两个审过、跑过的包，本包把它们并成一个：

- `../rsi_cline_v4_20261124`：检查员是 Haiku 的那条路（C 线正式格 `c4-medium-lste` 用的就是它）。写手检查是 `writer_concrete_v3_20261124`。
- `../rsi_cline_v3_20261124`：检查员是 Muse 的那条路（`muse.py`、`muse_error_resend.py`、`muse_unknown.py`，11/24 两个试跑组 `mt-low-eig-a/c` 用的就是它）。它的写手检查还是 v2，Muse 的档位固定取 `muse_platform_v1_20261118/muse-ember-1-0.toml` 里的 `high`。

## 要的东西

一个包，一个单元一个进程，一个进程只接一种检查员，由单元决定走哪条路。

### 1. plan.py

- `PREFIX = 'rsi-ckcmp1-'`。
- 四种检查员：

  | 代号 | provider | 档位 |
  |---|---|---|
  | `h` | haiku | high |
  | `ml` | muse | low |
  | `mh` | muse | high |
  | `mx` | muse | max |

- 16 个单元，名字 `k{块}-{代号}`（块 1–4），例如 `k1-h`、`k3-mx`。每个单元：`task='largest-eigenval'`、`effort='low'`（执行者 Luna 的档位）、`kind='compare'`、`checker`（provider）、`checker_effort`、`block`、`arm`、`ran_in=__package__`，种子 `2026112500 + 10*块 + 代号在 (h, ml, mh, mx) 里的序号`。
- 每个单元的排程只有一个组：`schedule(cell) == ((NEW_FREE,),)`（不带停止工具、笔记只给之后才开始的；就是 v3 里 `mt-low-eig-c` 的那种组）。
- 块内次序用这个拉丁方的四行：`h ml mh mx`／`ml mx h mh`／`mh h mx ml`／`mx mh ml h`。哪一行给哪一块：用 `random.Random(2026112500)` 把四行打乱一次，结果写成常量并在测试里钉住。`DRIVE_ORDER` 是 16 个单元的运行次序（块 1 的四个，再块 2……）。
- 旧包的单元名（`c1-low-eig`、`cq-*`、`cr-*`、`c4-*`、`mt-*`、`mq-*` 等）在本包里一律不认识。C 线的选题、候选题表、`none` 档位的处理本包都不要。

### 2. 两条路（runner.py、protocol.py 等）

- `checker == 'haiku'` 的单元：行为和 v4 的 Haiku 路一样（缓存、被切断重发、Haiku 5xx 重发、未知请求的处理、Haiku 看守和账本硬上限 $99）。
- `checker == 'muse'` 的单元：行为和 v3 的 Muse 路一样（`muse.install()`、`muse_unknown.adopt()`、`muse_error_resend`、不压缩历史、Muse 看守和账本硬上限 $140），**只多一件事**：Muse 每一笔生成请求的 `output_config.effort` 必须等于本单元的 `checker_effort`。不要改 `muse_platform_v1_20261118` 里的任何文件；在本包里对进程内的客户端配置做覆盖（例如在创建 `Checker` 后改它的 `cfg['effort']`，或在本包的 `muse.py` 里做），并保证数 token 的请求、技术自检走的请求也都带这个档位。档位不在 `('low', 'medium', 'high', 'xhigh', 'max')` 里就拒绝启动。
- 两条路都用 `writer_concrete_v3_20261124`（Muse 路从 v2 换成 v3），都带 v4 里那条 writer_concrete_v3 的修复记录、`ledger_read_wait_v1_20261124`。
- 进程里不能两条路的补丁同时装上：Haiku 单元的进程不导入、不安装 Muse 的补丁，也不碰 Muse 账本；Muse 单元的进程不往 Haiku 账本记任何东西（v3 已经是这样，保持）。
- 锁（`LOCK.<单元>.json`，schema 名 `rsi-ckcmp/1-lock`）和段记录 `LEG.json` 里写明 `checker`：provider、model、effort。Haiku 的 model 和档位从它现有的配置里取，不要手写。
- 其余（一个组怎么跑、四个并发、时限、写手、笔记、重发规则、清理、虚拟机起停和共用锁）照两个旧包，不改。

### 3. budget.py

- 每个单元：`budget_usd=10`、`max_requests=4000`、`max_tokens=60_000_000`、工作 2.5 小时（含收尾，算法照旧包的探查/试跑单元），检查员看守 $2（Haiku 单元是 Haiku 看守，Muse 单元是 Muse 看守）。
- 整轮上限：16 小时、$20、40,000 笔请求、5 亿 token、Haiku $4、Muse $6。整轮已用量只数前缀 `rsi-ckcmp1-`，三本账（Luna、Haiku、Muse）都读，做法照 v4 的 `round_use`（只读方式打开）。
- 账本硬上限：Haiku $99、Muse $140（照旧包的写法检查，含在途预留）。

### 4. drive.py

- 照旧包：按给定次序一个单元一个单元地跑，开跑前先 `runner --check`，某个单元没有干净结束就停下、保留现场。
- 不带参数时跑 `DRIVE_ORDER` 里**还没有运行目录**的单元（按次序）；也可以点名单元（`cell[:leg]`）。

### 5. review.py

照旧包的 `--show`、`--lock --out <目录> --comment <意见>`（公开事实，不读分；`PUBLIC_REVIEW.json` 只写一次）。公开记录里带上单元的 `checker`（provider、model、effort）。

另外每个组要有这两个公开的数（v3 的 `trial_compare.declarations` 已经会数，搬过来）：交卷次数（执行者声明做完的次数）和检查员放行次数。

### 6. compare.py（代替 selection.py、analyze.py、judgment.py、trial_compare.py）

- `python -m rsi_checker_compare_v1_20261125.compare --public <公开记录目录>...`：核对每个给出的公开记录（单元锁、运行名、摘要、账本，做法照旧包的 `analyze --public`），不读分，打印每个单元和每种检查员的公开数：组数、尝试数、交卷次数、放行次数、结局（放行／到时限／其他）、组用时、检查员花费、合计花费、有没有笔记、重发和被切断的计数。
- `... compare --out <目录> <公开记录目录>...`：读首次和第二次原生评分（读分的办法照旧包 `analyze`），**只写一次** `COMPARE.json`（独占创建，已存在就拒绝）。`--out` 时 `DRIVE_ORDER` 里每个**已有运行目录**的单元都必须给了锁好的公开记录，否则拒绝；没开始的单元列在 `coverage.missing` 里。
- `COMPARE.json` 的内容（首次评分一份，第二次评分同样一份，另报两次评分不一致的位置）：
  - 每个单元：尝试数、已开始、有分、做对、放行数、放行里做对、到时限数、到时限里做对、其他结局及其做对、来源位置和来源做没做对、笔记状态、组用时、检查员花费、合计花费、交卷次数、检查员请求数。
  - 每种检查员（四个单元合起来）：以上各数的合计；放行准确率和它的 95% 精确（Clopper–Pearson）区间；每组做对数的平均；每组用时的平均。
  - Muse 三个档位各自对 Haiku 的放行准确率：Fisher 精确检验（双侧）的 p，三个 p 的 Holm 校正值。分母是零的比较写 `null` 并说明。
  - **挑 Muse 档位**（设计里的规则，照字面实现）：放行准确率最高的；和最高者相差不到 10 个百分点的算并列；并列里取到时限次数少的；再并列取检查员花费低的；再并列取档位低的（low < high < max）。没有任何放行的档位不参加。
  - **Muse 比不比得上 Haiku**：挑出的档位，放行准确率 ≥ Haiku − 0.10 且每组做对数的平均 ≥ Haiku − 1.0，则 `verdict='not_worse'`，否则 `'worse'`；Haiku 或挑出的档位没有放行时 `'incomplete'`。附一句中文的读法。
- 精确检验、精确区间自己实现或用标准库能做到的办法，不新增依赖（环境里有什么包可以看 venv，但不要装新的）。

### 7. 测试（都离线：不联网、不用真 key、临时账本）

- 计划：16 个单元、各自的检查员和档位、拉丁方每行每列各出现一次、`DRIVE_ORDER` 钉住、旧单元名被各入口拒绝。
- Muse 单元：发出去的生成请求体里 `output_config.effort` 等于单元的档位（low、high、max 各测一个）；不合法的档位拒绝启动；Haiku 账本没有被写。
- Haiku 单元：进程里没有装 Muse 的补丁；Muse 账本没有被写；Haiku 看守和 $99 硬上限生效。
- 锁和 `LEG.json` 带 `checker`（provider、model、effort）和 writer_concrete_v3 的规则与修复记录。
- 预算：单元上限、整轮上限、整轮用量只数本前缀、超限时拒绝。
- drive：不带参数时跳过已有运行目录的单元；一个单元不干净就停。
- compare：用构造的公开记录和评分，核对各计数、精确区间、Fisher、Holm、挑档位的每一步并列规则、`not_worse/worse/incomplete`、`--out` 只写一次、缺公开记录时拒绝。
- 旧包里和本包仍然相关的运行期测试（重发、未知请求、被切断、清理等）搬过来改到新单元名上，要过。

### 8. 文档

- `README.zh-CN.md`：本包的用法（写锁 → 备批准文件 → 冻结提交 → `drive` → 每个单元 `review --show` 再单独 `review --lock` → 全部锁完后 `compare --public` 再 `compare --out`），以及和 v3、v4 的差别。
- `DELIVERY_REPORT.zh-CN.md`：做了什么、和本说明的差异、测试命令和结果、要 Claude 亲手核对的事。

## 不要做的事

- 不联网，不读任何 key（`~/.config/research-muse/`、`~/.config/research-cpa/`、Haiku 的 key 都不碰），不启动虚拟机或容器，不发模型请求，不打开真实评分文件，不读被排除的题。
- 不 `git add`、不提交；不改本目录之外的任何文件（别的包只读）。
- 不生成 `LOCK.*.json` 和 `AUTHORIZATION.*.json`（Claude 来写）。
- 不改一个组的做法、重发规则、记账规则。
- 不新增依赖。

## 测试命令（从 `10_rsiagent_self_improvement` 目录执行）

```bash
PY=/Volumes/Apple/ResearchRuntime/terminal-bench-v1/venv/bin/python
PKG=rsi_checker_compare_v1_20261125
mkdir -p "$PKG/.offline-tmp"
env -u CLINE_CELL -u BLINE_CELL -u LADDER_LEG TMPDIR="$PWD/$PKG/.offline-tmp" \
  PYTHONDONTWRITEBYTECODE=1 "$PY" -B -m pytest -q -p no:cacheprovider "$PKG"
rm -rf "$PKG/.offline-tmp"
```
