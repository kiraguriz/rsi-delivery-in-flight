# 实现说明：C 线第二批的补探查包（rsi_cline_v4_20261124）

2026-11-24，Claude 写给 Astra。只在本目录里写文件。

## 背景

C 线第二批的探查 `cq-medium-lste`（large-scale-text-editing × medium，包 `rsi_cline_v2_20261124`）跑完了：做对 4/8、4 人放弃，五条门槛里只差“笔记通过检查”。写手三次回复都照抄了来源的三条 Vim 宏和设置它们的命令，但都被判“不具体”：来源是用 Python 程序写出 Vim 脚本的，同一条宏在来源文件里多一层反斜杠，和笔记里的写法对不上，只数出 2 个具体内容（要 3 个）。

Claude 已写好新的检查 `writer_concrete_v3_20261124`（比较代码和路径时两边都去掉反斜杠再比一次；v2 认的照样认）。离线套到 B、C 两线已有的 162 次写手回复上：当时通过的 155 次全部仍通过，只有这一组的 3 次由“不具体”变成通过。

现在要一个新的运行包：用新检查，把 large-scale-text-editing × medium **再探查一组**；过了五条门槛就在同一个包里跑它的正式格（2×2，6 块），和已跑完的 `c1-low-eig` 合判。

## 做法：照抄 `../rsi_cline_v2_20261124`，只改下面列的

把 v2 包的全部 `.py` 和 `README.zh-CN.md` 复制到本目录（不要复制 `LOCK.*.json`、`AUTHORIZATION.*.json`、`DELIVERY_REPORT`、`REVIEW_CLAUDE`、`IMPLEMENTATION_BRIEF`），包内相对导入照旧。然后：

1. **plan.py**
   - `PREFIX = 'rsi-cline4-'`；`V1_PREFIX` 留着（`c1-low-eig` 仍只供分析，经 v1 包读，做法和 v2 一样）。
   - `CANDIDATES` 只留一行：`('large-scale-text-editing', 'lste', 'cline-v1-tasks/large-scale-text-editing', 'medium')`。
   - 探查单元叫 `cr-medium-lste`（kind `probe`，seed `2026112462`），正式单元叫 `c4-medium-lste`（kind `formal`，seed `2026112402`，就是 v2 里 `c2-medium-lste` 的种子）。
   - `SELECTION`：`order=['cr-medium-lste']`、`fixed=EIG`、`used_before=True`、`take_first=1`、`minimum_tasks=2`、`batch='2b'`、五条 `conditions` 原样；另加 `reprobe_of='cq-medium-lste'`。
   - `none` 档位的那段处理（`NEW_EFFORT`、`EFFORT_NONE`）本包用不到，删掉或留着都行，但不能让 medium 的单元带上那条修复记录。
2. **protocol.py**：把 `import writer_concrete_v2_20261115 as writer_concrete` 换成 `import writer_concrete_v3_20261124 as writer_concrete`。锁里的 `writer_check` 自然变成新规则的 `RULE`。锁的 schema 名从 `rsi-cline/2-lock` 改成 `rsi-cline/4-lock`。
3. **runner.py**
   - `PACKAGES` 里加 `'writer_concrete_v3_20261124'`（`writer_concrete_v2_20261115` 留着，新检查导入它）。
   - `fixes.FIXES` 加一条（从第 1 段起对本包每个单元生效），`package='writer_concrete_v3_20261124'`，`date='2026-11-24'`，`what` 写新检查做什么，`why` 写上面“背景”里那件事（运行名 `rsi-cline2-cq-medium-lste-1`，组 `b01-nw`，三次回复都被拒，各数出 2 个）。照 v2 里 `ledger_wait` 那条的写法。
