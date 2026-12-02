你是这个研究项目请来的外部审查员，和项目里的实验者（Claude）是合作关系，但你的任务是找问题和提改进，不是确认结论。只读，不改任何东西。你在今天上午做过这一轮的读分前审计（报告在 10_rsiagent_self_improvement/astra_audit_check_eline_v1_20261127/ASTRA_REPORT.md，实验者对它的逐条核对在同目录 README.zh-CN.md）。现在这一轮跑完、分数已经读过、总结已经写好，请做轮末审查。

## 背景（只说事实）

- 仓库：/Users/haitianzhu/Projects/Research（私有）。规则和现状在根目录 AGENTS.md，逐轮记录在 当前进度.md。研究代码在 10_rsiagent_self_improvement/，下面提到的目录都在它里面。
- 研究的问题：多个 agent 并行练同一道题，谁先做成就把做法写成笔记。笔记“马上送给还在做的同伴”，是不是比“只留给之后才开始的同伴”更好。
- 以前三轮（B、C、D 线）拿整组比整组，事先定的检验都没过。
- E 线（这一轮）：在同一个组里，笔记写好的那一刻把还在做的同伴按封存的随机数分成“送”“不送”两半，比这些同伴各自的结局；三个按以前成绩选出来的配置，各 14 个组。
- 结果（实验者的总结）：第一步过了（分到送的做对更多），第二步没过（收尾更快没有测出来）。

## 材料

- 总结：rsi_eline_result_v1_20261127/SUMMARY.zh-CN.md
- 分析输出：rsi_eline_result_v1_20261127/ANALYSIS.json、CONDITIONAL_CHECK.json；三个单元的公开记录：同目录下 e1-low-sched、e1-low-eig、e1-low-chess 里的 PUBLIC_REVIEW.json
- 设计和补充：rsi_eline_design_v1_20261127/DESIGN.zh-CN.md、ADDENDUM_1.zh-CN.md
- 运行包：rsi_eline_v1_20261127/（README 末尾有“开跑后的改动”）；保守核对程序：rsi_eline_check_v1_20261127/
- 这一轮中途加的修复：unoffered_item_ending_v1_20261127/（README、__init__.py、test_ending.py），以及 rsi_eline_v1_20261127/runner.py 里接入它的那一段
- 运行现场：/Volumes/Apple/ResearchRuntime/eline-v1/（四个运行目录 rsi-eline1-e1-low-sched-1、-eig-1、-chess-1、-chess-2；drive-eline-20261127.log）
- 以前几轮的总结：rsi_bline_v2_result_v1_20261121、rsi_cline_lste_result_v1_20261125、rsi_dline_result_v1_20261126 下的 SUMMARY.zh-CN.md
- 论文草稿（只作参考，这一轮不改）：paper_draft_v3_20261124/
- git 历史（git --no-optional-locks log、git --no-optional-locks show），用来核对先后次序

## 要回答的问题

1. **数字对不对。** 总结里的关键数字（每个点两边的分子分母、差和区间、两份检验的 p、第二次评分、时间、结局分布、全部位置的表、花费、故障清单）请对着 ANALYSIS.json、CONDITIONAL_CHECK.json、公开记录和运行现场独立重算一遍，至少重算：每个点两边做对人数；锁定的第一步的精确 p（自己实现一遍）；保守核对的 p（自己重分一遍，不要调用仓库里的程序）；时间那一步。列出任何对不上的地方。
2. **话有没有说过头或说轻。** 总结“结论”“这个结果说明什么、不说明什么”两节，以及根目录 AGENTS.md 里 E 线那一条：有没有哪句话超出了证据？有没有该说而没说的限制？“第二步没过”这件事（锁定的检验 p = 0.109，保守核对单项 p = 0.023）的处理和表述是否妥当？
3. **中途的修复。** chess-best-move 第 1 段停在第 5 组之后加的修复（只结束撞上那笔回复的一次尝试）：是不是最小改动？会不会对“送”“不送”两边不对称？第 5 组“照报不补”的处理对不对？和另一种做法（丢掉那个输出项、照常执行后面的调用）相比，哪种更合适，为什么？这件事对结论有没有影响？
4. **次序。** 三个公开记录是不是都在读分之前提交的？保守核对程序是不是在读分之前提交的？有没有任何迹象表明分数在锁定之前被读过或用过？开跑之后锁文件、设计、判断程序有没有被改？
5. **还剩哪些威胁。** 尤其请想清楚这几条，并说明现有数据能回答到什么程度、还能用现有数据做什么事后的核对（只作描述）：
   - 组内干扰：送的同伴更早结束会腾出名额、让后面的人更早开始，或者改变机器和接口的负载；这会不会影响“不送”的同伴的结局？
   - “不送”的同伴大量以放弃收场：这个效应有多少其实是“停止工具被拒绝几次后放弃”的产物？如果没有停止工具，结论会怎样（C 线有不带停止工具的数据可参考）？
   - 检查员：交卷要检查员放行。送的同伴交卷多，是因为笔记让它们做对了，还是因为笔记让检查员更容易放行？首次评分是原生评分，这一点能排除什么、不能排除什么？
   - largest-eigenval 评分不稳；chess-best-move 单独不显著；三个点是挑的。
   - 9 个分到送但没收到的同伴；2 秒边界；名单规则。
