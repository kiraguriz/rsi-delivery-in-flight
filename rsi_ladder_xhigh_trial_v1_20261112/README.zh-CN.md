# xhigh 试跑一块（scheduler × Luna xhigh）

2026-11-12。用户说：“直接上xhigh做一次看看吧”。Claude 理解为：在 xhigh 档跑**一块**（五部分），只作描述。上限由 Claude 按 11/10 的交托来定。

## 跑什么

- 一块，五部分，和 low 这一格完全一样：
  - 不带记忆考 4 次；
  - 原版：第一阶段 → 考 4 次 → 第二阶段 → 考 4 次；
  - 做完后共享、边做边共享、一轮后共享，各 8 次尝试，各跟 4 次考试。
- 执行者用 Luna xhigh。写笔记的写手照设计固定用 Luna high；检查员和出题者用 Haiku high。
- low 这一格开跑后补上的修复，这一块从第一个请求起就全带着：
  - 重发、Haiku 把输出上限全花在思考上的处理；
  - 原版出题者用原版自己的输出上限 65,536；
  - 内存看守认得自己的容器；
  - 放宽过的两个保险（24 个未知位置、4 个容器故障）。
- 只跑第 1 块。坏了照报，不补块（用户 11/11 定的规矩）。
- 一块只有 1 对，判断规则给不出结论，结果只作描述。

**要看的**：xhigh 能不能把五部分都跑通；每部分用多久、花多少；不带记忆时 xhigh 做对多少（题会不会太容易）。

## 开跑前查过的

- **xhigh 发得出去**：探针 `rsi-ladder-xhigh-probe2` 发了 2 个小请求，都被接受，回报的档位就是 xhigh。花费约 $0.0001，已记账。之前没试过 xhigh。
  - 第一次探针 `probe1` 因为预留的 token 上限设小了，在发请求之前就停了，没有发出任何请求；后来换了新的 run id。
- **Haiku 账本**：开跑前约 $51.10／$100（已结算 $48.70，加上 2 笔未知请求按预留记的 $2.40）。这一块的预算全部算在 Haiku 头上也只到约 $76，不会超过 $100。

## 上限（Claude 定的）

| 上限 | 值 | 依据 |
|---|---|---|
| 时间 | 20 小时，另加 30 分钟收尾；第 3 段起 21 小时（前两段剩下的 13.6 小时差 37 分钟不够第 3 块的最坏情况，用户选了“提到 21 小时”） | low 第 9 块 6.4 小时；xhigh 没测过，留出 2 倍多。开跑时还要够一块的最坏情况（13.5 小时） |
| 费用 | 两家合计 $25 | low 第 9 块 $2.87 |
| 请求 | 15,000 行账本 | low 第 9 块 2,585 行 |
| token | 4 亿 | low 第 9 块 5,500 万 |

- Luna 不设费用上限，账本照记。
- 原版第二阶段的上限仍是 3 小时。

## 第一段的结果（11/12 14:56–16:59）

- **停在第 1 块的原版第一阶段**，用时 2.0 小时，花费 $0.88（Luna $0.59、Haiku $0.29），640 次请求，约 1,200 万 token。
- **经过**：不带记忆的 4 次考试 15:31 考完，出了分，没读。原版第一阶段 15:32 开始，跑了 87 分钟，没跑完；low 档同一段是 26–34 分钟。
- **为什么停**：原版“写经验”的角色收到一个“不完整”的回复（上游的原因是 `max_messages`）。这个回复是已知结果、已记账，但阶段收尾规则不认，整段停了，而不是只结束原版这一部分。
- **收尾**：干净。虚拟机已停，两本账上没有占名额的请求，没有重发，没有未知请求。
- **第 1 块不完整**，照报，没补；分数没读。

## 第二段的结果（11/12 18:42–23:05）

- 第 2 块：不带记忆、做完后共享、边做边共享、一轮后共享都跑完了。原版又停在第一阶段写经验这一步：被上游切断 5 次，原样重发 4 次只救回 1 次（11/13 更正：之前误写成“救回 2 次”），第 7 题连着 3 次被切断，按兜底只结束原版这一部分，原版没有考试。
- 用时 4.3 小时，花费 $2.79（Luna $2.02、Haiku $0.78）。收尾干净：虚拟机已停，两本账上没有占名额的请求。
- 两段一起锁公开记录后读了分，结果见[结果总结](../rsi_ladder_xhigh_trial_result_20261112/SUMMARY.zh-CN.md)。

