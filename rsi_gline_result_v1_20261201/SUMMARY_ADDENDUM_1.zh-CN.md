# G 线总结的补充 1：轮末审查后的更正和补报

2026-12-01 写。[总结](SUMMARY.zh-CN.md)不改，更正都在这里。依据是 Astra、Neon 的轮末审查和 Claude 的逐条核对（[核对记录](../gline_endreview_check_v1_20261201/README.zh-CN.md)）。结论那一句和“正式轮不开”不变。

## 1. 更正

| 总结里的写法 | 更正 |
|---|---|
| 挪档：“low 上两组合计每组都做对至少 7 次的降到 none” | low 上有效组平均每组做对至少 7 次的降到 none，有效组全错的升到 medium。 |
| adaptive-rejection-sampler 第 2 组“2、3 不过（来源做错）”，“第 2 组的来源做错” | 第 2 组 8 次都做到时限，没有一次被检查员放行，所以没有来源、没有笔记（`no_note_reason` 是 `no source`）；其中 1 次原生评分做对。 |
| “custom-memory-heap-crash、hf-model-inference、cobol-modernization 都 8/8，降到 none 后仍是 6/7、8/8、8/8” | 降到 none 后：custom-memory-heap-crash 6/7（1 个位置未知）；cobol-modernization 两组都 8/8；hf-model-inference 两组都没跑完（第 1 组 5 个位置有分、都做对，顶替组 1 个有分、做对）。 |
| “中间那一段只碰到一次” | 五条门槛全过、又有已知在途做错的组只有一个：adaptive-rejection-sampler 第 1 组（在途 3 人全错）。 |
| Luna：“另有 6 笔被代理拒绝” | 5,001 笔**其中** 6 笔被代理拒绝（都在 hf-model-inference × none 顶替组被看守停下之后，没发出去、没花钱）。 |
| “一个位置的 Luna 请求两次被时限切断、记未知” | a4 的一笔请求被时限切断，重发一次又被切断，按规则不再重发、记未知；这个位置更早还有一笔被切断后重发成功。 |
| 中断记录“tb2 已停”一句写错 | 写错的有三处：`ABANDONED.json` 的 `reason` 和 `written_by` 都说 tb2 已停（其实一直开着），清理记录 `VM_SECURED_AFTER_ABANDON.json` 说“这一段没有评分”（其实 8 个位置里 5 个评过分）。更正在 `ABANDONED_CORRECTION.json`、`ABANDONED_CORRECTION_2.json`，原文件不改。 |
| prove-plus-comm：“按更正的分它在 low 上也是人人做对，属于‘太容易’那一头，G 线的结局不变” | 按更正的分它在 low 上是 8/8；照规则会降到 none 再筛，none 档没跑过，所以不能说它在 none 上也太容易。结局不变的理由是：就算它在 none 上入选，也只有 1 个配置，不够开正式轮。每个快照只评了一次，没有第二次评分。 |
| “以前各轮取过的 27 道题工作目录都是 `/app`”（设计补充 1、对照的说明、`LATE_ENVIRONMENT.json` 的同义写法） | 写得不准。查了本机 68 道题的副本，最后一行 `WORKDIR` 不是 `/app` 的，除了 Codex 线自己造的题和两个冒烟题，有 fix-git（`/app/personal-site`）和 sanitize-git-repo（`/app/dclm`）。两题的评分都用绝对路径，fix-git 在 C 线两次探查里 8/8、7/8，评分不受影响。九道 G 线候选里，最后一行 `WORKDIR` 不是 `/app` 的只有 prove-plus-comm。 |
| 逐点表的次序 | 表里把 hf-model-inference、mailman 放在了 caffe-cifar-10、cobol-modernization 前面。锁定的次序是 custom-memory-heap-crash、mteb-retrieve、extract-moves-from-video、prove-plus-comm、caffe-cifar-10、cobol-modernization、hf-model-inference、mailman、adaptive-rejection-sampler。不影响任何判定。 |

## 2. 补报

