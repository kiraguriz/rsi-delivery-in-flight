**总判断**：第 4 稿的骨架已经严格按 12/02 定下的窄主句重写，第 4–8 节主体相当克制，但**摘要、引言（含表 1）和第 9 节结论**在收束口径时多处滑回了过宽或与正文自相矛盾的表述，同时第 3.5、3.7、4.2、5.4、6 节存在若干与材料 B 设计/补充或上下文对不上的细节错漏，需全部对齐后再定稿。

---

### 1. 说过头的地方

以下按章节顺序逐条列出（凡仅凭本提示材料无法验证的外部事实已标“没核实”）。

#### 摘要（Abstract）

1. **原句**：`"We change one thing at a time, fix every rule before scores are read, and lock the public record before grading."`
   - **为什么过头**：三处均过头，且与第 3.4、3.7、3.10、4.4、8 节自相矛盾：
     1. Round 4 到 Round 5 同时改了停止工具、补位规则、入组对象、统计量和点集（4.4 节）；与原版 RSIAgent 的对比也同时变了多处（7.2 节），并非全程“每次只改一件事”。
     2. 并非“每条规则都在读分前定死”：Round 2 的写手检查是在读完探查分数后改的（未事先批准），Round 2 第一道题也在第二批前读过分，带原版的两格在实践用时可见时改过规则（3.4、3.7、5.2、8 节）。
     3. 公开记录是在**读分前**锁定（3.9、3.10 节及 F/G 线设计），不是在**评分前**（`before grading`）；G 线补充 1 第 1 节明确记录了中断时 8 个位置已有 5 个评过分。
   - **改法**：改为 `"Within each controlled comparison we isolate one factor; inside the formal rounds we commit rules before reading scores (with two documented mid-study changes) and lock public records before reading grades."`

2. **原句**：`"In the last two of six rounds, the peers still working when a note became ready were split at random, inside their group, into those that receive the note with their next request and those that do not receive it in this attempt."`
   - **为什么过头/失准**：
     1. 事实错误：六轮里做组内随机的是 **Round 4 和 Round 5**，不是“最后两轮”（Round 6 是筛查轮，未开正式轮）。
     2. 违背 E 线补充 1 第 2 节口径：被随机分的是“**分到**下一次请求送达”（`assigned to receive`），不是实际收到（Round 4 有 9/69、Round 5 有 6/58 没等到下一次请求就结束了）。
   - **改法**：将 `"In the last two of six rounds"` 改为 `"In Rounds 4 and 5 of six"`，将 `"those that receive"` 改为 `"those assigned to receive"`。

3. **原句**：`"On two configurations chosen after earlier results had been seen, without a stop tool, of 117 randomized peers those assigned to receive the note were right 38 percentage points more often by the first native grade (96.0% against 58.2%, tasks weighted equally; 95% interval 25–51), and under a procedure with a Checker and a time limit they took 0.35 times as long from the note to the end of their attempt (0.28–0.44)."`
   - **为什么过头**：对照材料 B 主句与“不能写的”清单（不得暗示两个配置各自有效），这里未注明**单点做对率差站得稳的只有开发题 `scheduler`**（`largest-eigenval` 单点 +20 个百分点，p = 0.088），也未注明 0.35 是两点的几何平均，读者易误以为两题各自有效。
   - **改法**：在括号内补上 `standing alone only on the development task, scheduler`，并在 0.35 后加 `(geometric mean; 0.28–0.44)`。

4. **原句**：`"With a stop tool, on three configurations, the difference in successes was 44 points and a difference in time was not confirmed."`
   - **为什么过头**：漏掉 E 线补充 1 第 4 节的三项关键限定——这三个配置同样是看以前成绩后选的；约四分之一（31/133）同伴是落板前几秒刚补位的新尝试（只看做到一半的是 +34 个百分点，且仅由其中两个点支撑）；另把比例差写成 `difference in successes` 易与后句整组“成功次数”混淆。
   - **改法**：改为 `"With a stop tool, on three similarly selected configurations, the share right was 44 percentage points higher (+34 points after the fact among peers already partway through, carried by two of the three), and a difference in time was not confirmed."`

5. **原句**：`"On whole groups of eight attempts, two rounds with tests fixed in advance detected no difference (0.63 and 0.51 more successes per group; p = 0.079 and 0.24)."`
   - **为什么过头**：Round 1 的主检验有 3 项并做 Holm 校正，表 1 和表 6 的正式判定值是 **Holm p = 0.24**，此处只报未校正的 `p = 0.079` 会制造“接近显著”的假象；且漏报 Round 1 整组时间比为 1.01（主句要求同时提整组总成绩和总用时均未测出差别）。
   - **改法**：改为 `"(time ratio 1.01 in Round 1; +0.63 and +0.51 successes per group, Holm p = 0.24 and p = 0.24)"`。

6. **原句**：`"Against a local port of RSIAgent, our groups used 11–17% of the practice time and 29–38% of the tokens in two cells, a gap that comes mostly from what is practised and not from timing."`
   - **为什么过头**：只报成本大胜，漏掉第二格（`sparql × max`）按锁定规则判为**考试少于原版**（23/24 对 12/12，且无记忆考试已触顶、原版仅完成 3/11 块），属片面报喜；另第 7.2 节说明差距来自“练什么、写什么、停止工具等诸多差异”，不只是 `what is practised`。
   - **改法**：补上 `"with no fewer post-practice exams right in one cell and fewer by the locked rule in the other (at ceiling)"`，并将后半句改为 `"a gap that comes mostly from what is practised and written (and other system differences), not from timing."`

