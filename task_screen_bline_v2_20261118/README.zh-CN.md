# B 线筛查（第 2 版，2026-11-18）

[正式计划](../rsi_bline_design_v2_20261118/FINAL_PLAN.zh-CN.md)的第 0 步：先看哪些题“分得出差别”，只让这些题进正式轮。

规则在 [rule.py](rule.py)，开跑前提交，看了结果不改。筛查的尝试不并进任何判断。

## 跑什么

- 7 个候选点，按这个次序取：

| 次序 | 单元 | 题 | 档位 | 时限 |
|---|---|---|---|---|
| 1 | `s2-low-mjcf` | tune-mjcf | low | 900 秒 |
| 2 | `s2-low-ptcli` | pytorch-model-cli | low | 900 秒 |
| 3 | `s2-medium-eig` | largest-eigenval | medium | 900 秒 |
| 4 | `s2-medium-cfi` | code-from-image | medium | 1,200 秒 |
| 5 | `s2-low-eig` | largest-eigenval | low | 900 秒 |
| 6 | `s2-low-gitmb` | git-multibranch | low | 900 秒 |
| 7 | `s2-high-sparql` | sparql-university | high | 900 秒 |

- 每个点 3 块，每块是一个普通的“一轮后共享”组：8 次尝试，第一波 4 次不带笔记；4 次都结束后，写手把第一个以 done 结束的那次写成笔记；第二波 4 次开局就带这份笔记。
- 停止工具、检查员（Haiku high）、写手（Luna high）、笔记检查（数字或原样的代码、路径）和各项修复，都和正式轮的组一样。不跑原版，不考试。
- 共 168 次尝试。6 道题都不在排除清单上；6 个镜像 11/18 13:22 核过都在本机。

## 入选要过四条

1. 第一波 12 次里至少 10 次有原生分；有分的里面至少 3 次对、至少 3 次错（12 次都有分时就是做对 3 到 9 次）。
2. 第一波里以 done 结束、有分的尝试，做对的不少于一半（一次 done 都没有时算过）。
3. 3 块里至少 2 块写手交出了通过检查的笔记。
4. 开局带笔记、有分的尝试至少 6 次，并且它们的做对率不低于第一波的做对率。

- 第四条的后半句是 Claude 定的。Astra 只同意前半句，认为笔记有多管用只该描述、不该当门槛。保留它只为挡掉明显没用的笔记，不拿它证明笔记有用。
- 按上表次序取；同一道题只取一个档位；最多取 4 道题。**不到 3 道就不开正式轮**，只报筛查结果，先告诉用户。
- 7 个点的结果全部照报：每一条的数、带笔记后做对率和用时变了多少、每块里当来源的那次尝试做没做对。
- tune-mjcf 和 sparql-university 以前用过，入选的话标明，正式轮另报去掉它们的结果。
- 坏了的单元照报：3 块就是 3 块，坏块不重跑、不补。一段中途停了，下一段从下一块接着跑。

## 预算（Claude 定，按 11/10 的交托）

- 整轮（筛查、正式轮、scheduler 的 8 块合计）的上限：96 小时、$54、6 万个请求、12 亿 token，其中 Haiku 最多 $25。Haiku 账开跑前是 $68.83，所以这一轮里 Haiku 账不能过 $93.83。
- 每个筛查单元自己的保险上限：4 小时、$4、4,000 个请求、1 亿 token。这是预计用量的几倍（scheduler × low 上一个 8 次的组约 $0.2、260 个请求、700 万 token、23 分钟），只为防失控，不是预计花费。
- 预计：筛查约 9 小时、约 $5。
- 驱动程序每发起一个单元前，先核“这一轮已用的量 + 这个单元的上限”没超过整轮上限（[budget.py](budget.py)）。

## 开跑后的改动

