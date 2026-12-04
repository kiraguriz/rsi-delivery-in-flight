# 筛查中途的第 2 项修复（Claude，2026-12-03 凌晨）

**出了什么事**：筛查第 20 组（`hs-low-gitweb-1`，configure-git-webserver × low）01:19:05 整段停下，报错 `ToolProtocolError: function argument array does not match the schema`。

- 第 8 个位置（`b01-sh-a8`）的第 6 笔 Muse 回复是完整的：HTTP 200、`tool_use`、用量已记账。它调用了 `done`，但把本该是数组的 `checks` 写成了一段 JSON 字符串（内容是一个数组的文字形式）。
- 我们给的工具表带 `strict`，Muse 并不照它约束输出。解码器照格式校验，对不上就报错。这句报错不在“只结束那一次尝试”的已知结局里，于是整段停下。
- 试跑 32 个位置、筛查前 19 组都没出现过这种回复，所以设计第 3 条（Muse 自己的毛病记已知结局、照样评分）没把它编进去。

**当时机器正常**：内存看守一直是 ok，停时虚拟机可用 7,455 MiB；没有 Docker 报错。其余 7 个位置都按已有规则走到了结局：6 个评了分（其中 1 个是 Muse 回复不完整），1 个检查员请求在 HTTP 200 之后流里报 overloaded、记未知。

**改了什么**（最小改动）：解码器报的三句“参数和格式对不上”（字段、数组、字符串）算作一种已知结局 `muse_tool_protocol`，走的是“Muse 拒绝回答”已有的那条路。

- 撞上的那一次尝试就地结束，写 `INTERRUPTED_KNOWN.json`，照 11/04 的规则照样评分；组和后面的题接着跑。
- 那笔回复不执行、不带进下一笔请求、不重发，也不替模型把字符串改回数组。
- 记录 `MUSE_TOOL_PROTOCOL.jsonl` 只写请求号、调用的工具名和报错句子，不写回复内容。
- 解码器别的报错（工具名不认识、一笔回复里有两个调用等）照旧停下整段；空程序照旧走原来的空转提醒。
- 改了 `muse_actor.py`、`endings.py` 两处，和 E 线的[同类修复](../unoffered_item_ending_v1_20261127/README.zh-CN.md)做法相同。
- 测试：`test_schema_mismatch_ends_only_its_attempt`（3 种情形，改前全失败）和 `test_other_decoder_errors_still_stop`（2 种对照）。全部离线测试逐文件跑，329 项全过。

**这一组怎么算**：程序的规则判不出单一起因，交 Claude 判。Claude 判 `infra`，按规则顶替一次，判定写在 [SCREEN_RULINGS.json](SCREEN_RULINGS.json)。判定早于读分（这一组没有读过分），附现场哈希。这一段已花的钱照记。a1 那笔检查员未知请求的名额由 Claude 释放，照记未知、按预留 $1.08 记账。

**会带来什么**：撞上这种回复的尝试会提前结束，多半按没做成评分。筛查和正式轮对所有位置都是同一条规则；之后每出现一次都在报告里列出（哪个位置、是不是随机分过的同伴、分到哪边）。

**别的没动**：锁、上限、门槛、入选规则、请求和工具表都没改。批准文件改绑了新的代码哈希，旧哈希和原因写在它的 `source_changes` 里。