---

#### 引言与表 1（Section 1）

7. **原句**（第 3 段）：`"The schedule saved time: not waiting for the wave took 0.78 of the time of wave-synchronous practice."` 与要点 6：`"The schedule saves time. On three screened tasks, the asynchronous procedure took 0.78 of the time of wave-synchronous practice, with no difference detected in successes or tokens. This saving belongs to the schedule."`
   - **为什么过头**：两处拔高。第一，0.78 是 Round 1 里**主检验族之外**的计划内次要对比（`in flight / wave`），且三道题里有两道曾用于先前实验，不宜用一般现在时写成普适结论 `"The schedule saves time"`。第二，`0.78`（成功次数 −0.17）是在**开启在途送达**的组上测的；纯换排法不开在途送达（`new only / wave`，事后计算，表 7）用时 0.76 倍，但描述性显示每组少对 **0.79 次（−1.46 到 −0.13）**——直接把“0.78 且没丢成绩”全归功于排法不够严谨。
   - **改法**：改为过去时并注明属 Round 1 主检验族之外的对比，且明确是**用时**节省属于排法（`the time saving belongs to the schedule`），同时点明不送在途的 `new only` 相对按波同步在描述上少对 0.79 次。

8. **原句**（第 4 段）：`"The other five attempts of the group start either before any note exists or after it, and they are the same under both procedures."` 及 `"The last rounds therefore measure the peers directly. ... One half receives the note with its next model request."`
   - **为什么过头/不准**：
     1. 逻辑错误：在途的约 3 人**也是**在笔记存在前开始的，其余约 5 人应是“笔记落板前已**结束**的（含来源）+ 落板后才**开始**的”。
     2. 过头：落板后才开始的尝试在两种做法下名义上都带笔记开始，但受前面在途同伴收尾快慢与机器/名额负载影响，并非必然“完全相同”（与 4.4 节干扰讨论冲突）。
     3. `"The last rounds"` 应明确为 `"Rounds 4 and 5"`；`"receives"` 应改为 `"is assigned to receive"`。
   - **改法**：改为 `"The other five attempts either ended before the note was ready (identically distributed by construction) or started after it with the note in hand."` 并修正 `"Rounds 4 and 5"` 与 `"is assigned to receive"`。

9. **原句**（第 5 段）：`"Rules, the sentence for every outcome, and the minimum numbers were fixed before scores were read in every round. Public records (...) were locked before grading was opened, and every started position is reported. Table 1 lists every judgment fixed in advance and how it came out."`
   - **为什么过头**：同摘要第 1 条——Round 2 存在读分后改写手检查及分批读分，且表 1 包含的 `port` 两行被第 8 节明确归为**非严格验证性**（`not strictly confirmatory`，运行中可见用时时改过规则、按需放宽上限）；`"before grading was opened"` 同样应为 `"before scores were read"`；表 1 也没列出表 10 中早期的锁定检验，称 `"every judgment fixed in advance"` 与正文不一致。
   - **改法**：写明 `"except for the two mid-study rule changes documented in 3.10 and 8"`，改 `"before grading was opened"` 为 `"before scores were read"`，表 1 标题与脚注注明 `port` 两格为系统对照且非严格验证性（并说明 Round 2 的交互检验与“仅新题”规则见 5.2 节）。

10. **原句**（表 1 第 6 行、要点 5 及第 6 节首段）：`"9 tasks never run"` / `"nine tasks we had never run"` / `"Nine tasks we had never run passed step 0."`
    - **为什么过头**：违背 G 线设计“候选从哪来”的明文要求：`"结论：写作‘在已核的记录里没有见到 Luna 做过这 9 道’"`，因为 11/03 之前（MiniMax、Kimi 时期）的旧配置没有逐一核查是否跑过这些题。
    - **改法**：统一改为 `"9 tasks not previously run by Luna (in audited records)"`（表 1 可简写 `"9 tasks not run by Luna"` 并在注或 3.7 节写明“已核记录”）。

11. **原句**（引言要点 1 标题、要点 4 标题及正文）：
    - 要点 1：`**Peers that receive the note do better.**`
    - 要点 4：`**Whole groups showed no difference.** Two rounds with tests fixed in advance detected no difference in successes or time per group of eight.`
    - **为什么过头**：
      1. 要点 1 标题用 `receive` 而非 `assigned to receive`，且未加范围限定（“在选定的两个配置上”），读起来像一般规律。
      2. 要点 4 标题 `"showed no difference"` 接近断言“无差异”，过强；正文称“两轮事先定检验均未测出成功次数或时间差异”不准——**Round 3 只检验了成功次数，并未对时间做事先锁定检验**（3.6、5.3 节）。
    - **改法**：要点 1 标题改为 `**Assigned peers did better on two selected configurations.**`；要点 4 标题改为 `**No difference was detected on whole groups.**`，正文写明 Round 1 未测出时间/成功次数/token 差异，Round 3 未测出成功次数差异。