## 第三、四段的结果（11/13）

- **第 3 段**（01:06–03:53）：第 3 块不带记忆、边做边共享、一轮后共享跑完；原版第一阶段开始 11 分钟后，检查员一个数 token 的请求收到 HTTP 503 记为未知，整段停了，做完后共享没跑。第 3 块不完整，照报，没补。
- **第 4 段**（10:29–16:33）：第 3 块重跑，代码里记作第 4 块，五部分都跑完。原版两个阶段都跑完（第一阶段 83 分钟、第二阶段 66 分钟，原版自己停），整段没有故障。
- 四段一起锁公开记录后读了分，结果见[四段的总结](../rsi_ladder_xhigh_trial_result_v2_20261113/SUMMARY.zh-CN.md)。

## 开跑后的改动

| 日期 | 改动 | 从哪一段起 | 原因 |
|---|---|---|---|
| 11/12 | 被上游切断的 Luna 回复（状态“不完整”）原样再发，最多两次，各角色一样（[说明](../luna_incomplete_resend_v1_20261112/README.zh-CN.md)） | 第 2 段 | 第 1 段停在这里。那个回复有 101 段输出，同一段里其余回复最多 22 段，是偶发的失控。再发一次就能接着跑，这一块的数据不丢 |
| 11/12 | 连着 3 次都被切断时，原版的角色只结束原版这一部分，不再停整段（[说明](../original_incomplete_reply_v1_20261112/README.zh-CN.md)） | 第 2 段 | 兜底：锁定的规则本来就说，阶段内的已知中断只结束原版这一部分 |

| 11/12 | 块数上限从 1 改为 2：再跑第 2 块，不会有第 3 块 | 第 2 段 | 用户看过第 1 块停下的原因和修复后说：“好，用修好的流程跑第 2 块吧” |
| 11/13 | Luna 可以不调用工具就结束一次回复（`tool_choice` 从 `required` 改成 `auto`，和官方 Codex 一样）；这样的回复交回框架算一轮，由框架自己的提示要它给出动作（[说明](../luna_auto_reply_v1_20261113/README.zh-CN.md)） | 第 3 段 | 第 2 块原版又停在写经验：模型已经做完、想用一段话收尾，被“必须调用工具”卡住。[探针](../luna_auto_tool_choice_probe_v1_20261113/RESULT.zh-CN.md)里改成 `auto` 9/9 正常结束 |
| 11/13 | 块数上限从 2 改为 3：再跑第 3 块，不会有第 4 块 | 第 3 段 | 用户说：“好，改吧，改完跑第 3 块” |
| 11/13 | 试跑总时长上限从 20 小时改为 21 小时，其余上限不变 | 第 3 段 | 前两段用了 6.4 小时，剩下的不够一块的最坏情况加收尾（差 37 分钟）；问过用户，用户选“提到 21 小时” |
| 11/13 | Haiku 的未知请求出现在原版的阶段里时，只结束原版这一部分，照锁定的规则（[说明](../haiku_unknown_ending_v1_20261113/__init__.py)）；不重发 | 第 4 段 | 第 3 段停在原版第一阶段：检查员一个数 token 的请求收到 HTTP 503 记为未知，代码只认 Luna 的未知请求，整段停了 |
| 11/13 | 块数上限 3 → 4、总时长上限 21 → 24 小时：第 3 块重跑，代码里记作第 4 块；第 3 块照原样留着 | 第 4 段 | 用户说：“重跑第三块。Haiku 的 503 应该是 Anthropic 今天服务不稳定的问题。现在好像好了，重新跑吧” |

- 11/12 的三项是没读任何分数时定的。11/13 的三项是读过第 1、2 块的分数之后定的；改的是发请求的方式和时长上限，各部分都一样。
- 第 2 块按轮换的顺序跑：不带记忆 → 做完后共享 → 边做边共享 → 一轮后共享 → 原版。
- 第 2 段的批准记录在 `AUTHORIZATION.xhigh-sched.leg2.json`，上限沿用整个试跑的总数，第 2 段用第 1 段剩下的。