6. **论文里最多能写成怎样的一句话。** 给出你认为证据支持的最强的一句中文和一句英文；列出不能写的话。它和 B、D 线整组检验没过这件事怎样并排交代才不矛盾、不误导？11/18 用户点过头的主句（见 AGENTS.md“论文路线”）和这一轮的结果差在哪？
7. **下一步的优化建议。** 这是最重要的一部分。请给出你认为最值得做的两到四件事，按优先级排，每件写清：回答什么问题、怎么设计（对照是什么、随机化在哪一层、主指标）、要多少组／多少小时／大约多少钱（这台 16 GB 的 Mac，每组约 15–30 分钟，每组约 $0.2–0.4）、最可能的失败方式、对论文的价值。请包括并重新评估你上午提的三条（事先写死的入选规则在新配置上验证；“早到对晚到”；整组全送对全不送），以及你现在看了结果之后新想到的。也欢迎提方法本身的改进（不只是实验）：比如这一轮显示“不送的同伴约一半放弃或拖到时限”，方法上能不能利用这一点。

## 硬性约束

- 只读。不修改、不新建、不删除仓库和运行现场里的任何文件；不 git add、不提交、不推送。你自己的脚本和临时文件只放在当前工作目录里。
- 分数现在可以读，但只限于：ANALYSIS.json、CONDITIONAL_CHECK.json，以及用脚本从运行现场 positions/*/grading/SCORE.json 和 positions/*/grading2/SCORE.json 里只取 rewards.reward 这一个数。grading、grading2 目录里的其他文件、positions/*/candidate、positions/*/actor 一律不打开；不读任何题目的测试和参考解；不读、不引用模型的私有思考。
- 不运行 colima、docker，不启动或停止任何虚拟机和容器，不调用任何模型 API，不读任何 key（~/.config/research-* 等）。你自己的模拟每次不要超过两三分钟、不要并行开很多进程。
- 不读被排除的题（cleanup_followup_20261103/TASK_EXCLUSIONS.json 里列的）。
- 归档目录（99_compiled_archive、archive_ 开头的）不要进。10_rsiagent_self_improvement 下有三百多个子目录，只看上面列出的和它们直接导入的，不要全目录搜索。
- 可以跑离线测试：从 /Users/haitianzhu/Projects/Research/10_rsiagent_self_improvement 目录执行，TMPDIR 设成你的当前工作目录下的一个子目录，命令是 `env -u CLINE_CELL -u BLINE_CELL -u LADDER_LEG TMPDIR=<你的临时目录> PYTHONDONTWRITEBYTECODE=1 /Volumes/Apple/ResearchRuntime/terminal-bench-v1/venv/bin/python -B -m pytest -q -p no:cacheprovider unoffered_item_ending_v1_20261127 rsi_eline_v1_20261127 rsi_eline_check_v1_20261127`。
- Python 一律用 /Volumes/Apple/ResearchRuntime/terminal-bench-v1/venv/bin/python -B。

## 交付

用简体中文写一份报告，保存为当前工作目录下的 REPORT.md，并把同样的内容作为你的最后回复：

- 先给总的判断，一两句话：总结里的结论站不站得住。
- 然后按严重程度列发现。每条写清：问题是什么；证据（文件路径加行号，或你跑的命令和输出）；标注“已核实”“没有依据”“有争议”或“只是环境问题”；它是让结论失效、限制结论的范围，还是只是措辞；建议怎么处理（已经锁定和已经发布的文件不能改，需要更正就写应当另出怎样的更正）。
- 你独立重算的数字和总结里的数字并排列一张表。
- 第 6、7 两问单独成节，写得具体。
- 最后列出你没能核对的东西。