12. **原句**（引言要点 5 及第 6 节第 1 条）：`"Most points were either solved by every attempt or by none; environment faults, the gates themselves and grading instability took the rest."`（第 6 节：`"Most points were solved by every attempt (custom-memory-heap-crash, hf-model-inference, cobol-modernization at low) or by none (extract-moves-from-video, caffe-cifar-10 at low and medium)."`）
    - **为什么过头/失准**：
      1. 接近材料 B“不能写的”红线（`“随机新题大多两极”；0/14 拿来估比例`）。G 线补充 1 第 3 节严格限定的是**“能用的点大多落在两头”**，而不是 14 个点整体。
      2. 第 6 节括号里漏列了 `cobol-modernization` 的 `none` 档（8/8、8/8），导致括号内只列了 7/14 个点（恰好一半，连 `Most` 都不满足！）。加上 `cobol-modernization × none` 后为 8/14（可用点里 8/11）。
      3. 引言要点 5 漏提“无来源”（`adaptive-rejection-sampler` 第 2 组）和检查员费用。
    - **改法**：按 G 线补充 1 第 3 节改为 `"Most of the usable points were solved by every attempt (custom-memory-heap-crash and hf-model-inference at low, cobol-modernization at low and none) or by none (extract-moves-from-video and caffe-cifar-10 at low and medium); environment and infrastructure faults, no source, the gates (including Checker cost) and grading instability accounted for the rest—a description of this pool, not a benchmark rate."`

13. **原句**（引言 DeLM/AgentRadio 段末句）：`"We find a benefit at the level of the attempts that receive it, and none detected at the level of the group."`
    - **为什么过头**：完全剥离了“看过以前成绩后选定的配置”“分到送达而非实际读到”“未能在新配置上检验”这三项核心限定，且用 `receive it` 违背 E 线补充 1 口径。
    - **改法**：改为 `"On the selected configurations where we randomized peers inside their groups, we find a benefit at the level of the peers assigned to receive it, while detecting none at the level of whole groups—and leaving new configurations untested."`

14. **原句**（引言贡献 2、3 及末段）：
    - 贡献 2：`"detects an effect that whole-group comparisons of the same procedures did not"`
    - 贡献 3：`"six rounds with rules fixed in advance"`
    - 末段：`"The positive result holds on two configurations chosen after earlier results were seen (three with the stop tool)"`
    - **为什么过头**：
      1. 贡献 2 的 `"of the same procedures"` 不准确：整组未测出的 Round 1、3 都**带停止工具且不等写手**，且测的是不同点集（不含开发题 `scheduler`）；而两项都过的 Round 5 **不带停止工具、等写手 60 秒**，且测的就是包含 `scheduler` 的两点；此外组内分半随机与整组全送/全不送的估计量也不同（4.4 节）。
      2. 贡献 3 同样忽略了 Round 2 读分后改写手规则与 Round 4 读公开结局后补保守核对。
      3. 末段 `"holds on two configurations ... (three with the stop tool)"` 易被读成“在这两个/三个配置上各自成立”，踩到材料 B“不能写的”红线（`三个（或两个）配置各自有效`）。
    - **改法**：贡献 2 删去 `"of the same procedures"`，改为 `"detects a peer-level effect where whole-group tests in earlier rounds detected none"`；贡献 3 改为 `"six rounds with pre-committed rules (and documented exceptions)"`；末段改为 `"The positive result is a pooled effect over two configurations chosen after earlier results were seen (three with the stop tool), driven on accuracy primarily by the development task scheduler (and largest-eigenval among partway-through peers in Round 4)..."`

---

#### 第 4–6 节（RESULTS.en.md）

15. **原句**（4.1 节第 3 段）：`"Its time ratio, 0.51, is clear on its own (p = 0.00004)."`
    - **为什么略过头**：F 线设计明确“单点只报不判”，`"is clear on its own"` 略带判定口气（尽管下句补了只报不判）。
    - **改法**：改为 `"Its time ratio, 0.51, is small on its own (descriptive single-point p = 0.00004)."`

16. **原句**（4.2 节第 2 段）：`"The points disagree on time: on largest-eigenval hold peers gave up early, so their attempts were short and wrong."`
    - **为什么过头/片面**：F 线补充 1 第 2 节明确纠正过：“E 线时间那一步没过的原因**不只是** `largest-eigenval` 上不送的人早早放弃，还有锁定的统计量比的是两边剩余秒数**之和**、两边人数不等（69 对 64）”。4.2 节只写了前者、完全没提后者，会导致读者无法理解表 1/表 5 里 95% 区间 `0.53–0.94` 为何与锁定 `p = 0.109` 矛盾。
    - **改法**：按 E 线补充 1 第 2 节补写两句：一是 9 个奇数人组里 7 个把多出 1 人分给送边（69 对 64），锁定统计量比的是剩余秒数之和，人数多的一边和偏大；二是表 5 的 `0.53–0.94` 是按组重抽的平均数之比区间，对应的是固定组人数核对的量（p = 0.023），与锁定检验不是同一个量。

17. **原句**（4.2 节第 3 段）：`"31 of the 133 peers had been refilled into the source's slot 5 to 24 s before the note was ready, while the Writer was still writing."`
    - **为什么失准**：违背 F 线补充 1 第 6 节更正。这 31 人是按“落板时开始不到 25 秒”划出的，其中 `largest-eigenval` 第 1 组的 `b01-sp-a6`（不送）比来源结束**早 9.30 秒**就已经开始，并非来源结束后才补位。
    - **改法**：改为 `"31 of the 133 peers had started 5 to 24 s before the note was ready (30 of them refilled into the source's slot while the Writer was still writing, and 1 started 9.3 s before the source ended)."`（4.4 节引用 `4 of 11` 时同步注一句按 `< 25 s` 口径，严格按来源结束前为 `4 of 12`）。

