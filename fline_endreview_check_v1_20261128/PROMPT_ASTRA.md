你是这个研究项目请来的外部审查员，和项目里的实验者（Claude）是合作关系，但你的任务是找问题和提改进，不是确认结论。只读，不改任何东西。这一轮（F 线）的运行包是你写的（两遍，Claude 审过并改了四处），设计锁定前 Neon 做过只读审查。现在这一轮跑完、分数已经读过、总结已经写好，请做轮末审查。因为代码是你写的，请对自己的实现格外挑剔。

## 背景（只说事实）

- 仓库：/Users/haitianzhu/Projects/Research（私有）。规则和现状在根目录 AGENTS.md，逐轮记录在 当前进度.md。研究代码在 10_rsiagent_self_improvement/，下面提到的目录都在它里面。
- 研究的问题：多个 agent 并行练同一道题，谁先做成就把做法写成笔记。笔记“马上送给还在做的同伴”，是不是比“只留给之后才开始的同伴”更好。
- B、C、D 线拿整组比整组，事先定的检验都没过。E 线改成在同一个组里，把笔记落板时还在做的同伴随机分成“送”“不送”两半，做对那一步过了、时间那一步没过；你和 Neon 的轮末审查指出四分之一的“在途同伴”是写手还在写时补位的新尝试，以及停止工具的混杂。
- F 线（这一轮）：拿掉停止工具；来源结束后先等写手（最多 60 秒）再补位；两个看了 E 线成绩后选的点（largest-eigenval × low、scheduler × low），各 20 组；做对和收尾时间两项并列、先看方向再 Holm。
- 结果（实验者的总结）：两项都过了。题和题等权送的做对 96.0%、不送的 58.2%，差 0.38，精确 p = 1.6×10⁻⁶；时间几何平均 0.35 倍，p = 1/200,001。scheduler 站得稳，largest-eigenval 单点 p = 0.088。
- 另外一件事：发起和看守这一轮的 Claude 会话在第二个单元的驱动结束后撞上模型的月度额度停下；第二个单元的公开记录锁定、读分、总结是另一个 Claude 会话接着做的（见 当前进度.md 11/28 的三条和总结“故障和要照报的事”）。

## 材料

- 总结：rsi_fline_result_v1_20261128/SUMMARY.zh-CN.md
- 分析输出：rsi_fline_result_v1_20261128/ANALYSIS.json；两个单元的公开记录：同目录下 f1-low-eig、f1-low-sched 里的 PUBLIC_REVIEW.json
- 设计：rsi_fline_design_v1_20261127/DESIGN.zh-CN.md；锁定前的审查和交流：fline_design_neon_check_v1_20261127/、fline_design_exchange_v1_20261127/
- 运行包：rsi_fline_v1_20261127/（README、REVIEW_CLAUDE、DELIVERY_REPORT、代码和测试；LOCK.*.json、AUTHORIZATION.*.json）
- 运行现场：/Volumes/Apple/ResearchRuntime/fline-v1/（运行目录 rsi-fline1-f1-low-eig-1、-eig-2、-sched-1；drive-fline-20261127.log）
- E 线：rsi_eline_result_v1_20261127/（SUMMARY、SUMMARY_ADDENDUM_1、ANALYSIS.json），eline_endreview_check_v1_20261127/（你和 Neon 上一轮的报告和 Claude 的核对）
- 以前几轮的总结：rsi_bline_v2_result_v1_20261121、rsi_cline_eig_result_v1_20261124、rsi_cline_lste_result_v1_20261125、rsi_dline_result_v1_20261126 下的 SUMMARY.zh-CN.md
- 论文草稿（只作参考，这一轮不改）：paper_draft_v3_20261124/
- git 历史（git --no-optional-locks log、git --no-optional-locks show），用来核对先后次序

## 要回答的问题

