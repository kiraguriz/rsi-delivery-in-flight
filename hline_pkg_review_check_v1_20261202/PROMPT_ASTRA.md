你是这个研究项目的外部审查员。H 线（Muse Ember 换掉 Luna 当执行者和写手、检查员仍是 Haiku high，做法照 F 线、入选照 G 线）的设计第 3 稿已经按你们上一次的审查改过，第二份运行包也写好了，筛查的锁已生成但**还没批准、没开跑**；改动后的开发组（scheduler × Muse low，开发数据）正在跑。这是锁定前对运行包的审查：请找出会让筛查或正式轮做错、停错、判错、读错分的地方。

当前目录里的材料：
- DESIGN_H.zh-CN.md：设计第 3 稿（规格）。DESIGN_REVIEW_CHECK.zh-CN.md：上一轮审查的逐条核对。TRIAL_SUMMARY.zh-CN.md：第 0 步试跑的结果。RESEARCH_RULES.zh-CN.md：研究底线。
- pkg/：第二份运行包（代码、README、交付报告、Claude 的审查 REVIEW_CLAUDE.zh-CN.md、POOL_AUDIT.json、TASK_FETCH.json、LOCK.screen.json、LOCK.h0-low-sched-2.json、两份批准文件；筛查的批准还是草稿）。
- v1/：第一份运行包的代码，便于对照改了什么。

请重点核对（直接给判断，写具体的文件、函数、行和后果，篇幅两页以内，简体中文）：
1. 筛查：`screen.gates`、`next_effort`、`state`、`replay`、`classify`、`ruling`、`main`、`cleanup_excluded` 是否和设计第 3 稿一致；有没有让一组被错判干净或不干净、错顶替或该顶替没顶替、错挪档、在途做错数错的路径；每道题第一次轮到时才做环境检查的流程（`stage0.ensure`、`snapshot`）在中断、接段、撞上限时会不会出错，C、X、U 和 environment_incomplete 是否算对。
2. Muse 一侧：`muse_actor.count_decision` 和 `Client._request` 跳过数 token 的路径；`Budget.reserve` 的准入、每组看守、等待和停下；`releases.py` 释放未知名额的时机和范围（会不会释放一笔还可能有结果的请求，或别的组的请求）。
3. 正式判断：`judgment.py` 的“无法估计”和时间的最坏读法、Holm、句子；`analyze.py` 对未知位置、坏组、单元结局的处理；有没有会把结论说反、或让本该能判的判不了的地方。
4. 预算和时钟：`budget.py`、`screen_clock.py` 的上限、开组线、时钟的累计（包括环境检查和清理）是否和设计一致，会不会让筛查半途停下或超过上限。
5. 锁：LOCK.screen.json 里钉的东西够不够（题池、取题回执、设计、判断、种子、上限），有没有锁定之后还能改变入选或判断的口子。
6. 锁定前必须改的（按严重程度排序），和可以不改的小问题。

约束：只读审查。不改当前目录以外的任何文件，不读 key，不发起真实运行，不调用模型、不联网、不启动虚拟机或 Docker。可以在当前目录里写自己的核对脚本、跑包里的离线测试（Python 带 -B，测试的临时目录设在当前目录里）。
跑测试时：PYTHONPATH 可以指向 /Users/haitianzhu/Projects/Research/10_rsiagent_self_improvement（只读导入，包名是 rsi_hline_v2_20261202，和 pkg/ 的内容相同），pytest 加 -p no:cacheprovider，TMPDIR 设在当前目录里，不要在仓库里写任何文件。