4. **budget.py**
   - 整轮上限不变（60 小时、$45、70,000 请求、15 亿 token、Haiku $16，Haiku 账本硬上限 $99）。
   - 整轮已用量要把 C 线到目前为止的四个前缀都算进去：`rsi-cline1-`、`rsi-cline2-`、`rsi-cline3-`、`rsi-cline4-`。其中 `rsi-cline3-` 是用 Muse 当检查员的包（`../rsi_cline_v3_20261124`）跑的，它的检查员花费记在 Muse 的账本上：整轮的美元、请求数、token 要把 Muse 账本上这个前缀的用量也加进来。读三本账的做法照 `../rsi_cline_v3_20261124/budget.py`。本包自己不向 Muse 发任何请求，不需要 Muse 的客户端、key 或上限检查；只读它的账本算整轮用量。
   - 探查单元的上限和 v2 的探查一样（$10、4,000 请求、6,000 万 token、2.5 小时、Haiku 看守 $8）。正式单元的各项上限留零，由 Claude 在探查之后填。
5. **selection.py**：探查名到正式名的映射是 `cr-` → `c4-`；schema 名 `rsi-cline/4-selection`。只读本包探查的公开记录。
6. **analyze.py / judgment.py**：判断规则一个字都不改。`c1-low-eig` 照 v2 的办法经 v1 核对；新的正式格是本包的 `c4-*`。`batch_readings` 的四个读法（`formal`、`new_only`、`stop_successes_new`、`final`）照旧：只有一道新题时，“只算新题”和“带停止工具时 B 对 A”两项照规则报配对不足。
7. **review.py、modes.py、drive.py、launch.py、cleanup.py、accounting.py、write_lock.py**：除了包名、前缀、单元名之外不改。`modes.py` 应当和 v2 的逐字节相同。
8. **测试**：把 `test_runtime.py`、`test_analysis.py` 改到新单元名上，全部要过。另加：
   - 锁里的 `writer_check` 是 `writer_concrete_v3_20261124.RULE`，并且协议导入后 `writer_concrete_v3_20261124.active()` 为真；
   - `cr-medium-lste` 的段记录（`LEG.json` 里的 fixes）带上第 3 条说的那条修复；
   - 整轮用量把四个前缀和 Muse 账本都算进去（用临时账本构造，别碰真实账本）；
   - 旧单元（`c1-low-eig`、v2 和 v3 包的任何单元名）在本包的 `write_lock`、`runner`、`drive`、`review` 入口都被拒绝运行。
9. **README.zh-CN.md**：改成本包的用法（探查 → 锁公开记录 → 选题 → 填正式格上限、写锁和批准 → 正式格 → 锁公开记录 → 合判）。写清楚和 v2 的差别只有三处：写手检查换成 v3、只有一道候选题、整轮用量多算两个前缀和 Muse 账本。
10. **DELIVERY_REPORT.zh-CN.md**：改了什么、和本说明的差异、测试命令和结果、要 Claude 亲手核对的事。

## 不要做的事

- 不联网，不读任何 key，不启动虚拟机或容器，不发模型请求，不打开真实评分文件，不读被排除的题。
- 不 `git add`、不提交；不改本目录之外的任何文件（别的包只读）。
- 不生成 `LOCK.*.json` 和 `AUTHORIZATION.*.json`（Claude 来写）。
- 不改判断规则、门槛、四个组的做法、调度。

## 测试命令（从 `10_rsiagent_self_improvement` 目录执行）

```bash
PY=/Volumes/Apple/ResearchRuntime/terminal-bench-v1/venv/bin/python
PKG=rsi_cline_v4_20261124
mkdir -p "$PKG/.offline-tmp"
for suite in test_runtime.py test_analysis.py; do
  env -u CLINE_CELL -u BLINE_CELL -u LADDER_LEG TMPDIR="$PWD/$PKG/.offline-tmp" \
    PYTHONDONTWRITEBYTECODE=1 "$PY" -B -m pytest -q -p no:cacheprovider "$PKG/$suite" || exit 1
done
rm -rf "$PKG/.offline-tmp"
```

也跑一下 `writer_concrete_v3_20261124` 自己的测试，确认导入新检查没坏：

```bash
env -u CLINE_CELL -u BLINE_CELL -u LADDER_LEG PYTHONDONTWRITEBYTECODE=1 "$PY" -B -m pytest -q -p no:cacheprovider writer_concrete_v3_20261124
```