1. **数字对不对。** 总结里的关键数字请对着 ANALYSIS.json、公开记录和运行现场独立重算一遍，至少：每个点两边做对人数；做对那一项的精确 p（每组送几个人固定，自己实现一遍超几何卷积，不要调用仓库里的程序）；时间那一项的重分 p（自己重分，可以少于 20 万次）；第二次评分；结局分布；全部位置的表；花费；故障清单；每个组的表。列出任何对不上的地方。
2. **话有没有说过头或说轻。** 总结“结论”“和 E 线并排”“这个结果说明什么、不说明什么”三节，以及根目录 AGENTS.md 里 F 线那一条：有没有哪句话超出了证据？有没有该说而没说的限制？特别是：“E 线的差别不全是停止工具造成的：scheduler 上拿掉停止工具后差别没有变小”这句跨轮次的话站不站得住；“在途送达的比较里，这是第一次有事先定的检验测出时间上的好处”对不对。
3. **实现和次序。** 等写手的屏障、分法、送达、判断程序有没有让两边不对称的地方？两个公开记录是不是都在读分之前提交的？开跑之后锁文件、设计、判断程序有没有被改？换会话这件事有没有留下任何不规范的痕迹（比如锁里的审查意见、时间戳、读分的次数）？
4. **还剩哪些威胁。** 请想清楚并说明现有数据能回答到什么程度、还能用现有数据做什么事后的核对（只作描述）：
   - 组内干扰：送的同伴更早结束会腾出名额、让后面带笔记的人更早开始，改变机器和接口负载；不送的 59 人里 57 人在结束前遇到了落板后才开始的同伴。
   - 检查员放行：交卷要检查员放行；largest-eigenval 上做到时限的不送同伴 17 人里 11 人原生评分其实是对的。时间上的差别有多少是“更早被放行”？做对上的差别有没有一部分来自放行（不带停止工具时，没被放行就做到时限，评分照样算）？
   - 时限本身：不带停止工具时，做不成的人做到时限；“收尾时间”的差有多少只是机械地来自“做到时限 = 剩余时间长”？换一种不受时限截断影响的读法，结论会不会变？
   - 选点、开发题、largest-eigenval 评分不稳（33/160 不一致）、4 个来源错的组、6 个分到送但没收到的同伴。
5. **论文里最多能写成怎样的一句话。** 给出你认为证据支持的最强的一句中文和一句英文（把 E、F 两轮怎么合起来写也说清楚）；列出不能写的话。它和 B、D 线整组检验没过怎样并排交代才不矛盾、不误导？11/18 用户点过头的主句（AGENTS.md“论文路线”）和这两轮的结果差在哪？
6. **下一步的优化建议。** 这是最重要的一部分。请给出你认为最值得做的两到四件事，按优先级排，每件写清：回答什么问题、怎么设计（对照、随机化在哪一层、主指标）、要多少组／多少小时／大约多少钱（这台 16 GB 的 Mac，每组约 15–35 分钟，每组约 $0.2–0.3；Haiku 账本 $109.76／$200）、最可能的失败方式、对论文的价值。请重新评估已排着的候选（不带停止工具的“早到对晚到”；事先写死入选规则在没参与选点的新配置上验证；整组全送对全不送——现在 scheduler 上在途同伴的效应很大，整组检验要多少组才有足够的把握）。也欢迎提方法本身的改进（不只是实验）。

## 硬性约束

- 只读。不修改、不新建、不删除仓库和运行现场里的任何文件；不 git add、不提交、不推送。你自己的脚本和临时文件只放在当前工作目录里。
- 分数现在可以读，但只限于：ANALYSIS.json，以及用脚本从运行现场 positions/*/grading/SCORE.json 和 positions/*/grading2/SCORE.json 里只取 rewards.reward 这一个数。grading、grading2 目录里的其他文件、positions/*/candidate、positions/*/actor 一律不打开；不读任何题目的测试和参考解；不读、不引用模型的私有思考。
- 不运行 colima、docker，不启动或停止任何虚拟机和容器，不调用任何模型 API，不读任何 key（~/.config/research-* 等，也不要读 haiku-5-5.toml 指向的 key 文件）。你自己的模拟每次不要超过两三分钟、不要并行开很多进程。
- 不读被排除的题（cleanup_followup_20261103/TASK_EXCLUSIONS.json 里列的）。
- 归档目录（99_compiled_archive、archive_ 开头的）不要进。10_rsiagent_self_improvement 下有三百多个子目录，只看上面列出的和它们直接导入的，不要全目录搜索。
- 可以跑离线测试：从 /Users/haitianzhu/Projects/Research/10_rsiagent_self_improvement 目录执行，TMPDIR 设成你的当前工作目录下的 tmp 子目录，命令是 `env -u CLINE_CELL -u BLINE_CELL -u LADDER_LEG TMPDIR=<你的当前工作目录>/tmp PYTHONDONTWRITEBYTECODE=1 /Volumes/Apple/ResearchRuntime/terminal-bench-v1/venv/bin/python -B -m pytest -q -p no:cacheprovider rsi_fline_v1_20261127`。
- Python 一律用 /Volumes/Apple/ResearchRuntime/terminal-bench-v1/venv/bin/python -B。

## 交付

用简体中文写一份报告，保存为当前工作目录下的 REPORT.md，并把同样的内容作为你的最后回复：

- 先给总的判断，一两句话：总结里的结论站不站得住。
- 然后按严重程度列发现。每条写清：问题是什么；证据（文件路径加行号，或你跑的命令和输出）；标注“已核实”“没有依据”“有争议”或“只是环境问题”；它是让结论失效、限制结论的范围，还是只是措辞；建议怎么处理（已经锁定和已经发布的文件不能改，需要更正就写应当另出怎样的更正）。
- 你独立重算的数字和总结里的数字并排列一张表。
- 第 5、6 两问单独成节，写得具体。
- 最后列出你没能核对的东西。
