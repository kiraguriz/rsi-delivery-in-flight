# Claude 的审查记录

2026-11-24 晚。Astra 按[实现说明](IMPLEMENTATION_BRIEF.zh-CN.md)写了这个包，[交付报告](DELIVERY_REPORT.zh-CN.md)在旁边。

## 怎么审的

- 逐个文件和 `../rsi_cline_v2_20261124` 比对。17 个 Python 文件里 10 个逐字节相同（`modes.py`、`analyze.py`、`judgment.py`、`review.py`、`accounting.py`、`drive.py`、`launch.py`、`cleanup.py`、`write_lock.py`、`__init__.py`）。
- 改动只在五处，都读过：
  - `plan.py`：前缀、只留 large-scale-text-editing × medium 一道题、两个单元名和种子、选题规则里 `take_first=1` 和 `reprobe_of`。
  - `protocol.py`：写手检查换成 `writer_concrete_v3_20261124`，锁的 schema 名，去掉用不到的 none 档位处理。
  - `runner.py`：冻结清单加新检查的包；段记录里加一条说明新检查的修复。
  - `budget.py`：整轮用量数四个前缀，并只读 Muse 的账本把 `rsi-cline3-` 的用量加进来。
  - `selection.py`：`cr-` 对到 `c4-`。
- 自己跑了测试：`test_runtime.py` 16 项、`test_analysis.py` 30 项，都过。
- 用真实账本只读算了一次整轮用量（21:27，Muse 试跑还在跑）：15.2 小时、$10.35、检查员 $4.88、16,770 笔请求。和手算的对得上。

## 没有改动

这一版没有需要我改的地方。

## 还没验证的

- 新检查在真实运行里的表现：只有离线套旧回复的结果（那一组的 3 次回复都会通过）。重新探查时写手会重新写，结果可能不同。
- 正式格的各项上限是零，探查过关后由我填。
