# 相关工作核对（第一遍）

2026-11-18 晚，Claude。提纲第 2 节列的候选逐篇上网查了一遍，另外搜了 2026 年的近邻。

## 先说结论

- 提纲里原有的候选都查到了，题目、作者、编号没有错。
- **搜到两篇 2026 年的近邻，提纲里原来没有，必须引，而且要改引言的一句话**：
  - DeLM（arXiv:2606.10662）：几个 agent 分工做一个长任务，发现一有就发到共享记录里。它有一个“不提前共享”的消融，去掉后加速基本消失。
  - AgentRadio（arXiv:2607.28430）：同一个四人团队，只把“阶段之间才收消息”换成“干活时就收到”，做对率高约 10 个点。
- 这两篇说明“边做边送有用”在多 agent 分工协作里已经有人量过。我们的位置要写准：我们量的是**并行练习攒记忆**这个场景，送的是**一份做成的做法**，并且把调度和送达分开了。引言里“以前的对照把三件事捆在一起”这句只对自我改进这一类工作成立，已改。
- 我们的主句和实验设计不用变。

## 怎么查的，可信到哪

- 每篇都打开了 arXiv 的摘要页，核对题目、作者、日期。标“正文”的另外读了 HTML 全文里相关的段落。
- 读页面用的是带摘要功能的抓取工具，不是我逐字读 PDF。**下面带数字的地方（DeLM、AgentRadio 的消融数字）定稿前要对着 PDF 再核一遍。**
- 标“出处待补”的，会议或期刊是我记得的，没有在线核到，引用前要补查。

## 提纲里原有的候选

| 文献 | 编号和出处 | 核到的内容 | 核对层次 |
|---|---|---|---|
| Reflexion（Shinn、Cassano、Berman、Gopinath、Narasimhan、Yao） | arXiv:2303.11366，2023-03；出处待补（记得是 NeurIPS 2023） | agent 把对反馈的反思写进情节记忆，用在后面的尝试里。一个 agent 一次接一次地试 | 摘要页 |
| ExpeL（Zhao、Huang、Xu、Lin、Liu、Huang） | arXiv:2308.10144；AAAI 2024（页面写明） | 先在一批训练题上攒经验、提炼成文字的见解；推理时取出来用。攒和用是两个阶段 | 摘要页 |
| Voyager（Wang、Xie、Jiang、Mandlekar、Xiao、Zhu、Fan、Anandkumar） | arXiv:2305.16291，2023-05；出处待补（记得是 TMLR） | 不断增长的可执行代码技能库，存取复杂行为；到新世界里复用。一个 agent | 摘要页 |
| Self-consistency（Wang、Wei、Schuurmans、Le、Chi、Narang、Chowdhery、Zhou） | arXiv:2203.11171；ICLR 2023（页面写明） | 采样多条推理路径，取最一致的答案。各条之间不交流 | 摘要页 |
| 多 agent 辩论（Du、Li、Torralba、Tenenbaum、Mordatch） | arXiv:2305.14325，2023-05；出处待补（记得是 ICML 2024） | 多个模型实例各自作答，再分轮辩论到一个答案。按轮同步 | 摘要页 |
| Hogwild!（Niu、Recht、Ré、Wright） | arXiv:1106.5730，2011；出处待补（记得是 NeurIPS 2011） | 各处理器不加锁地读写共享内存，允许互相覆盖 | 摘要页 |
| A3C（Mnih 等 8 人） | arXiv:1602.01783；ICML 2016（页面写明） | 多个并行的 actor-learner 异步更新 | 摘要页 |
| Terminal-Bench（Merrill 等） | arXiv:2601.11868；ICLR 2026 | 论文题目不带“2.0”，正文介绍的数据集是 Terminal-Bench 2.0，89 道题 | 摘要页、ICLR 页面 |
| RSIAgent | arXiv:2609.15364，题目 “RSIAgent: Autonomous Exploration for Recursive Self-improvement in New Environments” | 正文和附录以前已核对（见提纲）。这次只确认了编号和题目 | 以前读过正文 |

## 新加的：最近邻（必须引）

| 文献 | 编号 | 它做了什么 | 和我们的不同 |
|---|---|---|---|
| DeLM，“Decentralized Multi-Agent Systems with Shared Context”（Mao、Gu、Chauhan、Zhang、Kang、Mirhoseini） | arXiv:2606.10662，2026-06（第 3 版 2026-10） | 去掉主 agent，几个 agent 靠一份共享记录和一个任务队列并行做一个长任务。发现、失败、完成小结一有就写进记录；同伴在下一次读的时候看到。消融“不提前共享”（做完自己那一块才发）：加速从 1.54 倍／2.02 倍掉到 0.98 倍／0.93 倍。在 Terminal-Bench 4.0、SWE-bench Verified 等上测。报用时和美元花费，不报 token 总数 | 它是分工做**一件事**，送的是中间发现；我们是多次独立地练**同一道题**来攒记忆，送的是第一份被放行的做成的做法。它的消融推迟的是“什么时候发”，所有人都晚拿到；我们写笔记的时间不变，只改“在途的人收不收”。我们多题、事先锁规则、配对检验，量的是练完同样 8 次尝试的用时、做对数和 token |
| AgentRadio，“Passive Awareness for Long-Horizon Multi-Agent Collaboration”（Ren、Zang、Wang、Forder、Deb、Carroll、Guo） | arXiv:2607.28430，2026-07 | 四个 agent 分工回答一个大代码库的问题。同伴的消息在后台等着，下一步的边界上送到，不打断手头的事。同一套流程只换通信方式：阶段之间才收 51.6%，干活时就收 62.1%（另一个模型 39.5% 对 50.8%），配对检验。花费多约四分之一。不报用时 | 同样是分工、子任务互相依赖。它量做对率，不量用时；我们的同伴做的是同一件事，收到的是完整做法，主要看用时 |

