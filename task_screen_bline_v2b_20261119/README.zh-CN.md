# B 线筛查第二批（2026-11-19）

[第一批筛查](../task_screen_bline_v2_20261118/README.zh-CN.md)只有 2 道题入选（[结果](../task_screen_bline_v2_result_v1_20261118/SUMMARY.zh-CN.md)），不到 3 道，正式轮没开。Claude 把结果报给用户并建议再筛三个点，用户 11/19 答：“跑第二批吧”。

规则在 [rule.py](rule.py)，开跑前提交，看了结果不改。筛查的尝试不并进任何判断。

## 跑什么

- 3 个候选点，按这个次序取：

| 次序 | 单元 | 题 | 档位 | 时限 | 为什么选它 |
|---|---|---|---|---|---|
| 1 | `s3-low-pmars` | build-pmars | low | 900 秒 | 11/07 不带笔记 2/4，第一批没试过 |
| 2 | `s3-none-ptcli` | pytorch-model-cli | none | 900 秒 | 第一批在 low 下太容易（不带笔记 10/11），降一档 |
| 3 | `s3-medium-mjcf` | tune-mjcf | medium | 900 秒 | 第一批在 low 下只因拿到笔记的尝试太少没过；11/07 在 medium 下不带笔记 3/4 |

- 每个点怎么跑、四条门槛和里面的数，和第一批一模一样（代码里直接引用第一批的）：3 块，每块一个“一轮后共享”组，8 次尝试，第一波 4 次不带笔记，第二波 4 次开局带这一块的笔记。
- 共 72 次尝试。3 道题都不在排除清单上；3 个镜像 11/19 00:18 核过都在本机。
- 11/07 那 21 道题里难度合适、还没试过的另一个点 qemu-startup × low 不跑：它的容器要 4G 内存（里面要起一台虚拟机），这台机器按每个容器 2G、同时 4 个来排，放不下。

## 怎么取题

- 第一批取的 2 道题（largest-eigenval × medium、sparql-university × high）照旧算数，不重读、不改。
- 这一批按上表次序取过了四条门槛的点。两批合计最多 4 道题，所以这一批最多取 2 个。
- 次序的理由：以前没用过的题排前面（build-pmars、pytorch-model-cli），以前用过的 tune-mjcf 排最后。正式轮要另报“去掉以前用过的题”的结果，没用过的题越多，这份结果越站得住。
- **这一批有一个点过关，就有 3 道题，正式轮照原计划开。一个都不过，正式轮不开，先告诉用户。**
- 3 个点的结果全部照报。坏了的单元照报：3 块就是 3 块，坏块不重跑、不补。

## none 档位

- 以前没有哪一轮用过 none。执行者（Luna）的请求带 `reasoning.effort = none`，也就是不思考直接答；写手仍是 Luna high，检查员仍是 Haiku high。
- 开跑前先发了 2 个请求试（[记录](../luna_effort_none_probe_v1_20261119/README.zh-CN.md)）：服务器接受这个档位、原样回了 `none`、思考 token 为 0、给了工具会调。
- 代码上：原版的档位表只列了 low 到 max。只在 `s3-none-ptcli` 这个单元的进程里把 none 加进表（[protocol.py](protocol.py) 的 `adopt_effort`），旧文件不改；另两个单元的档位表和以前一样。这一条记在这个单元每一段的 `LEG.json` 里（[runner.py](runner.py) 的 `EFFORT_NONE`）。
- 每一段开头的技术自检照常问一次服务器“是不是按这个档位跑的”，不是就不开始。

## 预算（Claude 定，按 11/10 的交托）

- 整轮上限没改，和第一批是同一份：两批筛查、正式轮、scheduler 的 8 块合计 96 小时、$54、6 万个请求、12 亿 token，其中 Haiku 最多 $25（Haiku 账不能过 $93.83）。第一批已用 8.3 小时、$5.71、7,802 个请求、1.10 亿 token。
- 每个单元自己的保险上限：4 小时、$10、8,000 个请求、2.5 亿 token。只为防失控，不是预计花费。
  - $10：一开始就算上在途请求的预留（四个检查员同时在途 $4.32，再加写手 $0.31），加上单元自己的花费和失败请求按预留记的账。第一批最贵的单元记了 $2.2，占用最高时 $6.14。
  - 请求数和 token 比第一批放宽：none 档位一轮只要几秒，一次尝试 900 秒里的轮数可能是 low 的几倍。
- 预计：三个单元合计约 5 小时、约 $3。
- 驱动程序每发起一个单元前，先核“这一轮已用的量 + 这个单元的上限”没超过整轮上限（[budget.py](budget.py)）。

## 文件

| 文件 | 作用 |
|---|---|
| [rule.py](rule.py) | 候选和次序、在第一批的 2 道题之上怎么取 |
| [budget.py](budget.py) | 单元上限；整轮上限和已用量用第一批的 |
| [protocol.py](protocol.py) | 一个单元的设定；`LOCK.<单元>.json` 是它的锁定内容 |
| [runner.py](runner.py)、[launch.py](launch.py) | 跑一个单元的一段 |
| [drive.py](drive.py) | 按次序一个接一个跑；哪一段没干净结束就停在那里，保留现场 |
| [review.py](review.py) | 读分前锁公开记录 |
| [select.py](select.py) | 锁完后读原生分、套规则，写 `SELECTION.json`（只写一次）；数法用第一批的 |
| `AUTHORIZATION.<单元>.json` | 批准文件：引的是用户 11/19 的原话；上限由 Claude 按 11/10 的交托定 |
| [test_screen.py](test_screen.py) | 离线测试 16 项 |

第一批的包和结果都没有改。build-pmars 只在本进程里加进题目表。

## 命令

```bash
cd 10_rsiagent_self_improvement
PY=/Volumes/Apple/ResearchRuntime/terminal-bench-v1/venv/bin/python

# 离线测试（单独跑，一个进程只能跑一个包的单元）
$PY -B -m pytest -q -p no:cacheprovider task_screen_bline_v2b_20261119/test_screen.py

# 开跑前检查（只读）
BLINE_CELL=s3-low-pmars $PY -B -m task_screen_bline_v2b_20261119.runner --check

# 按次序跑 3 个单元
$PY -B -m task_screen_bline_v2b_20261119.drive

# 跑完：每个单元先锁公开记录，再读分选题
BLINE_CELL=s3-low-pmars $PY -B -m task_screen_bline_v2b_20261119.review --lock --out <结果目录>/s3-low-pmars --comment '...'
$PY -B -m task_screen_bline_v2b_20261119.select --out <结果目录> <结果目录>/s3-*
```

运行现场在 `/Volumes/Apple/ResearchRuntime/bline-v2`。
