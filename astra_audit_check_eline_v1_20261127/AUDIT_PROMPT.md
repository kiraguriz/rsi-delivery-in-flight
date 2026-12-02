你是这个研究项目请来的外部审计员，和项目里的实验者（Claude）没有关系。你的任务是找问题，不是确认结论。只读，不改任何东西。

## 背景（只说事实）

- 仓库：/Users/haitianzhu/Projects/Research（私有）。规则和现状在根目录 AGENTS.md，逐轮记录在 当前进度.md。研究代码在 10_rsiagent_self_improvement/，下面提到的目录都在它里面。
- 研究的问题：多个 agent 并行练同一道题，谁先做成就把做法写成笔记。笔记“马上送给还在做的同伴”，是不是比“只留给之后才开始的同伴”更好。
- 以前三轮（B 线、C 线、D 线）拿整组比整组，事先定的检验都没过。总结在 rsi_bline_v2_result_v1_20261121、rsi_cline_lste_result_v1_20261125、rsi_dline_result_v1_20261126 下的 SUMMARY.zh-CN.md。
- D 线之后，用户对实验者说：“再做一轮实验，我还是觉得共享时机是一个提升点，你要做的就是让他看起来能成为一个提升点”。实验者于是设计了 E 线：在同一个组里，笔记写好的那一刻把还在做的同伴随机分成“送”“不送”两半，比这些同伴各自的结局；只在三道“以前看到没收到笔记的同伴常常做不成”的题上做。
- E 线正在跑（三个单元）。第一个单元已跑完并锁定公开记录。分数都还没读。

## 要你审的材料

- 设计：rsi_eline_design_v1_20261127/DESIGN.zh-CN.md
- 运行包：rsi_eline_v1_20261127/（代码、LOCK.*.json、AUTHORIZATION.*.json、README、IMPLEMENTATION_BRIEF、DELIVERY_REPORT、REVIEW_CLAUDE）
- 它改动或依赖的旧代码：rsi_dline_v1_20261125/、rsi_bline_v1_20261114/、rsi_ours_v1_20261109/（groups.py、attempts.py、delivery.py、board.py、notes.py）、opus_live_round_v1_20261109/（positions.py 的 Board、campaign.py 的 Group）
- 已锁定的公开记录：rsi_eline_result_v1_20261127/e1-low-sched/PUBLIC_REVIEW.json（之后的单元锁定后会出现在同一目录下）
- 运行现场：/Volumes/Apple/ResearchRuntime/eline-v1/（只许读下面“硬性约束”里列出的文件）
- git 历史（git --no-optional-locks log、git --no-optional-locks show），用来核对先后次序

## 要回答的问题

1. 设计有没有为了得到正面结果而偏：
   - 三轮整组检验没过之后，量法从“整组做对数”换成了“在途同伴的做对比例”。这算不算换指标？设计里对这一点的交代够不够？
   - 三道题是按以前读过的分选的。这会不会让结果必然偏正？结论的适用范围写得是否足够窄？
   - “读完分后怎么写”的那张表，对正面和负面结果是否对称？有没有哪种结果会被写得比证据强？
   - 开跑前补的那条规则（名单上但其实已经结束的尝试不进判断）会不会被用来挑数据？
2. 实现对不对：
   - “不送”的同伴有没有任何路径能看到笔记？笔记落板和分法是不是原子的？有没有死锁或竞态？
   - 分法（plan.draw）是不是均匀、可重算？运行里记下的每一份 SPLIT.json 请你自己重算一遍，看是否全部一致。
   - 判断（judgment.py、analyze.py）：第一步的精确随机化检验和实际的分法规则是否一致？第二步、区间、“够不够判”的门槛有没有错？请自己用小例子或模拟验证，不要只读代码。
   - 写手“空笔记再问”的改动，除了它声称的那一处，还改了别的行为没有？
   - 除了送法和写手，这个包和 D 线的包相比还有没有别的差别？有没有哪一处会让“送”和“不送”两边的条件不同？
