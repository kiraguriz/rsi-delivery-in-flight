# C 线第二批补探查包交付报告

本包已实现 `cr-medium-lste` 补探查和 `c4-medium-lste` 正式格的运行、选题与合判入口。三套离线测试全部通过，共 51 项。本次交付验证了代码和合成现场，实际补探查尚未启动。

## 实现与核对

| 范围 | 本包的行为 | 验证 |
|---|---|---|
| 单元、排程和选题 | 唯一候选为 large-scale-text-editing × medium。补探查种子为 2026112462，正式格种子为 2026112402。五条门槛全过才选入正式格。 | 与 v2 逐块比对正式格排程。分别构造全部通过、组不干净、缺首次评分、缺笔记、放弃不足、来源错误和费用超限的探查。旧探查记录被拒绝。 |
| 写手与修复记录 | 协议启用 v3，锁的 `writer_check` 取自 v3 的 `RULE`。冻结包清单同时包含 v2、v3 两层写手检查。 | 在独立进程里验证 `active()` 和锁内容。让共享 runner 实际写出两个单元的首段 `LEG.json`，验证修复日期、旧运行名、组名和三次各数出 2 项的原因。 |
| 整轮预算 | 合计 v1 至 v4 四个前缀的时间和用量。Muse 账本为整轮总数提供 v3 的费用、请求、token。 | 用三个临时 SQLite 账本覆盖已结算与按预留计费的请求，核对总费用、请求数、token、Haiku 分项与时长，排除其他运行。正式格初始上限均为零，开跑检查会拒绝。 |
| 旧单元和分析 | 历史单元只能由所属包运行。`c1-low-eig` 经 v1 核对已锁公开记录，供合判使用。 | 对 v2、v3 计划列出的全部单元及 `c1-low-eig` 逐一调用写锁、runner、drive、review 入口，另测 launch。用合成分数验证两格合判、新题两项配对不足及 `final` 取合并读法。 |

## 与实现说明的差异

按说明实施。v2 的 17 个 Python 文件全部保留，改动集中在 `plan.py`、`protocol.py`、`runner.py`、`budget.py`、`selection.py` 和两份测试。其余 10 个逐字节相同，包括 `modes.py`、`analyze.py` 和 `judgment.py`。锁与选题 schema 分别为 `rsi-cline/4-lock`、`rsi-cline/4-selection`，分析沿用原 schema。

采用说明允许的做法，移除了本包用不到的 none 档位处理。Muse 账本位置取自 v3 使用的公开 TOML 配置，按只读模式打开。每个单元的复核和 Haiku 看守继续使用 v2 的账本接口。测试中将模拟单元锁的文件名映射为 `.fixture`，验证独占写入、摘要和回读。交付目录没有生成 `LOCK.*.json` 或 `AUTHORIZATION.*.json`。

## 离线验证

从 `10_rsiagent_self_improvement` 执行，三个套件各用独立 Python 进程。临时数据统一放在本包的 `.offline-tmp`，结束后删除。

```bash
PY=/Volumes/Apple/ResearchRuntime/terminal-bench-v1/venv/bin/python
PKG=rsi_cline_v4_20261124
mkdir -p "$PKG/.offline-tmp"
for suite in "$PKG/test_runtime.py" "$PKG/test_analysis.py" writer_concrete_v3_20261124; do
  env -u CLINE_CELL -u BLINE_CELL -u LADDER_LEG TMPDIR="$PWD/$PKG/.offline-tmp" \
    PYTHONDONTWRITEBYTECODE=1 "$PY" -B -m pytest -q -p no:cacheprovider "$suite" || exit 1
done
```

| 套件 | 结果 |
|---|---|
| `test_runtime.py` | 16 passed |
| `test_analysis.py` | 30 passed |
| `writer_concrete_v3_20261124` | 5 passed |

测试使用合成响应、模拟容器接口以及注入的评分函数。历史格只核对既有单元锁和已锁公开记录。测试未联网、读取密钥或真实评分、访问真实账本、启动虚拟机或容器、发送模型请求。此次交付未暂存或提交文件。

## Claude 在实际运行时核对

1. 补探查前，核对三本真实账的整轮已用量、在途预留、剩余时长、Haiku $16 分项与 $99 全账本硬上限。核对探查单元、种子、写手规则和上限后，写锁和批准文件，冻结并执行开跑检查。
2. 补探查结束后，审查并锁定 `cr-medium-lste` 的公开记录，再读取首次评分，逐条核对五条门槛。以本包的 `SELECTION.json` 决定是否开启正式格。
3. 入选后，按实测与余额填写正式格的五项上限，另写该格的锁和批准文件。正式格结束后先锁公开记录，再与旧格合判，按实际合格配对数报告结果。

[运行步骤](README.zh-CN.md) · [实现说明](IMPLEMENTATION_BRIEF.zh-CN.md)
