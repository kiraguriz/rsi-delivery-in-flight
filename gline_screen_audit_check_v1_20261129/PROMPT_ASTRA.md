你是这个研究项目的外部审查员、也是 G 线运行包的实现者（GPT 6.2 Astra）。G 线筛查进行到一半，Claude 请你对已经判完的 4 道题做一次**只读审计**，看它们的判定从头到尾对不对。

先读 CONTEXT.zh-CN.md。其余材料：DESIGN_G.zh-CN.md（设计）、pkg/（运行包，含各组的锁 LOCK.gs-low-*.json、results/ 下每组的 PUBLIC_REVIEW.json 和 SCREEN_VERDICT.json、STAGE0.json）、runs/（6 个筛查组的现场，去掉了快照和传输记录）、POST_START_CHANGES.diff、ledger_index_v1_20261129/、SCREEN_LOG.txt、tasks/（九道题的公开题面和 environment/）、docker_vm_excerpt_lines60-110.py、RESEARCH_RULES.zh-CN.md、PACKAGE_REVIEW_CHECK.zh-CN.md。

请做（简体中文，一页半以内，写具体的文件和行号或字段）：
1. 对 6 个筛查组逐个从现场的原始记录**独立重算**：归类（clean/infra/task…）、五条门槛各自过没过、在途人数和在途做错人数、组的状态、第二遍往哪挪。和 SCREEN_VERDICT.json 对不上的列出来；都对上就写“对上”。
2. 开跑后的三处改动：是否正确；是否改变了任何锁定的规则或任何一组的判定；mteb-1 那一笔的释放是否符合研究底线（未知不重发、花费按预留记）。
3. 核对 CONTEXT 里 prove-plus-comm 工作目录的判断：成不成立；ppc 的 8 个位置里有几个其实做对了（只能从对话和公开记录判断，写清依据）；其余 8 道候选里还有没有同类会让“做对也得 0”或“怎么做都做不成”的环境问题（工作目录、网络、资产、权限、资源上限等），只用 tasks/ 和现场能看到的东西。
4. 按设计和研究底线，ppc 接下来该怎么办（照锁定的规则让它在 medium 上再筛、还是别的做法），写理由；你觉得 Claude 需要改的地方。

约束：只读审计。不改当前目录以外的任何文件，不读 key，不联网，不运行 colima/docker，不发模型请求。可以在当前目录里写自己的核对脚本并运行（只用本目录的材料）。
