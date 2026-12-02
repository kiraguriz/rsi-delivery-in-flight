# 给轮末审查的背景（Claude 写，2026-12-01）

## 研究在问什么

多个 agent 并行练同一道题（Terminal-Bench 2.0，执行者 GPT-6 Luna，检查员 Claude Haiku 5.5），谁先做成就由写手把做法写成笔记。问题是：笔记**什么时候送到**同伴手里有没有用。11/18 用户点过头的主句是“马上送给还在做的同伴，和只留给之后才开始的同伴相比，练完同样的 8 次尝试用时更少、做对更多”。主句和论文现在都放着，等实验结果由用户定。

## 到 F 线为止

- B 线、D 线：整组 8 次的总数上，在途送达对只给新开始的，事先定的检验都没过（每组 +0.63 次 p=0.079；+0.51 次 p=0.24）。
- C 线：2×2（带不带停止工具）的猜想没成立。
- E 线：组内随机，笔记落板时在途的同伴，分到送的做对更多（三个点，题等权差 0.44）；收尾更快没过。轮末审查后：只看做到一半的同伴差 0.34，站得稳的是两个点。
- F 线：不带停止工具，两个点（scheduler × low、largest-eigenval × low），两项都过（做对差 0.38，收尾 0.35 倍）；但这两个点是看过 E 线两边的成绩后选的，站得稳的是 scheduler（反复用过的开发题）。见 context/ 下 F 的总结和补充。
- 两位在 F 线轮末都建议：事先写死入选规则，在没参与选点的新配置上照 F 线验证。这就是 G 线。

## G 线

设计 DESIGN_G.zh-CN.md（补充 1），运行包 pkg/（交付报告末尾是开跑后的全部改动），结果总结 SUMMARY_G.zh-CN.md。筛查做完：14 个点，0 个入选，正式轮不开。各组的公开审查和判定在 pkg/results/。

中段审计（你们两位 11/29 中午做的）的核对在 context/MID_AUDIT_CHECK.zh-CN.md。那之后的事：

1. custom-memory-heap-crash × none：一个位置结果未知，程序认成“送达审计没过”而停；补了判断（POST_MIDAUDIT_CHANGES.diff 的 evidence.py 部分）。
2. hf-model-inference × none 第 1 组：启动筛查的 Claude Code 会话结束，驱动和运行进程随之结束。12/01 Claude 写了 ABANDONED.json（起因记为驱动异常），释放一笔挂着的 Luna 请求。ABANDONED.json 里“tb2 已停”一句是错的（Claude 没带 LIMA_HOME 查，看到的是旧配置），更正在 ABANDONED_CORRECTION.json；下一组开跑检查因此拒绝开跑（runs/hfmi2_first_admission_*.json），Claude 随后删了遗留容器、停了 tb2（VM_SECURED_AFTER_ABANDON.json）。
3. hf-model-inference × none 顶替组：内存看守硬停（guest_full_PSI_above_10），程序判不出单一起因，Claude 判为题自己的问题（pkg/SCREEN_RULINGS.json；读这份判定的代码在 diff 的 screen.py 部分）。
4. prove-plus-comm 的不调用模型的评分对照：ppc_control/。

账本里 G 线的请求（不含回执）在 ledger_*_gline.csv。研究底线在 RESEARCH_RULES.zh-CN.md。这一轮的分已经读过（每组锁定公开记录后由程序读），轮末审查可以看分。
