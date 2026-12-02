## 总的判断

**F 线在开跑前锁定的协议框架下执行干净，其内部随机化主判断站得住**（在这两个选定的配置上、不带停止工具时，分到下一次请求送达的在途同伴做对比例更高、剩余收尾时间更短，两项经 Holm 校正均通过且二次评分读法不变）。**但该结果的外部效度与因果可解释范围被严重收窄**：做对项主要由反复复用过的开发题 `scheduler × low` 驱动，唯一非开发题 `largest-eigenval × low` 评分极度不稳（同伴分歧 22.8%）且单点做对未达显著（p = 0.088）；时间项 0.35× 的幅度在 `scheduler` 上主要来自时限截断，在 `largest-eigenval` 上大幅混杂了检查员放行滞后；此外总结中有跨轮次因果越界和数项事先承诺报告的指标漏报，应当另出补充更正，而下一步最紧要的不是继续在老题上做“早到对晚到”，而是**按事先锁死规则在未见且评分稳定的新配置上做盲选验证**。

---

## 按严重程度列出的发现

### 一、严重（限制结论范围、影响论文可辩护性，或需另出补充更正）

#### 1. 跨轮适应性重设与选点偏倚：B→C→D→E→F 的轨迹极易被读作“换着法子直到显著”，且当前交代不足
- **问题**：
  1. 纵观五轮：B 线（多题整组，24 对）主检验未过 → C 线改测 2×2 条件猜想，两批新题探查 0 入选、事后改写手检查重探纳入第 2 题，合判仍未过 → D 线（四点整组，26 对）主检验再未过 → 用户要求“再做一轮……让他看起来能成为一个提升点”后，E 线**换了分析层级与估计量**（整组→组内在途同伴）并挑出 3 个旧成绩有利的配置，做对过而时间没过 → F 线再**剔除 E 线做到一半同伴仅差 +0.08 的 `chess-best-move`**、只留 2 个有利点，同时**拿掉停止工具、加等写手门、把串联检验改为并列 Holm、把时间统计量由剩余秒数之和改为固定臂长对数比**，两项终于通过。
  2. 虽然每一轮内部的锁定、公开审查和只读一次分都守住了底线（不是轮内 p-hacking），但**跨轮次依前轮结果不断缩窄任务池、更换估计量与实验条件**，带来了显著的选点偏倚（winner's curse）与跨轮多重比较膨胀。更尖锐的是，F 线仅有的两个点里：`scheduler × low` 是反复使用过的开发题；`largest-eigenval × low` 单点做对不显著（`p = 0.088`，二次评分 `p = 0.132`、95% 区间 `−0.023–0.456` 跨 0）。也就是说，**F 线在“非开发题做对”上至今没有站稳的单点，在“盲选未见题”上数量为零**。
  3. 当前 [SUMMARY.zh-CN.md](file:///private/tmp/claude-501/-Users-haitianzhu-Projects-Research/daf747bf-d554-41ac-8ec0-f48bfa9897d4/scratchpad/neon_fline_review/result/SUMMARY.zh-CN.md) 的交代不够完整：只提了 B、D 线整组检验未过，却略去了 C 线猜想同样失败；只笼统写“看了 E 线两边的成绩后选的”（[L11](file:///private/tmp/claude-501/-Users-haitianzhu-Projects-Research/daf747bf-d554-41ac-8ec0-f48bfa9897d4/scratchpad/neon_fline_review/result/SUMMARY.zh-CN.md#L11)、[L172](file:///private/tmp/claude-501/-Users-haitianzhu-Projects-Research/daf747bf-d554-41ac-8ec0-f48bfa9897d4/scratchpad/neon_fline_review/result/SUMMARY.zh-CN.md#L172)），没写明是在看到 E 线事后分层（`chess-best-move` 仅 +0.08）后才淘汰了第三题（该事实在 [DESIGN.zh-CN.md](file:///private/tmp/claude-501/-Users-haitianzhu-Projects-Research/daf747bf-d554-41ac-8ec0-f48bfa9897d4/scratchpad/neon_fline_review/design/DESIGN.zh-CN.md#L35) 有写，总结里丢了）；也没像 [E_SUMMARY_ADDENDUM_1.zh-CN.md](file:///private/tmp/claude-501/-Users-haitianzhu-Projects-Research/daf747bf-d554-41ac-8ec0-f48bfa9897d4/scratchpad/neon_fline_review/eline/E_SUMMARY_ADDENDUM_1.zh-CN.md#L41) 那样点明“单轮 p 值不是整条研究路线的家族误报率”。
- **依据**：[SUMMARY.zh-CN.md](file:///private/tmp/claude-501/-Users-haitianzhu-Projects-Research/daf747bf-d554-41ac-8ec0-f48bfa9897d4/scratchpad/neon_fline_review/result/SUMMARY.zh-CN.md#L11-L28)、[L34-L40](file:///private/tmp/claude-501/-Users-haitianzhu-Projects-Research/daf747bf-d554-41ac-8ec0-f48bfa9897d4/scratchpad/neon_fline_review/result/SUMMARY.zh-CN.md#L34-L40)、[L172](file:///private/tmp/claude-501/-Users-haitianzhu-Projects-Research/daf747bf-d554-41ac-8ec0-f48bfa9897d4/scratchpad/neon_fline_review/result/SUMMARY.zh-CN.md#L172)、[L200](file:///private/tmp/claude-501/-Users-haitianzhu-Projects-Research/daf747bf-d554-41ac-8ec0-f48bfa9897d4/scratchpad/neon_fline_review/result/SUMMARY.zh-CN.md#L200)；[ANALYSIS.json](file:///private/tmp/claude-501/-Users-haitianzhu-Projects-Research/daf747bf-d554-41ac-8ec0-f48bfa9897d4/scratchpad/neon_fline_review/result/ANALYSIS.json#L6396-L6435)、[L6615-L6655](file:///private/tmp/claude-501/-Users-haitianzhu-Projects-Research/daf747bf-d554-41ac-8ec0-f48bfa9897d4/scratchpad/neon_fline_review/result/ANALYSIS.json#L6615-L6655)；[B_SUMMARY.zh-CN.md](file:///private/tmp/claude-501/-Users-haitianzhu-Projects-Research/daf747bf-d554-41ac-8ec0-f48bfa9897d4/scratchpad/neon_fline_review/earlier_rounds/B_SUMMARY.zh-CN.md#L7-L21)；[C_LSTE_SUMMARY.zh-CN.md](file:///private/tmp/claude-501/-Users-haitianzhu-Projects-Research/daf747bf-d554-41ac-8ec0-f48bfa9897d4/scratchpad/neon_fline_review/earlier_rounds/C_LSTE_SUMMARY.zh-CN.md#L18-L27)；[D_SUMMARY.zh-CN.md](file:///private/tmp/claude-501/-Users-haitianzhu-Projects-Research/daf747bf-d554-41ac-8ec0-f48bfa9897d4/scratchpad/neon_fline_review/earlier_rounds/D_SUMMARY.zh-CN.md#L16-L23)；[PROJECT_STATE_AGENTS.md](file:///private/tmp/claude-501/-Users-haitianzhu-Projects-Research/daf747bf-d554-41ac-8ec0-f48bfa9897d4/scratchpad/neon_fline_review/PROJECT_STATE_AGENTS.md#L119)。
- **影响性质**：**严重限制范围**（不使 F 线轮内检验失效，但阻止将结论推广到这两个具名配置之外）。
- **建议处理**：
  - 另出 `SUMMARY_ADDENDUM_1.zh-CN.md`（不改已锁定的 `SUMMARY.zh-CN.md`），补齐 B→C→D→E→F 完整先后、淘汰 `chess-best-move` 的具体起因、以及“F 线的 p 值是这两个事后选定配置上的条件轮内 p 值，不代表整条研究路线的家族误报率”。
  - **论文里如何交代先后**：用一张独立的“预注册轮次编年表（B–F）”把五轮目标、选点规则（盲筛 vs 事后选定）、实验条件、主指标和过/未过一字不漏地并列呈现在方法或结果开头，明确把全研究拆成两层——**系统整组层（B/C/D，证明普遍整组收益未测出）**与**机制诊断层（E/F，在事后选定配置上分离出同伴级机制）**，绝不把 B/C/D 藏进附录而只把 E/F 当主结果讲。

#### 2. 机制与度量上的三重核心混杂（直接回应第 3 问中第 2–4 条）
- **问题**：
  1. **仍分不开“来得早”与“多了一条信息”**：F 线中不送臂 59 人本次尝试从头到尾都没拿到笔记（`received = false`），它测的是“中途给笔记 vs 本次尝试不给笔记”（两种系统策略唯一分歧人群上的政策差），**不是**“同一份笔记早到 vs 晚到”。更值得警惕的是，从 [ANALYSIS.json](file:///private/tmp/claude-501/-Users-haitianzhu-Projects-Research/daf747bf-d554-41ac-8ec0-f48bfa9897d4/scratchpad/neon_fline_review/result/ANALYSIS.json) 可以看到：`scheduler` 实际收到笔记的 32 名送达同伴里，有 **8 人（25%）直到落板后 279–599 秒（4.7–10 分钟）才收到笔记**（`b04-a2` 279.5s、`b06-a1` 526.3s、`b10-a2` 507.1s、`b13-a2` 506.6s、`b13-a4` 483.5s、`b14-a2` 376.1s、`b15-a3` 369.5s、`b18-a4` 599.0s），结果 **8/8 全部做对**，且收到后仅 **68–156 秒**即交卷！这强烈暗示在 `scheduler` 上，只要在时限前留出约 2–3 分钟，起决定性作用的是“最终有没有拿到信息”，而不是“早几分钟拿到”。
  2. **时限截断导致 0.35× 的时间比带有强烈的机械构造性**：不带停止工具时，卡住的同伴必须空转到硬时限（`scheduler` 1,800 秒、`largest-eigenval` 900 秒）。从 [ANALYSIS.json](file:///private/tmp/claude-501/-Users-haitianzhu-Projects-Research/daf747bf-d554-41ac-8ec0-f48bfa9897d4/scratchpad/neon_fline_review/result/ANALYSIS.json#L7052-L10210) 逐人拆算：
     - `scheduler` 不送臂总剩余时间 28,587 秒中，**16 名触顶同伴占了 23,351 秒（81.7%，均 1,459 秒）**；即便只看自行交卷的 11 名不送同伴，平均剩余时间也是 476 秒（对比送达臂 256 秒，仍快约一倍，所以并非 *100%* 由截断造成）。但 0.24× 这个比值高度依赖人为设定的 1,800 秒上限——若上限改为 900 秒，比值会机械抬升到约 0.5×；若改为 3,600 秒则会机械压低到约 0.12×。
     - 再对照 E 线：仅仅开关停止工具，`largest-eigenval` 的时间比就从 1.67×（做到一半 2.82×）反转为 0.51×。这证明“收尾时间比”不是在途送达的固有常数，而是**送达策略与失败终止策略（提前放弃 vs 硬时限）的强交互产物**。
  3. **`largest-eigenval` 上的检查员放行混杂极重**：该题全部 160 次尝试中，33 次做到 900 秒时限，其中 **23 次（69.7%）原生评分其实是对的**（[ANALYSIS.json](file:///private/tmp/claude-501/-Users-haitianzhu-Projects-Research/daf747bf-d554-41ac-8ec0-f48bfa9897d4/scratchpad/neon_fline_review/result/ANALYSIS.json#L10435-L10443)）。同伴层面上，不送臂 17 名触顶者里有 11 人原生做对，**仅这 11 个“已做对但没被 Haiku 放行”的人就贡献了 5,124 秒，占该题不送臂全部剩余时间（13,312 秒）的 38.5%**！而且笔记来自**首个被 Haiku 放行的来源**，它不仅携带解题思路，还携带了“如何拿出 Haiku 认可的验证证据”的过关模板。结合此前检查员对照中“把 Haiku 换成 Muse low 即可把 `largest-eigenval` 组用时从 1,335 秒降到 862 秒、放行率从 22/32 提到 31/32”（[PROJECT_STATE_AGENTS.md](file:///private/tmp/claude-501/-Users-haitianzhu-Projects-Research/daf747bf-d554-41ac-8ec0-f48bfa9897d4/scratchpad/neon_fline_review/PROJECT_STATE_AGENTS.md#L108)），说明该题 0.51× 的时间节省里有相当大一块是**绕开了 Haiku 高档检查员的放行摩擦**（不过自行交卷同伴里送达仍快于不送：均约 147 秒对 365 秒，故并非全由截断所致）。相比之下，`scheduler` 144/144 交卷全对、15/16 触顶真错，几乎没有检查员假阴性混杂。
- **依据**：[ANALYSIS.json](file:///private/tmp/claude-501/-Users-haitianzhu-Projects-Research/daf747bf-d554-41ac-8ec0-f48bfa9897d4/scratchpad/neon_fline_review/result/ANALYSIS.json#L6528-L6591)、[L7052-L10211](file:///private/tmp/claude-501/-Users-haitianzhu-Projects-Research/daf747bf-d554-41ac-8ec0-f48bfa9897d4/scratchpad/neon_fline_review/result/ANALYSIS.json#L7052-L10211)、[L10434-L10545](file:///private/tmp/claude-501/-Users-haitianzhu-Projects-Research/daf747bf-d554-41ac-8ec0-f48bfa9897d4/scratchpad/neon_fline_review/result/ANALYSIS.json#L10434-L10545)；[SUMMARY.zh-CN.md](file:///private/tmp/claude-501/-Users-haitianzhu-Projects-Research/daf747bf-d554-41ac-8ec0-f48bfa9897d4/scratchpad/neon_fline_review/result/SUMMARY.zh-CN.md#L61-L68)、[L202-L204](file:///private/tmp/claude-501/-Users-haitianzhu-Projects-Research/daf747bf-d554-41ac-8ec0-f48bfa9897d4/scratchpad/neon_fline_review/result/SUMMARY.zh-CN.md#L202-L204)。
- **影响性质**：**严重限制范围与解释口径**（不使轮内统计检验失效，但禁止把 0.35× 解读为普遍的“解题速度提升近三倍”，也禁止把 F 线当成“早到胜过晚到”的证据）。
- **建议处理**：在 `SUMMARY_ADDENDUM_1.zh-CN.md` 的“不说明的”中补入“时间比 0.35× 高度依赖 900s/1,800s 硬时限设置（不送臂剩余时间里 `scheduler` 81.7%、`largest-eigenval` 58.9% 来自触顶同伴）”，并把 `largest-eigenval` 11 名已做对触顶者占不送臂剩余时间 38.5% 的拆算补入描述，解释来源机制天然捆绑了“解题方案 + 通过检查员的模板”。

#### 3. 跨轮次归因超出证据，且与总结自身的限制项自相矛盾（直接回应第 1 问）
- **问题**：
  1. [SUMMARY.zh-CN.md](file:///private/tmp/claude-501/-Users-haitianzhu-Projects-Research/daf747bf-d554-41ac-8ec0-f48bfa9897d4/scratchpad/neon_fline_review/result/SUMMARY.zh-CN.md#L196) 在**“说明的”**一节直接断言：“**E 线的差别不全是停止工具造成的**：scheduler 上拿掉停止工具后差别没有变小。largest-eigenval 上差别小了很多，那里 **E 线的差别多半来自救回放弃的人**。”且 [L81](file:///private/tmp/claude-501/-Users-haitianzhu-Projects-Research/daf747bf-d554-41ac-8ec0-f48bfa9897d4/scratchpad/neon_fline_review/result/SUMMARY.zh-CN.md#L81) 写了更绝对的“**这道题上的差别不是停止工具造成的**”。[PROJECT_STATE_AGENTS.md](file:///private/tmp/claude-501/-Users-haitianzhu-Projects-Research/daf747bf-d554-41ac-8ec0-f48bfa9897d4/scratchpad/neon_fline_review/PROJECT_STATE_AGENTS.md#L140) 也沿用了“那里 E 线的差别多半来自救回放弃的人”。
  2. 这与 [SUMMARY.zh-CN.md](file:///private/tmp/claude-501/-Users-haitianzhu-Projects-Research/daf747bf-d554-41ac-8ec0-f48bfa9897d4/scratchpad/neon_fline_review/result/SUMMARY.zh-CN.md#L82) 和 [L203](file:///private/tmp/claude-501/-Users-haitianzhu-Projects-Research/daf747bf-d554-41ac-8ec0-f48bfa9897d4/scratchpad/neon_fline_review/result/SUMMARY.zh-CN.md#L203) 自己写的“带停止工具时的效应有多少来自停止工具，只能和 E 线并排描述，没有在同一轮里量”**直接冲突**。
  3. 具体判断“E 线的差别不全是停止工具造成的”站不站得住：
     - **站得住的部分**：F 线通过轮内随机化直接证明了**拿掉停止工具后，在 `scheduler × low` 上仍存在巨大的在途送达做对优势（+56 pp，p = 5×10⁻⁶）**——因此“在途送达的做对收益完全依赖停止工具、去掉工具就会消失”这一极端怀疑论在 `scheduler × low` 上已被证伪。
     - **超界的部分**：
       - 不能写“**这道题上的差别不是停止工具造成的**”（等于断言停止工具在 E 线 `scheduler` 中贡献为 0）。E、F 两轮之间同时变了停止工具、等写手门、落板前存活同伴的人群构成（E 线有组全员放弃无来源，且在途多为 4 人；F 线 20/20 有来源且在途为 3 人）以及抽样波动（E 线不送 10/17 = 59% 与 F 线 12/27 = 44% 置信区间大幅重叠），跨轮比较无法定量拆解 E 线内部停止工具贡献了 0% 还是 20%。
       - 更不能把“**`largest-eigenval` 上 E 线的差别多半来自救回放弃的人**”放进“说明的”！E 线该点做到一半的不送同伴只有 `n = 11`（4/11），差值 +0.52 的抽样误差极大（SE ≈ 17 pp），叠加该题 ~21% 的评分噪声与删去停止工具后落板在途人群构成的变化，+0.52 降到 +0.20 跨轮差值的标准误约 0.19，连 2 倍标准误都不到——它只能作为**与 C 线（A 对 C 少对 2.8 次）相容的跨轮描述性线索**，不是 F 线“说明”的结论。
- **依据**：[SUMMARY.zh-CN.md](file:///private/tmp/claude-501/-Users-haitianzhu-Projects-Research/daf747bf-d554-41ac-8ec0-f48bfa9897d4/scratchpad/neon_fline_review/result/SUMMARY.zh-CN.md#L80-L82)、[L196](file:///private/tmp/claude-501/-Users-haitianzhu-Projects-Research/daf747bf-d554-41ac-8ec0-f48bfa9897d4/scratchpad/neon_fline_review/result/SUMMARY.zh-CN.md#L196)、[L203](file:///private/tmp/claude-501/-Users-haitianzhu-Projects-Research/daf747bf-d554-41ac-8ec0-f48bfa9897d4/scratchpad/neon_fline_review/result/SUMMARY.zh-CN.md#L203)；[PROJECT_STATE_AGENTS.md](file:///private/tmp/claude-501/-Users-haitianzhu-Projects-Research/daf747bf-d554-41ac-8ec0-f48bfa9897d4/scratchpad/neon_fline_review/PROJECT_STATE_AGENTS.md#L140)。
- **影响性质**：**措辞与归因越界**（不使轮内检验失效，但误将跨轮描述写成了确立结论）。
- **建议处理**：在 `SUMMARY_ADDENDUM_1.zh-CN.md` 中将 [L196](file:///private/tmp/claude-501/-Users-haitianzhu-Projects-Research/daf747bf-d554-41ac-8ec0-f48bfa9897d4/scratchpad/neon_fline_review/result/SUMMARY.zh-CN.md#L196) 更正为：“在 `scheduler × low` 上，不带停止工具时依然存在大幅在途送达做对优势（+56 pp），说明该效应并非完全依赖停止工具；至于 E 线（带停止工具）的效应中有多大比例来自救回放弃者，跨轮次无法定量拆解，`largest-eigenval` 上从 +0.52 降到 +0.20 仅作与 C 线相容的描述性线索。”并同步修正活文档 [PROJECT_STATE_AGENTS.md](file:///private/tmp/claude-501/-Users-haitianzhu-Projects-Research/daf747bf-d554-41ac-8ec0-f48bfa9897d4/scratchpad/neon_fline_review/PROJECT_STATE_AGENTS.md#L140)。

#### 4. 事先承诺“只报不判”的组内干扰（57/59）等三项结果在总结中漏报，且“不说明的”漏写了组内干扰（直接回应第 1 问与第 3 问第 1 条）
- **问题**：
  1. [DESIGN.zh-CN.md](file:///private/tmp/claude-501/-Users-haitianzhu-Projects-Research/daf747bf-d554-41ac-8ec0-f48bfa9897d4/scratchpad/neon_fline_review/design/DESIGN.zh-CN.md#L82-L84) 事先锁定了三项必须“只报不判”的条目，在 [ANALYSIS.json](file:///private/tmp/claude-501/-Users-haitianzhu-Projects-Research/daf747bf-d554-41ac-8ec0-f48bfa9897d4/scratchpad/neon_fline_review/result/ANALYSIS.json) 中都算出来了，但在 [SUMMARY.zh-CN.md](file:///private/tmp/claude-501/-Users-haitianzhu-Projects-Research/daf747bf-d554-41ac-8ec0-f48bfa9897d4/scratchpad/neon_fline_review/result/SUMMARY.zh-CN.md) 中遗漏或不完整：
     - **组内干扰完全漏报**：`withhold_met_later_start = 57/59`（`largest-eigenval` 30/32，仅 `b07-sx` 的 2 人因落板时 8 次均已开始而未遇到；`scheduler` 27/27），全文未提一字，也未列入“不说明的”（[L198-L205](file:///private/tmp/claude-501/-Users-haitianzhu-Projects-Research/daf747bf-d554-41ac-8ec0-f48bfa9897d4/scratchpad/neon_fline_review/result/SUMMARY.zh-CN.md#L198-L205)），仅出现在 [L26](file:///private/tmp/claude-501/-Users-haitianzhu-Projects-Research/daf747bf-d554-41ac-8ec0-f48bfa9897d4/scratchpad/neon_fline_review/result/SUMMARY.zh-CN.md#L26) 程序生成的固定段落里。
     - **按落板时已做时长 `<60s / >=60s` 的分层比例漏报**：[SUMMARY.zh-CN.md](file:///private/tmp/claude-501/-Users-haitianzhu-Projects-Research/daf747bf-d554-41ac-8ec0-f48bfa9897d4/scratchpad/neon_fline_review/result/SUMMARY.zh-CN.md#L43) 只写了“不到 60 秒的只有 2 人”，没报两边做对比例（[ANALYSIS.json](file:///private/tmp/claude-501/-Users-haitianzhu-Projects-Research/daf747bf-d554-41ac-8ec0-f48bfa9897d4/scratchpad/neon_fline_review/result/ANALYSIS.json#L10229-L10258)：`<60s` 送 0/1、不送 1/1；`>=60s` 送 56/57 = 98.2%、不送 34/58 = 58.6%）。
     - **等写手挡住了几次补位（`held_starts`）漏报**：只在公开记录的 `reviewer_comment` 里写了（38 组各挡 1 次，`largest-eigenval` `b07-sx` 和 `b15-sx` 挡 0 次），总结未报。
  2. **对“组内干扰 57/59”威胁程度的实质判断**：
     - **不破坏尖锐零假设（sharp null）检验**：若送与不送对任何人结局和时间都没影响，则重排分配不会改变补位时刻，故随机化 p 值（`1.6×10⁻⁶` 和 `1/200,001`）严格有效。
     - **也不太可能凭空制造出 `scheduler` 上的 +56 pp / 0.24× 假效应**：容器和上下文是严格隔离的；而且查看 [PUBLIC_REVIEW.f1-low-sched.json](file:///private/tmp/claude-501/-Users-haitianzhu-Projects-Research/daf747bf-d554-41ac-8ec0-f48bfa9897d4/scratchpad/neon_fline_review/result/PUBLIC_REVIEW.f1-low-sched.json#L5322-L5544)（例如 `b18-sx`）可见，落板后补位的 `a5–a8` 在 100–180 秒内迅速完成，反而让拖到时限的不送同伴在后半程（如最后 800 秒）**独占整台虚拟机资源、竞争更少**，而送达同伴反倒是在 4 容器满载的早期完卷；仅在 `a5–a8` 密集启停容器与并发评分时可能对在途同伴造成短暂 CPU/内存读数波动（`PRESSURE_STALE_WAITS` 共 142 次，但各组 `memory_wait_seconds` 均为 0.0）。
     - **真正限制的是“直接效应拆解”与“整组外推”**：随机化检验分不开自己拿到笔记和同伴早完卷带来的资源/补位变化；且把半送半不送下的同伴差线性乘以在途人数折算成整组全送对全不送，缺少 SUTVA 保证。
- **依据**：[DESIGN.zh-CN.md](file:///private/tmp/claude-501/-Users-haitianzhu-Projects-Research/daf747bf-d554-41ac-8ec0-f48bfa9897d4/scratchpad/neon_fline_review/design/DESIGN.zh-CN.md#L82-L84)；[ANALYSIS.json](file:///private/tmp/claude-501/-Users-haitianzhu-Projects-Research/daf747bf-d554-41ac-8ec0-f48bfa9897d4/scratchpad/neon_fline_review/result/ANALYSIS.json#L10229-L10264)；[SUMMARY.zh-CN.md](file:///private/tmp/claude-501/-Users-haitianzhu-Projects-Research/daf747bf-d554-41ac-8ec0-f48bfa9897d4/scratchpad/neon_fline_review/result/SUMMARY.zh-CN.md#L43)、[L198-L205](file:///private/tmp/claude-501/-Users-haitianzhu-Projects-Research/daf747bf-d554-41ac-8ec0-f48bfa9897d4/scratchpad/neon_fline_review/result/SUMMARY.zh-CN.md#L198-L205)。
- **影响性质**：**报告不完整 + 限制范围**（不使主检验失效，但违反了事先承诺的报告清单）。
- **建议处理**：在 `SUMMARY_ADDENDUM_1.zh-CN.md` 中补报 `withhold_met_later_start = 57/59`（30/32、27/27）、`age_post_hoc` 两层比例和 `held_starts` 汇总，并把“存在组内干扰，无法拆解直接效应与溢出效应，不可直接线性外推整组”显式补入“不说明的”。

---

### 二、中等（数据口径矛盾、背景说明失衡，需核实并在补充中交代）

#### 5. 检查员“写满输出上限”的次数存在 8 次 vs 5 次的口径矛盾
- **问题**：[SUMMARY.zh-CN.md](file:///private/tmp/claude-501/-Users-haitianzhu-Projects-Research/daf747bf-d554-41ac-8ec0-f48bfa9897d4/scratchpad/neon_fline_review/result/SUMMARY.zh-CN.md#L176) 写“检查员写满输出上限 8 次”，两个公开记录的 `reviewer_comment` 也各写“Haiku 写满输出上限 4 次”（[PUBLIC_REVIEW.f1-low-eig.json](file:///private/tmp/claude-501/-Users-haitianzhu-Projects-Research/daf747bf-d554-41ac-8ec0-f48bfa9897d4/scratchpad/neon_fline_review/result/PUBLIC_REVIEW.f1-low-eig.json#L4)、[PUBLIC_REVIEW.f1-low-sched.json](file:///private/tmp/claude-501/-Users-haitianzhu-Projects-Research/daf747bf-d554-41ac-8ec0-f48bfa9897d4/scratchpad/neon_fline_review/result/PUBLIC_REVIEW.f1-low-sched.json#L4)）。但查看 [ANALYSIS.json](file:///private/tmp/claude-501/-Users-haitianzhu-Projects-Research/daf747bf-d554-41ac-8ec0-f48bfa9897d4/scratchpad/neon_fline_review/result/ANALYSIS.json#L55-L102)、[L6251-L6256](file:///private/tmp/claude-501/-Users-haitianzhu-Projects-Research/daf747bf-d554-41ac-8ec0-f48bfa9897d4/scratchpad/neon_fline_review/result/ANALYSIS.json#L6251-L6256)、[L6355-L6360](file:///private/tmp/claude-501/-Users-haitianzhu-Projects-Research/daf747bf-d554-41ac-8ec0-f48bfa9897d4/scratchpad/neon_fline_review/result/ANALYSIS.json#L6355-L6360) 与 [review.py](file:///private/tmp/claude-501/-Users-haitianzhu-Projects-Research/daf747bf-d554-41ac-8ec0-f48bfa9897d4/scratchpad/neon_fline_review/package/review.py#L35-L46)、[L167-L169](file:///private/tmp/claude-501/-Users-haitianzhu-Projects-Research/daf747bf-d554-41ac-8ec0-f48bfa9897d4/scratchpad/neon_fline_review/package/review.py#L167-L169) 发现：
  - `known_reply_cuts` 按 `e['kind'] == 'cap_truncation'` 过滤后，实际只有 **5 次**（`f1-low-eig` 3 次，对应 `b13-sx-a1` 连续第 1/2/3 次尝试；`f1-low-sched` 2 次，均为第 1 次尝试）。
  - `transport.CAP_TRUNCATIONS.jsonl` 的 `4 + 4 = 8` 是未过滤 `kind` 的原始总行数（极可能包含了每次事件收尾/恢复或终止的汇总日志行：1 处连截 3 次 + 1 条收尾 = 4 行；2 处各截 1 次 + 各 1 条恢复 = 4 行）。
- **影响性质**：**报告口径偏差**（不影响任何主检验结果）。
- **建议处理**：由实验者或 Astra 对照运行现场的原始 `CAP_TRUNCATIONS.jsonl` 核实非 `cap_truncation` 行的 `kind`；若确系重复计入收尾/恢复行，在 `SUMMARY_ADDENDUM_1.zh-CN.md` 中更正为“实际被输出上限截断的检查员回复共 5 笔（`largest-eigenval` 3 笔、`scheduler` 2 笔）；日志共 8 行（含 3 条事件收尾/恢复记录）”，并在下轮包的 `review.py` 中区分行数与截断笔数。

#### 6. `largest-eigenval` 评分噪声的深层影响交代不足（包括 4 个“错来源”中有 3 个实为评分翻正）
- **问题**：[SUMMARY.zh-CN.md](file:///private/tmp/claude-501/-Users-haitianzhu-Projects-Research/daf747bf-d554-41ac-8ec0-f48bfa9897d4/scratchpad/neon_fline_review/result/SUMMARY.zh-CN.md#L173-L174) 报了 `largest-eigenval` 33/160（同伴 13/57 = 22.8%）两次评分不一致、以及 4 个组来源首次评分为错（第 1、3、13、14 组）。但核对 [ANALYSIS.json](file:///private/tmp/claude-501/-Users-haitianzhu-Projects-Research/daf747bf-d554-41ac-8ec0-f48bfa9897d4/scratchpad/neon_fline_review/result/ANALYSIS.json#L6814-L7046) 的 `grade_agreement.disagreements` 发现：
  - 第 1、3、13 组的来源（`b01-sx-a2`、`b03-sx-a4`、`b13-sx-a2`）在**第二次评分中全部翻成了 1 分**（[L6818](file:///private/tmp/claude-501/-Users-haitianzhu-Projects-Research/daf747bf-d554-41ac-8ec0-f48bfa9897d4/scratchpad/neon_fline_review/result/ANALYSIS.json#L6818)、[L6847](file:///private/tmp/claude-501/-Users-haitianzhu-Projects-Research/daf747bf-d554-41ac-8ec0-f48bfa9897d4/scratchpad/neon_fline_review/result/ANALYSIS.json#L6847)、[L6959](file:///private/tmp/claude-501/-Users-haitianzhu-Projects-Research/daf747bf-d554-41ac-8ec0-f48bfa9897d4/scratchpad/neon_fline_review/result/ANALYSIS.json#L6959)），真正两次都错的来源只有 `b14-sx-a3`（而 `b14-sx` 正是唯一暴跌到 3/8 的组！）；反过来，首次评为对的 `b10-sx-a3`、`b17-sx-a3` 在第二次评分中翻成了 0 分。
  - 再加上第 1 段开跑前**未修改的空容器自检居然也评出过 1 分**（[PUBLIC_REVIEW.f1-low-eig.json](file:///private/tmp/claude-501/-Users-haitianzhu-Projects-Research/daf747bf-d554-41ac-8ec0-f48bfa9897d4/scratchpad/neon_fline_review/result/PUBLIC_REVIEW.f1-low-eig.json#L15)），说明 `largest-eigenval` 的原生评分器本身存在高随机性。这不仅会衰减观测效应、抬高方差，也意味着**该题不适合继续作为后续轮次的主验证题**。
- **影响性质**：**限制范围 + 影响实验选点策略**。
- **建议处理**：在补充中注明 3/4 个“首次错来源”实为评分波动、真错来源仅 1 组（`b14-sx`）；后续新轮筛选强制加入**原生评分器确定性门槛**，淘汰类似 `largest-eigenval` 的不稳题。

#### 7. “结论”与“说明的”两节叙述偏平滑，淡化了“开发题单点驱动”与“E→F 检验统计量变更”
- **问题**：
  1. [SUMMARY.zh-CN.md](file:///private/tmp/claude-501/-Users-haitianzhu-Projects-Research/daf747bf-d554-41ac-8ec0-f48bfa9897d4/scratchpad/neon_fline_review/result/SUMMARY.zh-CN.md#L17-L23) 和 [L195](file:///private/tmp/claude-501/-Users-haitianzhu-Projects-Research/daf747bf-d554-41ac-8ec0-f48bfa9897d4/scratchpad/neon_fline_review/result/SUMMARY.zh-CN.md#L195) 写“两项都过了……做对 96.0% 对 58.2%”，没有在结论段本身紧跟着点出“做对的通过主要由开发题 `scheduler` 驱动（+0.56，p = 5×10⁻⁶），`largest-eigenval` 单点未过（+0.20，p = 0.088）”（虽然 [L40](file:///private/tmp/claude-501/-Users-haitianzhu-Projects-Research/daf747bf-d554-41ac-8ec0-f48bfa9897d4/scratchpad/neon_fline_review/result/SUMMARY.zh-CN.md#L40) 和 [L200](file:///private/tmp/claude-501/-Users-haitianzhu-Projects-Research/daf747bf-d554-41ac-8ec0-f48bfa9897d4/scratchpad/neon_fline_review/result/SUMMARY.zh-CN.md#L200) 写了，但只看结论/说明的读者容易误以为两题都稳过）。
  2. [SUMMARY.zh-CN.md](file:///private/tmp/claude-501/-Users-haitianzhu-Projects-Research/daf747bf-d554-41ac-8ec0-f48bfa9897d4/scratchpad/neon_fline_review/result/SUMMARY.zh-CN.md#L28) 把 E 线时间未过全部归因于“`largest-eigenval` 上不送的同伴很早就放弃了”，省略了 [E_SUMMARY_ADDENDUM_1.zh-CN.md](file:///private/tmp/claude-501/-Users-haitianzhu-Projects-Research/daf747bf-d554-41ac-8ec0-f48bfa9897d4/scratchpad/neon_fline_review/eline/E_SUMMARY_ADDENDUM_1.zh-CN.md#L30) 查明的另一半原因：E 线主检验比较的是剩余秒数之和（送臂多了 5 人拉高了和，导致主检验 p = 0.109 而固定臂长对数比检查其实已达 p = 0.023）；F 线是**同时**拿掉了停止工具并改用了固定臂长对数比统计量。
- **影响性质**：**措辞精确度**（不改主判断）。
- **建议处理**：在 `SUMMARY_ADDENDUM_1.zh-CN.md` 和论文正文写到此处时补全上述两处限定。

---

### 三、轻微（运行与代码观察，不改本轮结论，但对下轮设计有重要提示）

#### 8. `scheduler` 上的长单轮阻塞与超时溢出（直接改写“早到对晚到”的设计）
- **观察**：
  1. [ANALYSIS.json](file:///private/tmp/claude-501/-Users-haitianzhu-Projects-Research/daf747bf-d554-41ac-8ec0-f48bfa9897d4/scratchpad/neon_fline_review/result/ANALYSIS.json#L8849-L10038) 显示，`scheduler` 32 名收到笔记的送达同伴中，有 8 人的 `received_after_seconds` 高达 **279–599 秒**，说明单次工具执行或请求常阻塞 5–10 分钟，**按秒延迟的“早到对晚到”很容易与长单轮碰撞**。
  2. [PUBLIC_REVIEW.f1-low-sched.json](file:///private/tmp/claude-501/-Users-haitianzhu-Projects-Research/daf747bf-d554-41ac-8ec0-f48bfa9897d4/scratchpad/neon_fline_review/result/PUBLIC_REVIEW.f1-low-sched.json#L3508-L3620) 与 [ANALYSIS.json](file:///private/tmp/claude-501/-Users-haitianzhu-Projects-Research/daf747bf-d554-41ac-8ec0-f48bfa9897d4/scratchpad/neon_fline_review/result/ANALYSIS.json#L9085)、[L9409](file:///private/tmp/claude-501/-Users-haitianzhu-Projects-Research/daf747bf-d554-41ac-8ec0-f48bfa9897d4/scratchpad/neon_fline_review/result/ANALYSIS.json#L9409)、[L9463](file:///private/tmp/claude-501/-Users-haitianzhu-Projects-Research/daf747bf-d554-41ac-8ec0-f48bfa9897d4/scratchpad/neon_fline_review/result/ANALYSIS.json#L9463) 显示，3 名触顶不送同伴（`b07-sx-a1`、`b11-sx-a1`、`b11-sx-a4`）实际运行了 **1,947–2,146 秒**（超出 1,800 秒时限 147–346 秒，因为时限在轮次边界触发），总计给不送臂多加了约 800 秒（仅占不送臂总和的 2.8%，不影响结论，但说明“时限截断”并非严格硬截断在 1,800 秒）。
- **建议处理**：记入补充说明，并在下轮方法改进与延迟设计中改用**按请求轮次（或带长命令软中断）**控制时机。

#### 9. 若干代码与报表小瑕疵
- [ANALYSIS.json](file:///private/tmp/claude-501/-Users-haitianzhu-Projects-Research/daf747bf-d554-41ac-8ec0-f48bfa9897d4/scratchpad/neon_fline_review/result/ANALYSIS.json#L7063-L10141) 中 `met_later_start` 字段对全部 `deliver` 同伴固定为 `false`（实际上只要 `unstarted > 0`，`a5` 在 `ready_epoch` 后毫秒级启动，几乎所有 `deliver` 同伴同样遇到了落板后新开始者）。该字段名容易让后续分析者误读为两臂可比，建议下轮改名 `withhold_met_later_start` 或两臂同口径计算。
- [SUMMARY.zh-CN.md](file:///private/tmp/claude-501/-Users-haitianzhu-Projects-Research/daf747bf-d554-41ac-8ec0-f48bfa9897d4/scratchpad/neon_fline_review/result/SUMMARY.zh-CN.md#L57) 报同伴 token 时未并排写 `tokens_upper`（[ANALYSIS.json](file:///private/tmp/claude-501/-Users-haitianzhu-Projects-Research/daf747bf-d554-41ac-8ec0-f48bfa9897d4/scratchpad/neon_fline_review/result/ANALYSIS.json#L10300-L10311) 显示两者比值同为 0.549，仅属细微格式完整性，对照 [PROJECT_STATE_AGENTS.md](file:///private/tmp/claude-501/-Users-haitianzhu-Projects-Research/daf747bf-d554-41ac-8ec0-f48bfa9897d4/scratchpad/neon_fline_review/PROJECT_STATE_AGENTS.md#L154) 顺带补一句即可）。
- [judgment.py](file:///private/tmp/claude-501/-Users-haitianzhu-Projects-Research/daf747bf-d554-41ac-8ec0-f48bfa9897d4/scratchpad/neon_fline_review/package/judgment.py#L153-L154) 中 `time_samples` 穷举 `combinations(range(len(values)), len(d))`，在 4 并发（≤3 名同伴）下完全没问题，但若未来实验提高并发度，应改为逐次 `rng.sample` 以免组合数爆炸。

---

## 第 4 问：论文里最多能写成怎样的一句话（及与 B/D 并排交代、11/18 主句对比）

### 1. 现有证据支持的最强一句话（E、F 两轮合写口径）

**合写原则**：E 线与 F 线处于不同终止条件（带/不带停止工具）、不同补位规则（有/无等写手门）和不同任务子集（3 题 vs 2 题），**不得合并计算一个跨轮 p 值**，而应写成**并列的双条件机制陈述**，显式标明事后选点、开发题主导与时间项的截断/放行前提：

- **中文最强句**：
  > 在按先前结果选定的低推理档位配置上（Luna low 执行、Haiku high 检查、当前写手），将首个通过检查的尝试所写笔记在落板时对组内仍在途同伴随机分为“下一次请求送达”与“本次尝试不送”两臂时，分到送达一侧的首次原生做对率无论在带停止工具的三项配置上（E 线，133 名同伴：按配置等权高 44 个百分点，92.3% 对 48.2%，p ≈ 9×10⁻⁹；剔除补位新生后 +34 pp，收尾时间未确认缩短）还是在拿掉停止工具并先等写手再补位后的两项配置上（F 线，117 名同伴：+38 pp，96.0% 对 58.2%，精确 p = 1.6×10⁻⁶，主要由开发题 `scheduler` 驱动、`largest-eigenval` 单点 p = 0.088）均显著更高，且在不带停止工具时落板后的剩余时间缩短至不送一侧的 0.35 倍（几何平均，p = 1/200,001；反映避免触顶硬时限与更早通过检查员放行的综合效果）。

- **英文最强句**：
  > Across post-selected Luna-low configurations with a Haiku-high verifier, within-group randomization of peers still in flight at note publication shows that assigning a peer to next-request delivery rather than withholding the note significantly increases first-grade native pass rate both with an early-stop tool (Round E, 3 configurations, 133 peers: +44 pp equal-weighted, 92.3% vs. 48.2%, $p \approx 9\times 10^{-9}$, or +34 pp excluding newly backfilled attempts, without confirmed remaining-time savings) and without an early-stop tool after holding refills for the writer (Round F, 2 configurations, 117 peers: +38 pp, 96.0% vs. 58.2%, exact $p = 1.6\times 10^{-6}$, driven primarily by the development task `scheduler` while `largest-eigenval` alone gives $p = 0.088$), while reducing post-publication remaining time to $0.35\times$ under the no-stop-tool ceiling ($p = 1/200{,}001$, reflecting both avoided timeouts and earlier verifier release).

### 2. 明确不能写的话
- 不能写：“练完同样的 8 次尝试，在途送达比只给新开始的用时更少、做对更多”（整组检验在 B、D 两轮均未过）。
- 不能写：“早到胜过晚到 / 越早送效果越好”（E、F 两轮均未分离送达时机与是否获得信息）。
- 不能写：“在途送达在多类任务 / 中等难度任务上普遍有效”（E、F 均为看过旧成绩后选点，无未见题前瞻验证）。
- 不能写：“F 线证明 E 线的效应与停止工具无关”或“证明了 `largest-eigenval` 上 E 线的效应多半来自救回放弃者”（跨轮对比不能做定量因果拆解）。
- 不能写：“在途送达把解题速度提高了近 3 倍（0.35×）”（该比值机械依赖 900s/1,800s 时限截断，且在 `largest-eigenval` 上混杂了 11/17 已做对却未被 Haiku 放行的尝试）。
- 不能写：“实际读到笔记使成功率升至 96%”（随机化的是分配意图 ITT，不是实收）。
- 不能写：“按在途人数折算，全送即可让整组稳定多对 0.6–1.7 次”（受 57/59 组内干扰，未检验全送场景的非线性效应）。
- 不能写：“单轮 p = 1.6×10⁻⁶ 说明整条研究路线假阳性极低”（忽略了 B→C→D→E→F 适应性重设）。

### 3. 如何与 B、D 线整组检验未过并排交代才不矛盾、不误导
核心是**先报系统整组层，再报同伴机制层，并把两层不矛盾的定量桥梁写透**：
1. **结构上永远先交待或同段并列 B/D 整组阴性结果**：先写清楚“在覆盖多题的整组 8 次尝试对比中，在途送达相对只给新开始的优势在两轮预注册检验中均未测出（B 线 24 对：+0.63 次/组，p = 0.079，用时 1.01×；D 线 26 对：+0.51 次/组，p = 0.24，用时 1.07×）；异步相对按波同步的 0.78× 提速主要来自排法”。
2. **用三条可核验的定量机制解释为何两层结果完全相容**：
   - **分母与链路稀释**：一组 8 次尝试里落板时只有约 2.5–3.5 人在途，其余为来源与落板后新人；当多题集合中包含高基线题（不靠笔记也会对）或约四分之一以上的组无笔记/来源错（D 线 16/54 组）时，同伴级 +35–44 pp 的收益被稀释到整组约 +0.5–0.6 次。
   - **整组方差与把握度**：整组配对差标准差约 2.9 次（来源一对一错即可差 5–6 次），B、D 线 24–26 对的精度只能排除“普遍多对 ≥1.5 次”，并未排除“约半次”的整组小收益，更未否定特定题上的同伴级机制。
   - **终止策略反转时间方向**：带停止工具时（B、D、E），不送同伴早早放弃反而缩短“用时”，抵消了省时收益；只有拿掉停止工具后（F），避免触顶时限才转化为大幅收尾时间压缩。

### 4. 与用户 11/18 点过头的主句的差距，以及主句改写建议（供用户参考，决定权在用户）

用户 11/18 主句（[PROJECT_STATE_AGENTS.md](file:///private/tmp/claude-501/-Users-haitianzhu-Projects-Research/daf747bf-d554-41ac-8ec0-f48bfa9897d4/scratchpad/neon_fline_review/PROJECT_STATE_AGENTS.md#L26)）：
> “多个 agent 并行练同一道题时，谁先做成就把做法写成笔记，马上送给还在做的同伴；和只把笔记留给之后才开始的同伴相比，练完同样的 8 次尝试用时更少、做对更多（token 看实测）。两种做法排法相同，差别只来自送达的时机。”

**与 B–F 现有证据的五处硬差距**：
1. **分析单位错位**：11/18 写的是“练完同样的 8 次尝试”（整组），B/D 整组没过，E/F 过的是“笔记落板时还在途的同伴”。
2. **缺少终止策略条件**：11/18 未区分带/不带停止工具；带停止工具时用时更少从未测出，只有拿掉停止工具后才在 F 线测出同伴收尾更快。
3. **泛化范围过大**：11/18 泛称“同一道题”，但现有正面检验仅覆盖 2–3 个看过成绩后选出的 low 档配置，尚无盲选未见题验证。
4. **归因过宽**：“差别只来自送达的时机”在 E/F 的组内分臂里混杂了“拿到笔记 vs 本次尝试始终没拿到”，且受组内干扰不能直接外推整组。
5. **未交代上游瓶颈**：实际整组表现高度受写手笔记产出率、来源正确率与检查员放行松紧制约。

**给用户的两种主句改写参考**：
- **方案 A（基于现有 B–F 证据即可立刻站稳，推荐若近期收尾写稿时采用）**：
  > “多个 agent 并行练习同一道题时，不等整波的异步补位排法本身相对按波同步可减少约 22% 的练习用时（B 线）；在此排法下将首个通过检查的笔记‘在途送达’给正在做的同伴，跨多题的整组 8 次尝试检验未测出普遍优势（B、D 线未过，效应受高基线任务与笔记链路断裂稀释）。但在选定的难解配置上，组内同伴随机对照表明：一旦笔记落板，在途送达能显著提高仍在途同伴的做对率（带停止工具 +44 pp、不带停止工具 +38 pp），并在不允许中途放弃时显著缩短其落板后的收尾时间（0.35×，反映避免触顶时限与更早通过检查员放行）。”
- **方案 B（更贴近用户原初设想的“条件化收益”主句——但目前证据尚不支持，必须先做完下文优先级 1 的盲选新配置验证，通过后才能采用）**：
  > “多个 agent 异步并行练习同一道题时，在满足‘可稳定产出有效笔记、未获笔记时在途尝试易卡滞且不中途放弃’的任务配置上，将首个通过检查的笔记在途送达给仍在运行的同伴，能显著提高在途同伴的做对率并大幅削减触顶时限导致的收尾时间与算力开销；而在更广的任务集合上，该收益受任务基线与笔记链路稳定性调节，不会自动转化为普遍的整组提升。”

---

## 第 5 问：下一步的优化建议（最重要）

### 先重新评估已排着的三个候选

1. **原排第 1 的“不带停止工具的早到对晚到”→ 建议降级到第 3 位，且必须彻底重设计延迟口径与主指标**
   - **为什么不能按旧思路先做**：
     - 首先，论文当前**最致命的审稿软肋**不是“没拆开早 60 秒和晚 60 秒”，而是**所有正面结果全系于 2 个事后挑出来的配置（1 个开发题 + 1 个评分波动 21% 且单点做对 p = 0.088 的题）**。如果在老题上再跑一轮“早到对晚到”，即便过了，依然挡不住“过拟合开发题、换着法子追显著”的拒稿理由。
     - 其次，F 线的新数据直接暴露了旧设计的坑：`scheduler` 上 **8/32 送达同伴原本就在落板后 279–599 秒才收到笔记，却依然 8/8 全对并在 1–2.5 分钟内交卷**。这说明：(a) **按秒延迟（60s 或 300s）会被 `scheduler` 的长单轮吞掉**，两臂常常落在同一笔请求上；(b) 不带停止工具时，只要延迟没把人推过 1,800 秒时限，两边做对率大概率都在 95%–100% 撞天花板（做对差接近 0），而剩余时间差大概率只是平凡地等于延迟量本身（“晚 5 分钟给答案所以晚 5 分钟交卷”），论文增值有限。
2. **原排第 2 的“事先写死入选规则，在未见配置上验证”→ 强烈建议提至第 1 位（最高优先级）**
   - 这是把论文从“开发题案例”救成“可发表的实证结论”的唯一必经之路。而且不带停止工具＋v3 写手＋60 秒等写手门之后，筛选门槛比 C 线简单得多（不再要求“必须有人放弃”），同时还可以把**原生评分器 2 次评分一致率**写进硬门槛，彻底避开第二个 `largest-eigenval`。
3. **原排“现在不做”的“整组全送对全不送”→ 继续不作为盲目多题轮次做，但列为优先级 4 的条件选项**
   - B、D 线之所以需要 ~200 对，是因为带停止工具＋混杂低效应题＋16/54 组笔记链断裂导致整组方差极大。而 F 线数据显示，**不带停止工具时 `scheduler` 存在强烈的尾部拖延（straggler）效应**：全不送组 3 个在途同伴只要有 1 人触顶（发生率约 `1 − (11/27)^3 ≈ 93%`）就把整组墙钟时间拖到 1,800–2,150 秒，全送组则有望在 ~700–900 秒整体完卷。**但这必须等到优先级 1 在未见新配置上站稳之后**，若用户仍希望拿回条件化的整组系统声明，再在入选新配置上定向跑一轮才划算。

---

### 最值得做的四件事（按优先级排序）

> 资源基准：16 GB Mac，每组约 15–35 分钟、总费约 $0.20–0.30（其中 Haiku 约 $0.08–0.15/组）；Haiku 账本剩约 **$90**，Muse 剩约 **$139**。真正稀缺的是**单机墙钟时间**，而非 Haiku 余额。

#### 优先级 1：按事先锁死的基线规则盲选未见配置，前瞻复现 F 线（最重要，必做）
- **回答什么问题**：F 线的在途送达效应（做对更高、收尾更快），在**完全未看过送达臂成绩、事先锁定规则盲选出来的未见且评分稳定的新配置**上是否重现？
- **怎么设计**：
  - **两阶段一次性锁定**：
    - *阶段 A（盲筛，绝不跑任何送达臂）*：从排除清单外的 Terminal-Bench 2.0 未见题中按固定顺序逐题探查（最多 15 题），每题仅跑 1 组 4 次无记忆、不带停止工具的基线尝试（先测 `low`；若首次做对 ≥3/4 降到 `none`，若 0/4 或无通过检查员的来源升到 `medium`，最多调一次档）。四条入选门槛均不涉及送达效果：(1) 首次原生做对 1/4–3/4；(2) **评分确定性门**：4 次尝试两次原生评分 100% 一致，且空容器自检 2/2 为 0（彻底杜绝 `largest-eigenval` 类不稳题）；(3) 至少 1 次通过 Haiku 放行并由 v3 写手产出合法笔记，且触顶尝试中原生做对者不超过一半（筛掉严重检查员假阴性题，同时照实记录被筛原因）；(4) 单组用时 ≤35 分钟、Haiku ≤$0.30。凑满 **3 个配置**即停止筛选。
    - *阶段 B（主实验）*：完全沿用 F 线设计（不带停止工具、60 秒等写手门、**组内在途同伴层**按封存随机数分 `deliver` vs `withhold`、固定臂长检验、做对与剩余时间两项并列先方向再 Holm、并排报二次评分和全部“只报不判”项含组内干扰）。
- **要多少组与成本**：阶段 A 约 12–18 个 4 尝试小探查组（约 4–6 小时，总费 ~$3–5，Haiku ~$1.5–2.5）；阶段 B **3 配置 × 16–18 组 = 48–54 组**（约 140–160 名同伴，约 **16–24 小时**，总费 **~$11–16**，Haiku **~$5–8**）。
- **最可能的失败方式**：
  - 题库里落在该难度窗口的题仍偏少（但去掉了 C 线“必须有人放弃”的限制并允许一次调档，入选率会远高于 C 线；若探满 15 题仅入选 2 个配置，开跑前写死按 2 配置各 20 组执行）；
  - 新题来源错误率偏高（如 D 线 `kv-store-grpc`）稀释做对差；或真的测出阴性/仅过时间项。即便如此，盲选结果对论文仍是极其宝贵的边界刻画。
- **对论文的价值**：**决定性**。若通过，一举拆除“挑题/开发题过拟合/跨轮换法子”的最大审稿雷区；若部分通过或未通过，则给论文确立诚实、不可挑剔的外部效度边界。

#### 优先级 2：方法本身改进 + 组内对照（利用 F 线“不送触顶、送达快收尾、少数长阻塞/污染”规律）
- **先谈方法改进的四个具体切入点（回答“什么时候送、送给谁、送什么”）**：
  1. **把“60 秒等写手再补位”固化为默认基础机制**：F 线 40/40 组仅等 12–39 秒（中位 15 秒）、0 超时，彻底消除了 E 线 31/133 名“刚补位却差几秒没拿到笔记”的无谓浪费，零副作用且直接提升基线效率。
  2. **“送达 + 宽限期后干净热重启”（解决 F 线长阻塞与上下文污染尾延迟）**：F 线 `scheduler` 上，带笔记新开局的 `a5–a8` 只需 ~130–160 秒、~50 万 token 即可 100% 做对；而部分已运行很久的在途同伴即便分到送达，要么因卡在单次长命令等了 5–10 分钟才收到，要么因上下文已严重污染（如 `b16-a3` 收到后仍耗 484 秒、344 万 token；`largest-eigenval` `b09-a3`、`b04-a4` 收到后仍触顶 900 秒）。方法上可以设计**自适应宽限热重启**：
     - 笔记落板时，对正在执行长命令超过阈值（如 60 秒）的同伴发软中断或提示，加快实际送达；
     - 收到笔记后给一个短宽限窗口（例如 `K = 6` 轮或 180 秒）以利用沉没进度直接收尾；若到期仍未通过检查员（或落板时上下文已超过阈值如 >150 万 token），直接**清空污染上下文与容器，带笔记干净重启**（约 150 秒、50 万 token 稳定收尾，而非再空烧 600–1,000 秒）。
  3. **“送什么”升级为结构化双段笔记（解题步骤 + 来源已通过的自检命令 + 反证指令）**：F 线 `largest-eigenval` 证明，单纯传思路还不够，检查员放行需要明确验证证据；同时 `b14-sx` 和 D 线证明，错来源笔记会毒化全组。让写手强制输出**(a) 核心改动 (b) 可直接复跑的独立自检命令与输出 (c) 明确告知同伴“先自检验证，若与你已有通过测试冲突或验证失败则不要盲从”**，同时兼顾加速通过检查员与抵御坏笔记毒化。
  4. **“什么时候送、送给谁”升级为“轻核验防毒化 + 留底/卡滞触发”**：笔记广播前（在 60 秒等写手门内）对来源加一道廉价的**第二独立检查员复核**（~10 秒、~$0.03），复核不通过则不广播（可把 D 线式错来源毒化大幅压低）；同时对于已经进入检查员审核队列、即将交卷的同伴不打断，优先向被检查员拒绝 ≥1 次或已耗时超过中位数的卡滞同伴送达，并允许后续更高质量的解发布 Note v2 覆盖首版笔记。
- **对应的核心验证实验设计（最推荐先测第 2 条“原位注入 vs 自适应热重启”，或第 3/4 条的“防毒化结构化笔记”）**：
  - **回答什么问题**：在都能收到同一份笔记的前提下，**自适应宽限热重启（或长阻塞中断＋热重启）**相比当前的简单“下一次请求原位注入”，能否在不降低做对率的前提下显著降低落板后的**尾延迟与算力（token）消耗**？
  - **怎么设计**：先在开发题 `scheduler × low` 的已有 F 线日志上离线选定触发阈值（不花新钱）并小跑 8–10 组调通；然后**在优先级 1 筛出的 2 个新配置上开跑前锁定**：同组内在途同伴层随机分 `inject_only`（当前 F 线送法）vs `inject_plus_adaptive_restart`。主指标：**落板后剩余时间比（均值与 P90）**与**落板后 token 比**（做对率设非劣/并排检验）。
  - **要多少组与成本**：开发试跑 8–10 组（~3 小时，~$2.5，Haiku ~$1）；锁定验证 **2 新配置 × 15 组 = 30 组**（约 **10–14 小时**，总费 **~$7–9**，Haiku **~$3–4**）。
  - **最可能的失败方式**：若某任务环境构建/编译本身就需要 300 秒以上，清空容器重启会损失环境沉没成本、反而不如原位注入（这正是要在开发数据上先区分“清空对话但保留容器工作区”vs“连容器一起重建”的原因！）；或原位注入已经太快（中位 ~145 秒），提升幅度小导致把握度不足。
  - **对论文的价值**：**很高**。把论文从单纯的“发现一个简单注入在两个题上管用”，提升为“由实证失败模式驱动的完整方法学贡献（等写手门 + 自检笔记 + 防毒化/热重启）”。

#### 优先级 3：检查员稳健性核验（换成 Muse low 跑 F 线，拆解检查员放行混杂）
- **回答什么问题**：F 线的做对与时间优势（尤其是 `largest-eigenval` 上 0.51× 的时间差），换成放行更宽松的检查员 **Muse low** 之后是否依然成立？结论是不是绑死在 Haiku high 一家检查员上？
- **怎么设计**：选 **`largest-eigenval × low` + 优先级 1 筛出的 1 个新配置**（先按既有规则在新配置上用 Muse low 探查 1 组确认来源准确率），完整沿用 F 线的 `split_free` + 60 秒等写手门，**同组内在途同伴层**随机分 `deliver` vs `withhold`。主指标与 F 线完全相同（做对差、剩余时间比，Holm 校正）。
- **要多少组与成本**：**2 配置 × 15 组 = 30 组**，约 **8–12 小时**，**Haiku 花费 $0**，Muse 约 **$1.5–2.5**（账本剩 $139），Luna 约 **$6–8**。
- **最可能的失败方式**：Muse low 放行过松导致来源错误率明显高于 Haiku，进而拉低两臂差距（但那本身也是关于“检查员严格度如何决定共享收益”的重要发现！）。
- **对论文的价值**：**高性价比**。几乎不占 Haiku 预算，直接回应“结论是否只是 Haiku high 放行过严的副产物”这一硬质疑，补强跨模型/跨检查员外部效度。

#### 优先级 4（条件推进）：重设计后的“按轮次延迟早到对晚到”**或**“定向无停止工具整组对照”
这两项均建议在**优先级 1 结果出来后再二选一**，取决于用户想补齐论文的哪一块拼图：
- **分支 4A（若要彻底回答“纯时机”而非“多一条信息”）—— 按请求轮次延迟的“早到对晚到”**：
  - **设计**：同组内在途同伴层随机分 **立刻送（落板后第 1 笔请求）** vs **晚 $K$ 轮送（落板后第 $K$ 笔请求，如 $K = 8$，具体 $K$ 先用优先级 1 日志离线标定，保证晚臂 ≥85% 同伴实际收到笔记而非触顶）**，在 **1 个新配置 + `scheduler`** 上各跑 18–20 组（共 **36–40 组**，14–18 小时，总费 ~$9–12，Haiku ~$4–5）。
  - **主指标**：(1) **从落板到结束的剩余时间与落板后 token**（量延迟的直接算力税）；(2) **从实际收到笔记到结束的收尾时间与请求数**（真正检验“晚送导致的上下文污染是否使收到后更难收尾”，避开“晚送 5 分钟就晚完 5 分钟”的平凡质疑）。
  - **最可能的失败方式**：两边做对率都接近 95–100% 测不出差；若收到后的收尾时间也无差，则只能支撑“延迟带来线性算力税”，故事力度偏弱。
  - **对论文的价值**：堵住“分不开早到和多一条信息”的最后理论缺口。
- **分支 4B（仅当优先级 1 成功，且用户希望论文夺回条件化的“整组更快/更准”主张时）—— 无停止工具＋等写手门下的整组配对对照**：
  - **设计**：只在**优先级 1 验证通过的 2 个新配置**上做**块内整组配对**（`in_flight_free` 全送 vs `new_only_free` 全不送，两边都带 60 秒等写手门与 v3 写手），每配置 12 块（24 组），共 **48 组**（约 **18–26 小时**，总费 ~$12–18，Haiku ~$5–8）。主指标：**整组墙钟用时比**（无停止工具下尾部拖延信噪比最高）与**整组做对数差**，Holm 校正。
  - **最可能的失败方式**：两组来源独立产生，若若干块里一侧来源错或笔记出得极晚，整组配对噪声依然可能吞没做对数差异（但墙钟用时因为 3 人触顶尾延迟效应，把握度显著高于 B/D 线）。
  - **对论文的价值**：唯一能在消除组内干扰前提下，把同伴级结论正式接回系统整组层收益的实验。

---

## 没能核对的东西

1. **未执行任何代码重算或统计脚本**：本次为纯只读文本与 JSON 审查，我只阅读了目录内全部材料（用过一次只读目录列表确认文件名），没有运行 Python 重新计算超几何卷积精确 p 值、20 万次时间置换 p 值、1 万次按组重抽区间或 `plan.draw` 逐组复算（这部分由同时进行的 Astra 独立重算覆盖）。
2. **未接触运行现场原始日志与未复制进本目录的包文件**：无法打开原始 `CAP_TRUNCATIONS.jsonl` 确认 8 行与 5 笔截断之间多出的 3 行的具体 `kind`；未看到 `package/evidence.py`、`package/budget.py`、`package/DELIVERY_REPORT.zh-CN.md` 以及两份 `LOCK.*.json`、`AUTHORIZATION.*.json` 原文。
3. **无法核验读分次序与跨会话交接的系统层证据**：本目录没有 git 提交历史、文件修改时间戳日志、API 账本数据库或跨会话交接（10:35 旧会话撞额度停下后由新会话锁定 `f1-low-sched` 并读分）期间的进程访问记录，只能依据 [SUMMARY.zh-CN.md](file:///private/tmp/claude-501/-Users-haitianzhu-Projects-Research/daf747bf-d554-41ac-8ec0-f48bfa9897d4/scratchpad/neon_fline_review/result/SUMMARY.zh-CN.md#L179)、[L207-L211](file:///private/tmp/claude-501/-Users-haitianzhu-Projects-Research/daf747bf-d554-41ac-8ec0-f48bfa9897d4/scratchpad/neon_fline_review/result/SUMMARY.zh-CN.md#L207-L211) 与 [analyze.py](file:///private/tmp/claude-501/-Users-haitianzhu-Projects-Research/daf747bf-d554-41ac-8ec0-f48bfa9897d4/scratchpad/neon_fline_review/package/analyze.py#L210-L233) 的代码约束做一致性核对，无法从本目录材料证明绝对无人提前接触过评分文件。
4. **未审阅题目内容、候选代码、笔记正文与模型对话轨迹**：无法直接从文本内容确认 `largest-eigenval` 上 11 名做到时限却原生做对的同伴究竟被 Haiku 卡在什么具体理由上，也无法直接核查 `scheduler` 上 8 名延迟 279–599 秒才收到笔记的同伴当时是在跑哪条长命令还是在等模型响应。