- **11/18 15:33，单元的美元保险上限从 $4 改成 $8**（`s2-low-mjcf` 已按 $4 跑完 3 块，不改）。
  - 怎么回事：`s2-low-ptcli` 第 1 段在第 1 块停了，报“预算用完”。15:17 四次尝试同时在检查员手里，三个在途的 Haiku 请求各按 $1.08 预留（共 $3.24），第四个再要 $1.08 就过了 $4，被单元自己的保险挡下。当时这个单元实际只记了 $0.04，整段也只用了 211 个请求、$0.15。
  - 原因在 Claude：$4 是按预计花费定的，没算在途请求按预留占的额度。四个检查员同时在途就要 $4.32。
  - 改了什么：还没跑完的 6 个单元，锁定文件里只有 `limits.budget_usd` 一行变了，批准文件里记了这次改动。请求数、token、时钟的上限、整轮上限、筛查规则、每个单元 3 块，都没动。7 个单元的上限加起来 $52，仍在整轮的 $54 之内。
  - `s2-low-ptcli` 的第 1 块照规则留着：第一波 3 次有分，1 次（a1）在评分前被打断、没有分；没有第二波，没有笔记。不重跑、不补，第 2 段从第 2 块接着跑。这个单元因此只剩 2 块能交笔记、最多 8 次带笔记开局的尝试，结果里要写明。
  - 记录：`runner.py` 的 `GUARD`，每一段的 `LEG.json` 里都有。
- **11/18 17:42，`s2-medium-cfi` 第 1 段停在开跑前的技术自检上。没有改代码，第 2 段从第 1 块开始。**
  - 怎么回事：每一段开头有一次技术自检，让检查员（Haiku）在真实容器里读一个标记文件。这一次它的第一个回复用满了 32,000 的输出上限（约 90 秒，没有给出动作），自检把它当成动作去解读，报错，这一段就结束了。
  - 练习里遇到这种回复会原样再发（`haiku_cap_closed_v1_20261111`）。自检走的是另一条路，没有这层保护；以前各轮的自检没碰到过。
  - 这一段没有开始任何一块、没有任何尝试：2 个 Haiku 请求（一个数 token，一个被切断），$0.016，记在这个单元名下。现场留在 `rsi-bscreen-medium-cfi1`。
  - 处理：先不加机制，17:45 发起第 2 段，从第 1 块开始。没有哪一块被重跑或补。再出现一次，就给自检补上“被切断就再发”。

## 文件

| 文件 | 作用 |
|---|---|
| [rule.py](rule.py) | 候选次序、四条门槛、怎么取题 |
| [budget.py](budget.py) | 整轮上限、单元上限、已用量 |
| [protocol.py](protocol.py) | 一个筛查单元的设定；`LOCK.<单元>.json` 是它的锁定内容 |
| [runner.py](runner.py)、[launch.py](launch.py) | 跑一个单元的一段（用第 2 版阶梯的运行器，和 B 线第 1 版的做法一样） |
| [drive.py](drive.py) | 按次序一个接一个跑；哪一段没干净结束就停在那里，保留现场 |
| [review.py](review.py) | 读分前锁公开记录 |
| [select.py](select.py) | 锁完后读原生分、套规则，写 `SELECTION.json`（只写一次） |
| `AUTHORIZATION.<单元>.json` | 批准文件：按 11/10 的交托由 Claude 定预算发起，引的是用户的原话 |
| [test_screen.py](test_screen.py) | 离线测试 14 项 |

旧包（`rsi_bline_v1_20261114`、`task_screen_max_v1_20261115`）没有改。题目表、不带考试的块、开跑前检查用的是 `rsi_bline_v1_20261114` 的；git-multibranch 只在本进程里加进题目表。

## 命令

```bash
cd 10_rsiagent_self_improvement
PY=/Volumes/Apple/ResearchRuntime/terminal-bench-v1/venv/bin/python

# 离线测试（单独跑，一个进程只能跑一个包的单元）
$PY -B -m pytest -q -p no:cacheprovider task_screen_bline_v2_20261118/test_screen.py

# 开跑前检查（只读）
BLINE_CELL=s2-low-mjcf $PY -B -m task_screen_bline_v2_20261118.runner --check

# 按次序跑 7 个单元
$PY -B -m task_screen_bline_v2_20261118.drive

# 跑完：每个单元先锁公开记录，再读分选题
BLINE_CELL=s2-low-mjcf $PY -B -m task_screen_bline_v2_20261118.review --lock --out <结果目录>/s2-low-mjcf --comment '...'
$PY -B -m task_screen_bline_v2_20261118.select --out <结果目录> <结果目录>/s2-*
```

运行现场在 `/Volumes/Apple/ResearchRuntime/bline-v2`。
