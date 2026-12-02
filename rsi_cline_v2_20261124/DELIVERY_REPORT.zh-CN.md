# C 线第二批运行包交付报告

2026-11-24。已交付 17 个 Python 文件和使用说明。运行路径的 13 项、分析路径的 24 项离线测试全部通过。**按既定次序开跑仍卡在第一题的 `none` 档位。** 本次只在本目录写文件，未暂存、提交或推送，未发起真实运行或读取真实评分。

## 需要 Claude 定的事

共用的 `rsi_original_v1_20261109.protocol.effort_check` 接受的档位是 `low, medium, high, xhigh, max`。在独立进程中绑定默认单元 `cq-none-relog`，得到了原检查的错误 `The Actor effort must be one of low, medium, high, xhigh, max`。六个 `none` 候选受此影响。`medium` 探查和正式单元均通过合成环境的绑定、写锁和开跑检查。

以前用过 `none` 的筛查包在自己的进程里扩过允许列表。本次按规格保留原检查，是否另行支持这个档位由 Claude 定。正式单元的预算留待选题后按实测填。使用步骤和预算算法见 [README](README.zh-CN.md)。

## 文件对照

| 文件 | 相对第一版的改动 |
|---|---|
| `__init__.py` | 原样复制。绑定时通过新版协议检查单元。 |
| `plan.py` | 登记九题的次序、文件夹、档位、两类单元名和种子。保留旧题的来源、种子和运行名；去掉试跑；选题取前两道新题。 |
| `protocol.py` | 默认绑定第一道探查，进入绑定就拒绝旧题。按四列候选表登记题目；锁版本为 2，写入本批选题和判断规则。 |
| `write_lock.py` | 原样复制。绑定被拒绝时，尚未打开锁文件。 |
| `modes.py` | 原样复制。四组的工具、送达和调度沿用第一版。 |
| `cleanup.py` | 原样复制。保留清理失败时的诊断记录。 |
| `budget.py` | 整轮预算同时统计两个运行前缀的账本和机器时间。移除旧题预算，新正式单元预算为零，探查沿用原上限。 |
| `runner.py` | 账本等锁修复从本批每个单元的第 1 段起登记。旧题在绑定时即被拒绝。 |
| `launch.py` | 命令行默认单元与协议一致。启动前调用预算检查，会在创建目录、日志和进程前拒绝旧题。 |
| `drive.py` | 解析整份单元列表时检查旧题；直接驱动单段时也检查。 |
| `review.py` | 原样复制。公开记录沿用先锁后读分的流程。 |
| `accounting.py` | 原样复制。逐组归账使用明确的运行名。 |
| `selection.py` | 保留 `assess()` 原文；按候选次序取前两道过关新题，输出第二版选题表。 |
| `analyze.py` | 旧题按第一版锁目录和第一版函数校验；新题用本包的锁和规则。增加新题判断、B−A 做对数检验及最终读法，命令行打印最终读法。 |
| `judgment.py` | 锁定规则增加只算新题的读法和独立检验。B−A 做对数复用既有的按题等权精确置换检验与 95% 区间。 |
| `test_runtime.py` | 用 medium 正式单元覆盖四组流程；核对候选、两种运行名、默认档位检查、四个入口拒绝旧题，以及从第 1 段生效的修复。 |
| `test_analysis.py` | 用临时账本核对两批合计；覆盖五条门槛、取前两题及零入选。合成公开记录和评分回调覆盖完整的输出流程、两种最终读法及新检验的三种结果。另只读核对了旧题两个已结束段的真实公开记录和锁摘要。 |
| `README.zh-CN.md` | 重写为第二批的使用步骤，列出当前档位限制、预算、旧题记录路径和各项分析的读法。 |
| `DELIVERY_REPORT.zh-CN.md` | 本次交付记录。 |

## 输出约定与规格取舍

- 按规格允许的做法把 `excluding_eig` 并入 `new_only`。`formal` 保留第一版两步判断的规则；新增的 B−A 检验单列，不改变这两步的读法。
- `new_only.sufficient` 要求新题的主判断和交互判断都达到各自的配对下限。交互判断需要四组齐全，因此两道新题各至少有 5 个这样的块，才采用新题读法。B−A 的独立检验按自己的合格配对数判断。配对不足仍给出可计算的效应、区间和 p，并标记 `passed=false`。
- `final` 记录采用的来源、结论类别和文字；采用新题时，按结论类别判断是否与合并读法一致。读者可在两个分项看到各自的完整文字。使用选题表发布合并分析时须传入旧题公开记录；未传选题表时仍支持单元诊断。分析文件版本记作 `rsi-cline/2-analysis`。
- 代码与测试按说明交付。上述档位阻碍按说明如实保留，没有替换档位、调整候选次序或改动共用包。

## 离线验证

在研究目录分别执行下面两条测试命令，一个进程结束后再开另一个。为把 pytest 的临时账本、合成运行记录等限定在交付目录，额外设置了 `TMPDIR`；测试后已清除这些临时文件。

```bash
cd /Users/haitianzhu/Projects/Research/10_rsiagent_self_improvement
PKG=rsi_cline_v2_20261124
PY=/Volumes/Apple/ResearchRuntime/terminal-bench-v1/venv/bin/python
mkdir -p "$PKG/.offline-tmp"
export TMPDIR="$PWD/$PKG/.offline-tmp"
env -u CLINE_CELL -u BLINE_CELL -u LADDER_LEG PYTHONDONTWRITEBYTECODE=1 "$PY" -B -m pytest -q -p no:cacheprovider "$PKG/test_runtime.py"
env -u CLINE_CELL -u BLINE_CELL -u LADDER_LEG PYTHONDONTWRITEBYTECODE=1 "$PY" -B -m pytest -q -p no:cacheprovider "$PKG/test_analysis.py"
```

| 测试 | 最后一次结果 |
|---|---|
| `test_runtime.py` | 13 passed in 4.35s |
| `test_analysis.py` | 24 passed in 0.37s |

运行测试使用脚本化响应、临时 SQLite 账本和合成题目元数据。分析测试使用合成分数；历史兼容性测试只读旧题的 `PUBLIC_REVIEW.json` 和锁。未生成正式锁、批准文件、选题表或实验结果。