18. **原句**（5.1 节）：`"Since delivery alone changes the time by 1.01, the saving belongs to the schedule"`
    - **为什么略过头**：同引言第 7 条，应明确是**用时**节省（`the time saving`），以免抹平下句 `new only / wave` 少对 0.79 次的描述性损失。
    - **改法**：将 `"the saving"` 改为 `"the time saving"`。

19. **原句**（5.4 节第 1 条与第 3 条）：
    - 第 1 条：`"The other attempts are the same under both procedures, and they carry the group-to-group variation."`
    - 第 3 条：`"In Rounds 4 and 5, 77 of 79 groups with a note had a right source by the first grade or flipped to right by the second."`
    - **为什么过头**：
      1. 第 1 条直接否定 4.4 节的干扰限制（落板后开始的尝试会受名额释放时点和机器负载影响）。
      2. 第 3 条用“首次评对 **或** 第二次翻对”的单边并集把比例拉高到 `77/79`，却忽略了 F 线补充 1 第 5 节指出的反向翻转（Round 5 另有 3 个来源第 10、16、17 组从对翻错），且踢掉了 Round 4 两个无笔记干净组，与前句 Round 3 按首次评分且含无笔记组算出的 `16/54` 口径不对等。
    - **改法**：第 1 条改为 `"Attempts that ended before the note was ready are identically distributed, and attempts starting after it begin with the note (up to timing and load shifts)"`；第 3 条改用对称的首次评分口径：`74 of 79` 个有笔记组来源首次评对（Round 4 为 38/39 且另有 2 个干净组无笔记，Round 5 为 36/40，且 Round 5 的 `largest-eigenval` 两次评分各有 4 个来源评错、仅 1 个两次皆错）。

---

#### 第 8 节局限（Section 8）

20. **原句**（Conduct of the runs 第 2 条）：`"Repairs were made between legs of a run (Appendix A). In the six rounds they were made before any score of the round was read."`
    - **为什么过头/与正文矛盾**：Round 2 的写手检查修补明确是在读完探查分数且读完第一道题（`largest-eigenval`）正式轮分数**之后**做的（3.4、3.6、3.7、5.2 节及第 8 节 "Choices along the way" 均已承认）。这里说“六轮里的修补都在读分前做”直接打脸前文。
    - **改法**：改为 `"In the six rounds, infrastructure repairs were made before any score of the round was read, except for the Round 2 Writer-check change noted above."`

21. **原句**（What the positive result covers 第 2 条）：`"in a group where about half of the peers receive the note"`
    - **为什么略不准**：改为 `"are assigned to receive the note"`，保持全篇与 E 线补充 1 口径一致。

---

#### 第 9 节结论（Section 9）

第 9 节是全篇**回弹过头最集中**的一节，几乎逐句需要收紧：

22. **原句**（第 1 句）：`"When several agents practise the same task in parallel and one succeeds, handing its recipe to the peers still at work changed what happened to those peers on the configurations where we measured it with peers randomized inside their groups: they were right far more often, and under our Checker and time limit they ended much sooner."`
    - **为什么过头**：连踩四条红线：
      1. **把 Round 4 混进了“收尾更快”**：做组内随机的包括 Round 4（带停止工具，3 配置）和 Round 5（不带停止工具，2 配置），而 Round 4 的时间检验**没过**（p = 0.109），不能统称“在所有做组内随机的配置上都结束得快得多”。
      2. **丢掉了“看过以前成绩后选定（含开发题）”**：只写 `"on the configurations where we measured it"` 抹掉了事后选点这一核心前提。
      3. **丢掉了“单点仅部分站稳”**：易被读成这几个配置各自有效。
      4. **用 `"handing its recipe"` 丢掉了“分配（非实际读到）”和“对比全程不送（非早晚）”以及单模型/同题复用范围**。
    - **改法**：拆分 Round 5 与 Round 4，重写为：`"On two configurations chosen after earlier results had been seen (without a stop tool, one Actor and one Checker model, same-task reuse), assigning peers still at work to receive the note with their next request raised their share right by 38 percentage points (standing alone only on the development task, scheduler) and cut their time to attempt end to 0.35× under our Checker and time limit. On three similarly selected configurations with a stop tool, the assigned share right was 44 points higher (34 points among peers partway through, carried by two points) while shorter time to end was not confirmed."`

23. **原句**（第 2 句）：`"The same delivery did not change the totals of whole groups detectably in two rounds with tests fixed in advance..."`
    - **为什么过头**：`"The same delivery"` 掩盖了 Round 1、3（带停止工具、不等写手、多为不同任务）与 Round 5（不带停止工具、等写手）在流程和配置上的不同。
    - **改法**：将 `"The same delivery"` 改为 `"Delivering the note in flight"`。

24. **原句**（第 3 句）：`"At the level of the group, the saving that does show comes from the schedule, from refilling slots at once, and not from sharing."`
    - **为什么过头**：把 Round 1 主检验族之外的一项对比（三道题中两道用过，且纯靠排法不送在途的 `new only / wave` 在描述上少对 0.79 次）说成了放之四海而皆准的整组结论。
    - **改法**：改为 `"At the level of the group, the only saving observed in our rounds was in wall-clock time from the asynchronous schedule in Round 1 (outside the primary test family; refilling without in-flight delivery showed descriptively fewer successes than waves), not from in-flight delivery."`

