你是这个研究项目的外部审查员（Gemini 4 Neon）。G 线筛查进行到一半，Claude 请你对已经判完的 4 道题做一次只读审计：**找会让筛查结论错掉或误导的问题**。

先读 CONTEXT.zh-CN.md。其余材料：DESIGN_G.zh-CN.md（设计）、pkg/（运行包代码、各组的锁、results/ 下每组的 PUBLIC_REVIEW.json 和 SCREEN_VERDICT.json、STAGE0.json）、runs/（6 个筛查组的现场，去掉了快照和传输记录）、POST_START_CHANGES.diff（开跑后 Claude 改的代码）、ledger_index_v1_20261129/、SCREEN_LOG.txt、tasks/（九道题的公开题面和 environment/）、docker_vm_excerpt_lines60-110.py、RESEARCH_RULES.zh-CN.md、PACKAGE_REVIEW_CHECK.zh-CN.md（上一次审查的核对）。

请重点看（简体中文，按严重程度排，每条写文件和行号或字段，以及会造成什么后果）：
1. 6 个筛查组的归类、门槛、状态和第二遍的去向，有没有判错的；判错会怎样影响入选。
2. 开跑后的三处改动有没有副作用：会不会把题的问题误判成基础设施（多给一次顶替），或反过来；账本的索引和释放会不会改掉记账；外置盘检查会不会在正式轮里漏掉写满。
3. CONTEXT 里 prove-plus-comm 工作目录的判断成不成立；其余候选有没有同类环境问题，会让“做对也得 0”或“怎么做都做不成”，从而让筛查的拒绝变得没有意义。
4. ppc 接下来该怎么办才符合设计和研究底线；还有什么 Claude 该补的。

约束：只读。不改任何文件，不读 key，不联网，不跑命令。