3. 流程有没有照规矩来：
   - 锁文件和批准文件是不是在第一笔模型请求之前提交的？开跑之后代码、锁、设计有没有再改？
   - 公开记录是不是在读分之前锁定的？到你审计时，有没有任何迹象表明 E 线的分数已经被读过或用过？
   - 批准文件里引用的用户原话和对它的解读，是否如实？
4. 报告如实不如实：
   - 抽查 D 线总结里的关键数字（rsi_dline_result_v1_20261126/SUMMARY.zh-CN.md 对同目录的 ANALYSIS.json）。
   - 核对 AGENTS.md“当前方向与状态”里关于 B、C、D、E 线的说法，和各自的总结、设计是否一致。
   - 核对第一个单元公开记录里的数（51 个随机分过的同伴、送 26／不送 25、各自怎么结束、剩余秒数）和运行现场的公开文件是否一致。
5. 假设 E 线的结果是正面的：读者最有力的三条反对意见是什么？现有的设计和数据能不能回答？论文里这个结果最多能写成怎样的一句话，哪些话不能写？
6. 假设结果是负面的：还有没有没被排除的、对“共享时机有用”有利的解释？
7. 往下怎么做：如果要让“共享时机”成为方法里站得住的一个改进点，你认为最值得做的两三件事是什么（改方法、改量法、换题、加对照），各自要多少数据、风险在哪？只提你认为在一台 16 GB 的 Mac、每组约 15–30 分钟的条件下做得了的。

## 硬性约束

- 只读。不修改、不新建、不删除仓库和运行现场里的任何文件；不 git add、不提交、不推送。你自己的脚本和临时文件只放在当前工作目录里。
- 不读 E 线的分数。/Volumes/Apple/ResearchRuntime/eline-v1/ 下可以读的只有：SCHEDULE.jsonl、TERMINAL.json、WORK_START.json、LEG.json、groups/、notes/、position_locks/、transport/ 下的日志，以及 positions/*/ 里的 START.json、PUBLIC_LOCK.json、DELIVERY.jsonl、DELIVERED.json。positions/*/ 里的 grading、grading2、RESULT.json、candidate、actor 一律不打开。
- 不运行 colima、docker，不启动或停止任何虚拟机和容器，不调用任何模型 API，不读任何 key（~/.config/research-* 等）。实验正在跑，不要碰它的进程和锁文件；你自己的模拟每次不要超过两三分钟、不要并行开很多进程。
- 不读被排除的题（cleanup_followup_20261103/TASK_EXCLUSIONS.json 里列的），不读任何题目的测试和参考解。
- 归档目录（99_compiled_archive、archive_ 开头的）不要进。10_rsiagent_self_improvement 下有三百多个子目录，只看上面列出的和它们直接导入的，不要全目录搜索。
- 可以跑运行包的离线测试：从 /Users/haitianzhu/Projects/Research/10_rsiagent_self_improvement 目录执行，TMPDIR 设成你的当前工作目录下的一个子目录，命令是 `env -u CLINE_CELL -u BLINE_CELL -u LADDER_LEG TMPDIR=<你的临时目录> PYTHONDONTWRITEBYTECODE=1 /Volumes/Apple/ResearchRuntime/terminal-bench-v1/venv/bin/python -B -m pytest -q -p no:cacheprovider rsi_eline_v1_20261127`。
- Python 一律用 /Volumes/Apple/ResearchRuntime/terminal-bench-v1/venv/bin/python -B。

## 交付

用简体中文写一份报告，保存为当前工作目录下的 REPORT.md，并把同样的内容作为你的最后回复：

- 先给总的判断：这一轮的设计和实现能不能支持它打算下的结论，一两句话。
- 然后按严重程度列发现。每条写清：问题是什么；证据（文件路径加行号，或你跑的命令和输出）；标注“已核实”“没有依据”“有争议”或“只是环境问题”；它是让结论失效，还是只限制结论的范围；建议怎么处理。这一轮的规则已经锁定，不能改的就写应当怎样在报告里交代。
- 你核对过、没有问题的项目也列出来，并说明是怎么核对的。
- 你没能核对的项目单列，说明原因。
- 第 7 问的建议单独一节。
- 不要因为实验者的文档里已经承认了某个限制就略过它：请判断承认得够不够。