- **第 0 步**：九道都过（`STAGE0.json`）。
- **坏组里已评分的位置**（总结表里写成“—”的）：mteb-retrieve 第 1 组 7 个有分、做对 1 个；顶替组 6 个有分、做对 1 个；hf-model-inference × none 第 1 组 5 个有分、都做对；顶替组 1 个有分、做对。连同干净组，160 个位置里 146 个有分。
- **custom-memory-heap-crash × none 的门槛 4**：其余 7 个位置两次评分都相同（6 个做对、1 个做错），门槛 4 不过只是因为 a4 没有分、配不成对。
- **Luna 的未知和重发分开报**：按预留记的 10 笔里，3 笔是位置上的未知、没有重发（mteb-retrieve 第 1 组、custom-memory-heap-crash × none、hf-model-inference × none 第 1 组各 1）；7 笔是失败后按规则重发、失败的那一笔按预留记（custom-memory-heap-crash × low 第 1 组 1、mteb-retrieve 第 1 组 1、custom-memory-heap-crash × none 3、hf-model-inference × none 顶替组 2）。Haiku 没有重发、没有未知。
- **token**：Luna 1.69 亿（失败的那几笔按输入上界计；按最大可能值计是 1.70 亿），Haiku 7,715 万。

## 3. “事后的描述”一节改写

- 能用的点大多落在两头：在 low 上要么人人做对（custom-memory-heap-crash、hf-model-inference、cobol-modernization），要么没人做对（extract-moves-from-video、caffe-cifar-10，medium 上也是），见第 1 节的更正。
- 0/14 不只是难度的事，至少还混着三样：环境和基础设施的折损（prove-plus-comm 的工作目录、mteb-retrieve 两次基础设施、hf-model-inference × none 一次会话中断和一次内存看守硬停）；门槛本身（同一点两组都要过；只有全错才升档，1/8 的 adaptive-rejection-sampler 不挪；一个位置未知就过不了门槛 1）；检查员花费和评分稳不稳（custom-memory-heap-crash、cobol-modernization、mailman）。
- 9 道是按四条规则筛剩下的池子，只有次序是随机的；同一道题跨档重复。所以 0/14 不能拿来估这类配置在题库里占多少。C 线两批探查的情形相近，只能当定性的参照。
- 这些都是事后看到的，没有为它事先定检验。

## 4. 两位给的“最多能写的一句话”

两位的意思几乎相同（原文见两份报告），Claude 同意。合起来是：

> 在看过以前成绩之后选定的两个配置上（scheduler × low、largest-eigenval × low；Luna low 作答、Haiku high 检查、不带停止工具），笔记落板时还在做的 117 个同伴在组内随机分配，分到下一次请求送达的一边比这次尝试不送的一边原生评分做对率高 38 个百分点（两题等权，96.0% 对 58.2%；单点站得稳的是 scheduler），在这套有检查员、有时限的做法下，从落板到结束的时间是 0.35 倍（几何平均）；整组 8 次的总成绩和总用时，B 线、D 线事先定的检验都没测出差别；这个效应在按事先写死的规则选出的新配置上是否还在，G 线没能检验（0 个配置入选）。

不能写的：

- 11/18 的主句（“练完同样的 8 次尝试用时更少、做对更多”）；
- 早到胜过晚到（比的是这次尝试送和全程不送）；
- 读了笔记就算得更快（时间离不开时限和检查员：不送一边的剩余时间 59%–82% 来自做到时限的人）；
- 能推广到新题或一般配置，或者反过来说新配置上没有这个效应；
- “随机新题大多两极”；
- 跨轮次把差别归到停止工具上，或把某一轮的 p 当成整条路线的误报率。

## 5. 采纳到以后设计的三条

1. 程序判不出单一起因的混合故障，默认不顶替；如果保留“Claude 判定”文件，代码要核判定的提交早于这一组读分，并附所据现场的哈希（Neon、Astra）。G 线这一次的先后可以查到：判定提交在 14:35:07，这一组的公开审查和判定在 14:35:28 写出。
2. 中断记录由程序按包里的配置采集虚拟机、容器和评分的状态，不手填；驱动默认和会话脱钩（Neon）。
3. 未知位置只豁免“位置封存在不在”，送达审计照做（Neon）。