25. **原句**（最后两句）：`"The second is how often a configuration offers such peers at all. Answering it needs a pool of tasks, or an Actor, on which attempts without help succeed about half of the time."`
    - **为什么逻辑过头/反了**：如果目的是回答“这类配置在现实中**多常见**（how often）”，专门挑一个无帮助成功率约 50% 的题池就会把答案人为变成 100%，这是循环论证！“需要成功率约一半的题池/模型”对应的是**能否在无先验信息的新配置上复现同伴级/整组级效应**（Round 6 没能检验的问题），而回答“多常见”需要的是明确的目标任务分布上的无偏抽样。
    - **改法**：把开放问题理顺为三个或合并成两条清晰表述：第一，同伴级效应能否在按事先规则选出的新配置上复现（需要有足够多无帮助成功率居中的配置可供筛出），以及是否会累积为整组收益（需新池整组随机和约 200 对样本）；第二，在目标题库与模型分布上，同时满足“部分失败、来源可靠、评分稳定”的配置究竟有多常见。

---

### 2. 逻辑和结构

#### （1）主结果（第 4 节）、整组没测出（第 5 节）、新配置没检验（第 6 节）三者关系讲清楚了吗？

总体编排顺序（先强因果信号第 4 节 → 再整组第 5 节 → 再外推筛查第 6 节）是合理的，符合“先立窄主句、再划边界”的论文结构，但有三处衔接漏洞需要补齐：

1. **叙事顺序与时间顺序的脱节**：正文按 `Round 5 → Round 4 → Round 1 → Round 2 → Round 3 → 早期格 → Round 6 → 系统对照（port）` 展开，读者在第 4.1 节一上来就会碰到“不带停止工具”“等写手 60 秒”“`scheduler` 与 `largest-eigenval`”，却要读到第 5.2、5.5 节才明白去掉停止工具的动机来自 Round 2、`scheduler` 是开发题。建议在第 4 节开头加一段 2–3 句的路标，把叙事次序锚定到 3.10 节的时间线表。
2. **第 4 节与第 5 节的关系被简化成了“钝器 vs 锐器”**：摘要、引言和结论都在强调“整组只碰到约 3/8 人且方差大，所以改做组内随机就测出来了”。但这只解释了一半——另一半是**配置选择与流程差异**：Round 5 选的正是之前整组差异已经很大的两点（`scheduler × low` 开发题 +2.0、`largest-eigenval × low` Round 2 为 +2.4、Round 3 为 +1.67）且改了流程（去停止工具 + 等写手），而拖低 Round 1、3 均值的 `tune-mjcf`、`sparql-university`、`kv-store-grpc`、`large-scale-text-editing` 从未做过同伴随机检验。不把“配置异质性与事后选点”摆到和“整组稀释”同等显眼的位置，第 4、5 节的关系就会显得像是在暗示“只要样本够大，整组就一定显著”。
3. **第 4 节与第 6 节的张力可以提炼得更透**：第 6 节正确地说明 0/14 不代表新配置上没效应、也不是基准比例；但如果把三轮筛查/探查放一起看——Round 1 筛 10 过 3（含 2 道旧题，新题仅 1/8 且评分 23% 不稳）、Round 2 探查按原规则 0/21、Round 6 按锁定规则 0/14——这说明在当前模型、检查员和题库下，**连找到可测的中间难度稳态窗口都很困难**。把这三组筛选现实在讨论/结论中定性地串联起来（而不拿来估比例），比单纯一句“没测出来、不反对效应”更有洞察力。

#### （2）第 5.4 节“从个体到整组”的说法站得住吗？

**目前只站住一半，有四处明显硬伤**：
1. **漏掉最主要的差异来源——选点与流程不同**：5.4 节列了四条（碰到人少、规划折算量级相近、整组来源-笔记链断裂、不靠笔记也能成），却唯独没列“Round 4、5 是从前几轮里挑出对比最强的配置且 Round 5 换了无停止工具+等写手流程”。事实上，第 2 条自己引用的规划情景数字就拆了第 1 条的台：第 1 条说 Round 3 在 26 对时最小可检测效应约 **1.4 次/组**，而第 2 条里 `scheduler` 的折算值是 **1.7（Round 5）和 1.9（Round 4）**、`largest-eigenval` 是 **1.4（Round 4）**——这些并不小于 1.4，而且在整组轮里它们确实也出过 +1.67 到 +2.4 的点估计！真正把 Round 3 拉回 +0.51 的是另外两个点（`0.0` 和 `−0.2`），不是单纯的“稀释”。
2. **与 4.4 节干扰讨论自相矛盾**：第 1 条断言 `"The other attempts are the same under both procedures"`，而 4.4 节刚说组内名额、机器、接口共用，不能保证送笔记不影响后来者，也不能保证送一半和全送效应相同。
3. **第 3 条来源正确率对比口径不对等**：把 Round 3 按首次评分且含无笔记组算的 `16/54` 拿去比 Round 4–5 按“首次评对**或**第二次翻对”算且不含无笔记组的 `77/79`（忽略 Round 5 另有 3 组从对翻错），必须改为统一首次评分口径并同时报无笔记组数。
4. **完全没解释“时间”端点，且数字说明有缺口**：5.4 节只讨论成功次数，完全没解释 Round 5 的 `0.35×` 剩余时间为何没变成 Round 1（1.01）、Round 2 B/A（0.99）、Round 3（1.07）的整组省时（核心原因：带停止工具时放弃早、Round 4 自身也没过时间检验，加上整组墙钟时间还受落板前等待和落板后最长尾尝试主导）；另引用 `chess-best-move` 的 `3.7` 人/组未注明剔除了坏掉的第 5 组（E 线补充 1 第 2 节：含坏组为 3.4），且未标明 1.4 和 200 对的功效计算假定（单侧 α = 0.05、80% 功效，按 SD = 2.9 验算成立）。

