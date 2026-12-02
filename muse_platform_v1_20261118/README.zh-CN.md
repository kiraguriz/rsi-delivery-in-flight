# Muse 的账本和客户端（2026-11-18）

用户 11/18：“好，这一轮先不换，把 Muse 的账本和配置建好”。上限也是他当天定的：“muse 上限定 140”。

这个包把 Muse Ember 接成一个可以当检查员用的客户端，带自己的账本。**还没有接进任何实验**，B 线这一轮照旧用 Haiku。

## 有什么

| 文件 | 作用 |
|---|---|
| [muse-ember-1-0.toml](muse-ember-1-0.toml) | 配置：地址、模型、档位 high、key 的位置、价格、上限 $140、账本的位置 |
| [client.py](client.py) | `MuseClient`：数 token、发请求、流式接收、记账。规则和 Haiku 的客户端一样 |
| [accounting.py](accounting.py) | 一次回复花了多少钱怎么算 |
| [\_\_main\_\_.py](__main__.py) | 看配置和账本（不联网）；把试探的 5 个请求补记进账本；真实验证 |
| [effort_check.py](effort_check.py) | 档位有没有改变思考量的检查 |
| [test_muse.py](test_muse.py) | 16 项离线测试，不联网、不用真 key、用临时账本 |
| [VALIDATION.json](VALIDATION.json)、[EFFORT_CHECK.json](EFFORT_CHECK.json) | 两次真实检查的记录 |

- 账本：`/Volumes/Apple/ResearchRuntime/muse-platform-v1/usage.sqlite3`，格式和 Haiku、Luna 的账本相同。
- key：`~/.config/research-muse/api-key`（权限 600），或环境变量 `MUSE_API_KEY`。不进仓库，不打印，回执里出现也会被抹掉。

## 沿用 Haiku 客户端的规则

- 每个请求发出前先在账本里按最坏情况预留；Muse 一个生成请求预留约 $0.30–0.35（Haiku 是 $1.08）。
- 没有明确结果的请求记未知，按预留占着，不重发。只有明确的 429 限速才重试。
- 整个账本加上这一笔预留超过 $140 就拒绝发送。
- 回复里的模型名不是配置的那个，就拒绝。

## 怎么用

```bash
cd 10_rsiagent_self_improvement
python -m muse_platform_v1_20261118        # 看配置和账本，不联网
python -m pytest -q -p no:cacheprovider muse_platform_v1_20261118/test_muse.py
```

代码里：

```python
from muse_platform_v1_20261118 import MuseClient
client = MuseClient(run_id='...', line='opus', budget_usd=..., max_requests=..., max_tokens=..., max_seconds=...)
reply = client.generate(messages=[...], system=[...], tools=[...], max_output_tokens=32000)
```

## 真实验证的结果

事先定的上限：一轮最多 20 个请求、$1（含预留）。实际 15 个请求、$0.0019，没有未知请求。

| 检查 | 结果 |
|---|---|
| 普通回复，走完数 token、预留、流式、结算 | 通过，账本里记的花费和规则算的一致 |
| 调工具，再把上一轮回复原样带回去附上结果 | 通过；第二轮读到缓存 500 token |
| 数 token 对实际计费 | 三种情况下都是“数出来的 = 实际计费的输入 + 140”。数出来的是上界，做预留是安全的 |
| 档位 `minimal` | 被拒绝（400）。Messages 格式下能用的是 low、medium、high、xhigh、max 这一类 |
| Haiku 客户端的“按需压缩历史” | 被拒绝（400），Muse 不支持。`compact()` 直接报不支持 |

档位检查（8 个请求、$0.002）：两道小算术题在 low、medium、high、max 下各做一次，8 次全对。思考 token 是 low 639／181、medium 731／147、high 577／228、max 959／363。max 两题都最多，low、medium、high 之间看不出差别；同一档位两次之间的波动（high 在同一题上一次 577、一次 1184）和档位之间的差一样大。**所以“high 和 low 不一样”没有得到证实**，只能说这个字段服务器是认的。

## 更正试探记录里的一条

[试探记录](../muse_probe_v1_20261118/README.zh-CN.md)写“数 token 和实际不一致：数出来 172，实际计费 32 或 501”。那是把一个请求数出来的数和另一个请求的计费放在一起比了。按同一个请求比，数出来的总是比实际计费多 140，是个上界，不需要另外处理。试探记录原文不改，以这里为准。

## 接进实验前还要做的

1. **接法**：现在的检查员走的是 `claude_platform_v2` 和它上面的几层（缓存标记、被切断重发、未知请求的处理）。换成 Muse 时这几层要各自接上或确认不需要，写成新的运行包。
2. **历史压缩**：Muse 不支持。检查员的对话一般不长，要先看以前各轮里压缩被用到过几次，再定怎么办。
3. **档位**：发的是 high，效果没证实。做对照时顺带在真实的检查任务上比一下 high 和 max。
4. **和 Haiku 对照**：同一批公开记录让 Ember 和 Haiku 各判一遍，看放行、拒绝一致到什么程度。
5. 价格和限速来自官方文档页，用网页抓取工具读的；账本里记的花费按这份价格算，和账单对一次。
6. 换检查员卡在档位或单元之间，不在一个单元中间换。

## 记账

到 11/18 19:10：账本里 28 个请求，$0.0042，没有未知或在途的请求。

| 来源 | 请求 | 花费 |
|---|---|---|
| 试探（建账本前发的，事后补记） | 5 | $0.00032 |
| 真实验证 | 15（其中 2 个被拒绝，不计费） | $0.00185 |
| 档位检查 | 8 | $0.00200 |

另有 1 个列模型的请求，不计费，不在账本里。
