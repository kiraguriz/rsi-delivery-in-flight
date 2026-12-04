# 给 H 线轮末审查的背景（Claude 写，2026-12-04）

## 研究在问什么

多个 agent 并行练同一道题（Terminal-Bench 2.0），谁先做成，就由写手把做法写成笔记。问题是：笔记什么时候送到同伴手里有没有用。用户 12/02 定了论文按窄句写，就是 F 线那一句：在看过以前成绩后选定的两个配置上，笔记落板时还在做的 117 个同伴组内随机分配，分到送达的一边做对率高 38 个百分点，从落板到结束 0.35 倍；整组的总成绩 B、D 线没测出差别；新配置上 G 线没能检验。见 context/ 下 F、G 的总结、补充 1 和 G 的轮末核对。

## H 线

- **来历**：用户问按新题目还要不要实验，Claude 答不必，列了三件可做的。用户答“1和2都可以试试。换模型可以换那个Muse 我之前说可以跟Haiku互相换的那个模型”。
- **做法**：Muse Ember 换掉 Luna，当执行者和写手；检查员仍是 Haiku high。做法照 F 线，入选照 G 线，候选池 39 道。
- **材料**：
  - 设计第 4 稿：DESIGN_H.zh-CN.md。第 2 稿和运行包各审过一次，核对记录在 context/H_*_CHECK。
  - 运行包：pkg/。DELIVERY_REPORT、FIX_SCREEN_1/2/3、SCREEN_RULINGS.json 记了开跑后的改动和判定。
  - 试跑：context/H_TRIAL_SUMMARY（开发数据）。
- **筛查**：12/02 15:33 开跑，12/04 00:24 正常结束。43 个点、62 个组，只有 regex-log × low 入选，按规则正式轮不开。各组的公开审查、读分记录和判定在 pkg/results/hs-*/，汇总在 pkg/results/SELECTION.json，驱动日志是 context/screen-driver.log。
- **其他材料**：
  - 逐步记录：PROGRESS_H.zh-CN.md（新的在上）。
  - 账本：ledger_*_hline.csv 是 H 线的请求，不含回执；ledger_*_releases.csv 是名额释放记录。
  - 研究底线：RESEARCH_RULES.zh-CN.md。
  - 结果总结：SUMMARY_H.zh-CN.md。

这一轮的分已经读过（每组先锁定公开记录，再由程序读分），轮末审查可以看分。

## 想请你们特别看的

1. **总结的数字和写法**：对着原始记录重算一遍，找写错、漏报、说过头的地方。“事后的描述”一节尤其要看。
2. **开跑后的处理**，是否符合设计和研究底线，有没有让 Claude 事后挑结果的空间：
   - 三处我们自己的代码故障：修复后判 infra，各顶替一次；
   - mteb-retrieve：混合故障，Claude 判 task；
   - make-mips-interpreter：组撞上 token 看守，算 task；
   - 检查员的 4 笔未知请求：由 Claude 手动释放；
   - 外置盘停机；
   - 看守的空档。
3. **对整个研究的意义**：H 线的结果改不改论文的主句和写法？论文里该怎么写这一轮？下一步还值不值得做什么？