#### （3）方法 3.10 节（各轮先后和选点条件性）够不够？

**框架好，但还不够，有四处必须补强**：
1. **首段断言与自身表格及正文冲突**：3.10 节首段说 `"Inside a round, the rules, the readings and the minimum numbers were committed before its first request ... and the scores were read once."` 这对 Round 2（先读第一道题分数和探查分数，再改写手检查、再加“仅新题”规则）和 Round 4（开跑并看到 `scheduler` 公开结局后补固定人数核对）都不成立，必须在首段直接点明例外。
2. **表格漏掉 Round 1 之前的节点**：第 1 行写 `"Designed after seeing: the development task and the system-level cells"`，但表格本身没有 `Earlier cells / port` 行，读者看不出 `scheduler × low` 和 `sparql × max` 是在什么时间、经过多少轮调试后成为开发题的，也看不出 `port` 两格并非严格验证性。
3. **统计含义说得不够准**：3.10 节只说 `"p-values conditional on those choices. They are not error rates of the whole sequence"`。更关键且对作者也有利的澄清是把两件事分开讲：(a) 每一轮用的都是**全新独立跑出的组**（没有复用前轮数据），因此**条件于给定具名配置**，组内随机化检验对该配置尖锐零假设的第一类错误率仍然成立；(b) 多轮适应性选点破坏的是**跨轮次无条件族错误率**、会带来**选点后的效应量高估（winner's curse）和向开发题过拟合**，因而不能外推到未选配置。
4. **没有点明 Round 6 如何切断适应性链条**：应补一句说明 Round 6 用写死的池子规则、固定种子、程序自动判门槛（作者不看筛查细项分数）和全新正式组来尝试做无先验外推验证。

#### （4）审稿人最可能抓住的三个弱点及稿件回应情况

1. **弱点一：结论过窄且外推落空——“只在 2 个事后选定的点（1 个开发题、1 个评分 21% 不稳且单点做对率不显著）上成立，新题筛查 0/14、整组没测出，那实际意义何在？”**
   - **稿件回应情况**：**承认得非常坦诚，但正面立意和部分辩护偏弱。** 摘要、表 1、第 6、8 节都主动摆明了窄范围；但稿件没有充分提炼“即便范围窄，这篇论文的科学/方法价值是什么”（例如：拆穿把系统差距或排法收益误归给在途共享的常见混淆，证明在途送达在机制层面确有大效应但在整组和盲选新题上极易被稀释或受限于题库/检查员瓶颈）。此外，针对 `largest-eigenval` 21% 的评分波动，正文已报告第二次评分稳健（+0.39, p = 2.3×10⁻⁵），还可补一句“组内随机化下非差异性评分噪声通常衰减而非虚增组间差”。
2. **弱点二：核心检验的构念与实验设定偏离真实系统——组内干扰（违背 SUTVA）、“送 vs 全程不送”而非“早 vs 晚”、时间比主要由时限+检查员拖出来，以及“笔记永不修订为何不直接停掉其他 7 次尝试？”**
   - **稿件回应情况**：**前三点回应得很扎实，第四点回应过晚过轻。** 第 3.5、4.3、4.4、8 节把干扰、非早晚对比、59%–82% 超时占比以及 120 秒窗口都交代得很清楚（只需消除 5.4 和结论 9 的回弹）。但系统审稿人一定会问的“第一份笔记写好且永不修订，为何还要花预算跑完剩下 7 次尝试而不是直接取消？”，目前只被塞在第 8 节 Scope 第 3 条里一句带过，应当提前到第 1 节或第 3.2 节说明：一来检查员会误放行（来源未评分，不能盲信第一份就停），二来固定 8 次预算组是受控实验台，用来代理持续修订记忆或需要多条轨迹的真实练习场景。
3. **弱点三：多轮试错 + 中途改规则（Round 2 改写手、Round 4 补核对、port 格调规则）带来的“移动球门 / 多重假设检验”质疑**
   - **稿件回应情况**：**正文 3.10 与第 8 节很诚实，但摘要、引言、表 1、第 8 节 Conduct 第 2 条的绝对化措辞反而会主动激怒审稿人。** 审稿人只要拿摘要的 `"fix every rule before scores are read"` 去对照第 3.4/3.7/8 节，就会立刻觉得作者“嘴上预注册、实操改规则”。把前后的绝对化措辞全部改成精确带例外的说法，并在 3.10 节讲清“新组无数据复用 vs 跨轮次无条件误报率不保”，这一弱点就能从“诚信瑕疵”转化为“严谨披露”。

---

### 3. 方法描述的准确性

逐项核对第 3.5 节、第 3.7 节与材料 B 的设计摘要和补充：

#### （1）第 3.5 节（Round 4、5 的设计与检验）对得上吗？