## 新加的：可以放进相关工作的

| 文献 | 编号 | 一句话 | 放在哪一类 |
|---|---|---|---|
| ReasoningBank（Ouyang 等，Google） | arXiv:2509.25140；ICLR 2026（页面写明） | 从自己判定成功和失败的经历里提炼推理策略。MaTTS 的“并行”一支：同一道题生成多条轨迹，做完后互相对比来整理记忆；没有看到轨迹之间边跑边传（正文读了前五分之四） | 带记忆的 agent；最接近“并行练同一道题”，但记忆是事后整理的 |
| Agent Workflow Memory（Wang、Mao、Fried、Neubig） | arXiv:2409.07429，2024-09；出处待补 | 从过去的经历里归纳可复用的流程。离线从训练样例归纳，或在线随测试题一道一道归纳 | 带记忆的 agent（串行在线） |
| Dynamic Cheatsheet（Suzgun、Yuksekgonul、Bianchi、Jurafsky、Zou） | arXiv:2504.07952，2025-04 | 给黑盒模型一份持续演化的记忆，推理时跨题积累策略 | 带记忆的 agent（串行在线） |
| INMS，“Memory Sharing for LLM based Agents”（Gao、Zhang） | arXiv:2404.09982 | 多个 agent 往一个共享的记忆池里实时存取 | 多 agent 共享记忆 |
| CAID，“Effective Strategies for Asynchronous Software Engineering Agents”（Geng、Neubig） | arXiv:2603.21489，2026-03 | 中心管理者把任务拆开，子任务在隔离的工作区里并行做，再合并验证。摘要没说运行中互相通信 | 多 agent 分工（异步但隔离） |
| “Scaling Inference-Time Compute with Teams of Coding Agents”（Samway 等） | arXiv:2610.17471，2026-10 | 领队把工作分给并行的工人；发现只把“规划”分出去最划算 | 测试时并行算力 |
| “Scaling Discovery Requires Forgetting”（Tan 等） | arXiv:2610.20563，2026-10 | 并行且互相交流的 agent 随着历史变长会停滞；定期丢掉历史、从最好的候选重启更好 | 多 agent 共享状态；提醒共享也有代价 |
| AsyncThink，“The Era of Agentic Organization”（Chi 等） | arXiv:2510.26658，2025-10 | 组织者把问题拆成子问题并发地想，再合并；比并行思考延迟低 28% | 异步（模型内部的思考组织） |
| Population Based Training（Jaderberg 等） | arXiv:1711.09846，2017 | 摘要自称是一个简单的异步优化算法，一群模型和超参数一起优化 | 异步的类比 |
| ASHA（Li、Jamieson、Rostamizadeh、Gonina、Hardt、Recht、Talwalkar） | arXiv:1810.05934；MLSys 2020（页面写明） | 大规模并行调参，随工人数线性扩展。“不等一整级跑完就晋级”是我记得的正文内容，摘要没写，引用前要核 | 异步的类比（最贴近“不等整波”） |

## 顺带发现的

- **Terminal-Bench 已经出到 4.0**（2026-08，66 道题；3.0 是 74 道）。这是二手来源说的，没核到官方页面；DeLM 的正文确实写的是 4.0。我们已冻结的各轮都在 2.0 上，不动；论文的局限里加一句。
- “LLMs are General Asynchronous Agents”（arXiv:2609.35427）是模型推理层面的异步（协程共享记忆状态），和我们不在一个层面，可以不引。

## 还要做的

1. 定稿前对着 PDF 重核 DeLM 和 AgentRadio 的消融数字，读 DeLM 的相关工作一节，看它引了哪些“按轮同步通信”的系统。
2. 补 5 处“出处待补”。
3. 投稿前再搜一次引用了 RSIAgent、DeLM 的新论文。

## 网页来源

- https://arxiv.org/abs/2303.11366 ，https://arxiv.org/abs/2308.10144 ，https://arxiv.org/abs/2305.16291 ，https://arxiv.org/abs/2203.11171 ，https://arxiv.org/abs/2305.14325 ，https://arxiv.org/abs/1106.5730 ，https://arxiv.org/abs/1602.01783
- https://arxiv.org/abs/2601.11868 ，https://proceedings.iclr.cc/paper_files/paper/2026/hash/444a3737adaee10d86ad2ef5f74468e6-Abstract-Conference.html
- https://arxiv.org/abs/2609.15364
- https://arxiv.org/abs/2606.10662 ，https://arxiv.org/html/2606.10662v3
- https://arxiv.org/abs/2607.28430 ，https://arxiv.org/html/2607.28430v1
- https://arxiv.org/abs/2509.25140 ，https://arxiv.org/html/2509.25140v2
- https://arxiv.org/abs/2409.07429 ，https://arxiv.org/abs/2504.07952 ，https://arxiv.org/abs/2404.09982 ，https://arxiv.org/abs/2603.21489 ，https://arxiv.org/abs/2610.17471 ，https://arxiv.org/abs/2610.20563 ，https://arxiv.org/abs/2510.26658 ，https://arxiv.org/abs/1711.09846 ，https://arxiv.org/abs/1810.05934 ，https://arxiv.org/abs/2609.35427
- Terminal-Bench 4.0（二手）：https://vals.ai/benchmarks/terminal-bench-4 ，https://epoch.ai/benchmarks/terminal-bench-4/review
