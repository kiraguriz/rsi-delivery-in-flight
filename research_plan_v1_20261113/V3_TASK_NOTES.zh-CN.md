# 第 3 版运行包：加第二道题要改的地方（2026-11-13，只读核查，没改代码）

现在的运行包按 scheduler 写死。下面是 11/13 一个只读子代理核出来的，我抽查过关键几处。写第 3 版时逐条处理。

## 按 scheduler 写死的地方

| 位置 | 内容 | 第 3 版怎么办 |
|---|---|---|
| `rsi_ladder_v1_20261109/protocol.py:35` | `SHORT` 只有 scheduler | 改成题目表 |
| `rsi_ladder_v1_20261109/protocol.py:139-141`、`opus_live_round_v1_20261109/protocol.py:150-152` | 要求时限 1800 秒、1 CPU、2G | 按题目表核对 |
| `rsi_original_v1_20261109/protocol.py:79-85` | `TASKS` 只有 scheduler，`target_inputs` 是它的两份请求数据 | 每道题写自己的 `target_inputs`（必须是文件，`rsi_share_v33/tb2.py:424-433` 用 `rm -f`） |
| `rsi_ladder_v1_20261109/preflight.py:46-48` | 题目不是 `live.TASK` 就报错，反向检查用 live 自己的 | 反向检查按题目表 |
| `rsi_ladder_v1_20261109/preflight.py:35` | 练习容器删掉目标输入后，`/app` 必须非空 | sparql 的 `/app` 可能只剩空目录，要先看 |
| `opus_live_round_v1_20261109/protocol.py:43` 和 `writer.py:28-34` | **写手的“具体”规则：笔记至少要重复来源里 3 个题面上没有的两位以上数字**。是在 scheduler 上定的 | 在 sparql 上可能写不出笔记。这是我们方法的一部分（A 类），不能为一道题改；要在选题前想清楚，见下 |
| `rsi_ladder_xhigh_trial_v1_20261112/runner.py:25,37,52` | 三项修复按格名和段号挂（第 2、3、4 段起） | 第 3 版里全部从第 1 段起 |
| `rsi_ladder_v2_20261110/launch.py:12,26` | 日志和 pid 文件名按段号，会和 low 的撞 | 照 xhigh 包按运行名起名 |
| 各包的 LOCK、AUTHORIZATION、测试 | 冻结了题目、镜像、目标输入 | 新格新文件 |

另外：`IMAGE`（`sha256:9e48389b…`）不是 scheduler 的镜像，是技术门用的标记容器（configure-git-webserver）；`rsi_ladder_v1_20261109/protocol.py:103` 的注释写错了。scheduler 真正的镜像 id 是 `sha256:19e79aa4…`（第 4 段的 PREFLIGHT.json）。

不按题写死的：原版第二阶段上限、考试设置、出题者和写经验各 2700 秒、虚拟机 8 CPU／8 GiB、压力看守。评分时限取题目自己的。

## sparql-university

- 目录：`/Volumes/Apple/ResearchRuntime/terminal-bench-v1/continuous-memory-v2-live4/tasks/sparql-university`
- 镜像 `alexgshaw/sparql-university:20251031`；执行时限 900 秒，评分时限 900 秒；1 CPU、2G。
- 题面只提到一个输入 `/app/university_graph.ttl`，输出写到 `/app/solution.sparql`。目标输入候选：`/app/university_graph.ttl`。
- 以前没有它的镜像固定和反向检查。`opus_sparql_note_v1_20261105/protocol.py:15-21,53,129-139` 有题目目录、900 秒时限和输出路径可以照抄。
- 以前记过检查员在 sparql 上把做错的放行过，笔记可能是错的。这正好检验来源规则，照实报。

## 写手规则的问题（要在选题前定）

- 设计稿说冻结之后“提示、来源规则……不能改”，也说“不为单独一道题改规则”。
- 如果 sparql 的来源程序里没有足够的数字，写手就交不出笔记，我们的两组考试等于不带记忆。这样比出来的是规则在这道题上不适用，不是共享时机。
- 先不改。选题跑完后，用入选题已有的放行记录离线数一数：照现在的规则，有多少来源写得出笔记。数完再定这道题能不能用，或者换题。