基本框架对得上，但有 **4 处不一致或关键遗漏**：

1. **Round 4 锁定的“做对”统计量前后自相矛盾**（内部矛盾；Round 4 锁定公式在材料 B 中未给出原文，标**没核实**）：
   - 3.5 节 *Endpoints* 把 `Right` 统一写成 `"the share of peers right by the first native grade, send minus hold, averaged over points with equal weight"`（未区分 Round 4 与 Round 5）；
   - 但紧接着 *Tests → Round 4* 却说 `"the locked statistics count people ... We then added a check that keeps each group's number of send peers fixed and compares shares and mean ratios"`（复数 `statistics`，暗示 Round 4 锁定的做对统计量也是按人数计数而非比例）。须把 Round 4 与 Round 5 的 `Right` 锁定统计量分开写清。
2. **Round 5 等写手 60 秒的起算时刻写不准**：
   - 3.5 节写 `"after the source ends it starts no new attempt ... Peers in Round 5 therefore all started before the source ended"`。
   - F 线设计（及 G 线设计）明确写的是：**从调度器登记来源结束的那一刻起算**（F 线里登记比来源结束晚几秒到几十秒），因而规则保证的是在途同伴在“来源登记结束之前”开始（实际上 F 线 117 人事后核实也全都满足严格“来源结束前开始”，F 线补充 1 第 6 节）。3.5 节应按实现准确描述触发时刻，避免“therefore”逻辑跳跃。
3. **Round 5 方向检验、最坏填法、人数门槛与 Holm 的联动规则漏了关键细节**：
   - F 线设计规定：(a) `Right` 的方向检验要**同时看主分析和最坏填法**（任一不大于 0 即不过）；(b) 某项方向不对或任一点人数不够（<6 个两边都有人的组或任一边 <10 人）时，该项 **p 记作 1**，另一项照判但必须在 Holm 下过 **0.025**（不是 0.05）；(c) `Right` 若仅因缺分最坏填法不过，记“取决于缺分怎么填，没有确认”；(d) 坏组上限里“无笔记、写手超时的组算干净、不计入坏组”。3.5 节漏掉了 (a)(b)(c) 和 (d) 的括号说明。
4. **3.5 节“Reported, not judged”与 F 线设计及第 4 节正文不完全对齐**：
   - F 线设计还承诺报告：同口径“实际收到 vs 落板后仍有请求的不送同伴”、与 Round 4 同两点做到一半同伴的并排描述、等写手挡住了几次补位（38/40 组各 1 次）。同时，3.5 节自己列了要报的 `tokens per peer`、`whole-group numbers` 等在第 4 节正文并未出现（是否放在附录中**没核实**，若是则需加附录交叉引用）。

#### （2）第 3.7 节（Round 6 筛查）对得上吗？

有 **4 处明显失准或漏写**（其中两处直接与表 11 矛盾）：

1. **第二遍挪档规则漏掉先决条件 1——直接与表 11 冲突**：
   - G 线设计明文规定第二遍先判条件 1：**有效组里任一组没过门槛 1（干净）或门槛 4（评分稳），或第 0 步没过，或没有有效组，该题不再筛**；只有过了条件 1 才看首次评分（1 组 ≥7/8 或 2 组 ≥14/16 降到 `none`，全错 0 次升到 `medium`）。
   - 3.7 节完全漏写了条件 1！结果表 11 里 `mailman` 在 low 档是 `7/8` 却写 `not moved`，按 3.7 节的写法根本解释不通（实际是因为它没过门槛 4：评分不一致）。
2. **“第一组不过就不跑第二组”漏了“有效组”限定及顶替规则——直接与表 11 冲突**：
   - G 线设计是 `"第一个有效组没过，就不跑第二个组"`，坏组（基础设施故障）可顶替一次。
   - 3.7 节写成 `"If the first group fails, no second runs."`，直接与表 11 里 `mteb-retrieve` 和 `hf-model-inference × none` 第一组坏掉后跑了 `replacement` 矛盾，也导致第 8 节突然冒出的 `"the task's one replacement had been used"` 在方法里毫无交代。
3. **漏掉“凑够 3 个入选即停”规则，导致正式轮组数悬空**：
   - G 线设计明确第一遍和第二遍合计**凑够 3 个入选就停**，入选 2 个或 3 个开第二阶段。3.7 节没提“最多 3 个”，却在末条写 `"with 24 or 20 groups"`，读者无从得知为什么是 24 或 20（显然对应 2 点各 24 组或 3 点各 20 组，具体数字在材料 B 未见原文，标**没核实**）。
4. **其他几处精度不足**：
   - 池子规则 3 应按 G 线设计写 `"not previously run by Luna in our audited records"`（规则 2 G 线设计是“1 个 CPU、不超过 2G 内存”，3.7 节写 `"at most 1 CPU and 2 GB"`，差别很小）。
   - 漏写两项重要防泄漏条款：筛查组数据**不进入正式轮**（正式轮全跑新组）；筛查分数由程序读并判门槛，研究者/代理只看通过与否的结论。

#### （3）附带查出的 3.4 节与 3.7 节内部矛盾（Round 2）

- **3.4 节**写写手检查的修改发生在 `"after the scores of Round 2's first probe batch had been read"`；
- **3.7 节**明明白白写着 `large-scale-text-editing × medium` 是在 **第二批探查（`second batch`）** 里只差笔记检查，改完写手检查后重探才进入 Round 2。两处直接打架。