## 代码怎么接的

v2 的 `protocol.py` 只认 low 这一格，所以复制了一份到这里，改了档位、块数（1）、种子和上限。其余照用 v2 的代码，一行没改：

- 运行器、整格账目、公开记录、分析，都是 v2 的模块。
- 这个包的 `__init__.py` 让 v2 的模块读这里的 protocol。
- `launch.py` 的日志和 pid 文件按运行名起名，因为 `launch1.log` 已经是 low 试跑的了。

## 怎么跑

在 `10_rsiagent_self_improvement` 目录下：

```bash
PYTHONDONTWRITEBYTECODE=1 /Volumes/Apple/ResearchRuntime/terminal-bench-v1/venv/bin/python -B -m rsi_ladder_xhigh_trial_v1_20261112.runner --check
```

```bash
PYTHONDONTWRITEBYTECODE=1 /Volumes/Apple/ResearchRuntime/terminal-bench-v1/venv/bin/python -B -m rsi_ladder_xhigh_trial_v1_20261112.launch --authorization rsi_ladder_xhigh_trial_v1_20261112/AUTHORIZATION.xhigh-sched.json
```

- 第 2 段：命令前加 `LADDER_LEG=2`，批准文件用 `AUTHORIZATION.xhigh-sched.leg2.json`。进程叫 `rsi-ladder-xhigh-sched2`。
- 第 4 段：命令前加 `LADDER_LEG=4`，批准文件用 `AUTHORIZATION.xhigh-sched.leg4.json`，进程叫 `rsi-ladder-xhigh-sched4`。第 4 块的顺序：不带记忆 → 一轮后共享 → 原版 → 做完后共享 → 边做边共享。
- 第 3 段：命令前加 `LADDER_LEG=3`，批准文件用 `AUTHORIZATION.xhigh-sched.leg3.json`。进程叫 `rsi-ladder-xhigh-sched3`。第 3 块的顺序是不带记忆 → 边做边共享 → 一轮后共享 → 原版 → 做完后共享。

- 数据放在 `/Volumes/Apple/ResearchRuntime/effort-ladder-v1/rsi-ladder-xhigh-sched1/`。
- 日志是同一目录上一层的 `launch-rsi-ladder-xhigh-sched1.log`。
- 跑的时候看进度用 `review --show`，它不打开分数。
- 跑完后先锁公开记录，再读分数：

```bash
PYTHONDONTWRITEBYTECODE=1 /Volumes/Apple/ResearchRuntime/terminal-bench-v1/venv/bin/python -B -m rsi_ladder_xhigh_trial_v1_20261112.review --lock --comment "……" --out <结果目录>
```

```bash
PYTHONDONTWRITEBYTECODE=1 /Volumes/Apple/ResearchRuntime/terminal-bench-v1/venv/bin/python -B -m rsi_ladder_xhigh_trial_v1_20261112.analyze --out <结果目录>
```

## 测试

```bash
PYTHONDONTWRITEBYTECODE=1 /Volumes/Apple/ResearchRuntime/terminal-bench-v1/venv/bin/python -B -m pytest -q -p no:cacheprovider rsi_ladder_xhigh_trial_v1_20261112/test_trial.py
```

8 项，约 25 秒，不发请求。v2 自己的 20 项照旧全过。测了这些：

- 这一块是 scheduler × xhigh，写手是 high，有自己的种子和运行名。
- 锁定文件和规则一致；除了这一块自己的设置，其余都和 low 这一格相同。
- v2 的模块读的是这里的规则，low 这一格的修复全都带上了。
- 批准文件对得上；Haiku 不会超过 $100。
- 第 2 段从第 2 块开始，跑完第 2 块就停，不开第 3 块。
- 完整的一块能走完“锁公开记录 → 读分”。
- 从第 2 段起，Luna 客户端会把被切断的回复原样再发；连着 3 次都被切断时，原版只结束它自己这一部分，我们的三组照跑。