---

### 4. 其他建议

以下逐条标明 **【必须改】** 或 **【建议】**：

1. **【必须改】消除第 6 节内部关于 `prove-plus-comm` 发现时间线的矛盾**
   - 表 11 第 4 行写 `Second pass: not run: environment defect`，但第 6 节最后一段开头写 `"After the screen we found that our harness fixes the working directory at /app..."`。如果是在整个筛查结束**之后**才发现的，那么 low 档 0/8 的 `prove-plus-comm` 为什么在第二遍没跑 `medium`（14 个点里也确实没算它）？需核对实际发现时刻并统一两处写法（具体发现时刻在材料 B 中**没核实**）。

2. **【必须改】补报 Round 5 故障清单里漏掉的 3 次代理拒绝**
   - 第 4.5 节只写了 Round 5 的 3 笔断流重发，漏掉了 F 线补充 1 第 1 节专门指出必须补报的 `scheduler` 第 7 组落板前 3 次代理拒绝（`auth_unavailable`，未发到上游、不花钱，各等 44–51 秒后继续）。

3. **【必须改】表 1 为 Round 4 时间一行加脚注，消除 `0.71 (0.53–0.94; p 0.109)` 的视觉矛盾**
   - 95% 区间完全低于 1 而 p = 0.109 极易让审稿人怀疑算错了代码。必须在表 1 脚注和第 4.2 节明说：`0.71 (0.53–0.94)` 是按组重抽的平均数之比区间，而 `p = 0.109` 是锁定检验（剩余秒数之和，69 人对 64 人）的 p 值；固定组人数核对对应 `p = 0.023`。

4. **【必须改】统一全篇术语：“成功次数” vs “做对比例（百分点）”**
   - 摘要和引言要点 1、2 把同伴级做对率之差写成 `"difference in successes was 44 points"` / `"difference in successes stands on its own"`，而整组里 `successes` 是指每组做对**次数**（+0.63 次/组）。建议全篇严格区分：同伴级用 `share right`（百分点），整组级用 `successes per group`（次数）。

5. **【建议】补充几个容易引起审稿人误读的数据说明**
   - **表 4（4.1 节）**：`largest-eigenval × low` 的做对率差 95% bootstrap 区间是 `(0.03 to 0.37)`（不含 0），但单点精确随机化检验 `p = 0.088`；建议补半句说明两者参照分布不同（按组重抽 vs 固定每组分配的精确重分），免得审稿人疑心算错。
   - **表 8（5.2 节）**：`B / A` 的时间比 `0.99` 缺 95% 区间（3.6 节规定按区间对照 `[0.85, 1.15]` 判读，具体区间在材料 B **没核实**）；交互项 `log ratio 0.18` 需注明符号方向（正值表示 D 相对 C 比 B 相对 A 多省时间）。
   - **表 11（第 6 节）**：`hf-model-inference × none` 顶替组写 `1 graded`，按 G 线补充 1 第 2 节可补为 `1 graded, right`；`custom-memory-heap-crash × none` 的 `gates 1 and 4` 可注一句“门槛 4 不过仅因 1 个位置缺分、其余 7 个位置两次评分完全一致”，避免读者误以为评分不稳。
   - **表 10（5.5 节）**：`scheduler × medium` 的时间比写 `"about one half"`，若源总结有精确数字（**没核实**）建议统一写成两位小数。

6. **【建议】把“为何不拿到第一份笔记就停掉其余尝试”的动机前置到引言或 3.2 节**
   - 目前只有第 8 节 Scope 第 3 条解释固定 8 次预算组的作用。前置到引言或 3.2 节，可以提前挡住系统审稿人对实验设计合理性的第一反应质疑。

7. **【建议】核实摘要与引言里 `"Earlier comparisons, ours included"` 的表述**
   - 如果第 2 节相关工作中并没有**他人**在同题并行练习整组上把排法与在途送达绑在一起对比的实证（第 2 节未附，**没核实**），此处应改为只指我们自己更早的对比（如表 10）以及对 RSIAgent 类波次同步架构的常见直觉比较，避免虚指他人工作。

8. **【建议】补全第 4 节对 3.5 节承诺报告项的附录索引，并在 4.1 节顺手写一两个高信息量数字**
   - 如 Round 5 同伴级 token 比（两种算法皆为 0.549）、58 个送边同伴中 6 人未及下一次请求就交卷且全对（证明不是靠剔除后处理人群得出的）、等写手在 38/40 组各挡住 1 次补位，既兑现 3.5 节承诺，也让第 4 节更扎实。

---

### 附：本次审查中标记“没核实”的范围

因仅阅读本提示内材料，以下各项未核实：
- 第 2 节（相关工作）与各附录（A–G）全文，包括 DeLM、AgentRadio、RSIAgent 原论文细节、附录中是否已包含 3.5 节承诺但第 4 节正文未列出的指标。
- 材料 B 未附原文的早期/子轮具体数值（如 Round 1–3 与 `port` 格原始表、Round 4 锁定 `Right` 统计量的精确公式、Round 4 15 次检查员截断次数、Round 2 `B/A` 时间区间、表 10 `scheduler × medium` 精确时间比、Round 6 正式轮 24/20 组设定、Round 6 `prove-plus-comm` 工作目录缺陷被发现的确切时间点、Round 5 写手耗时 12–39 秒等）。
