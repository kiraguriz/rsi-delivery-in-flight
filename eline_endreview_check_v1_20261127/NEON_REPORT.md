## 总判断

**E 线第一步在内部因果上站得住，但它证明的是一个比论文原主张窄得多的局部机制结论，而不是“共享时机让整组 8 次更快、做对更多”**——它在三个按两边旧成绩选出的 Luna low 配置上，证明了“对落板时在途同伴分配送达”比“全程不送”大幅提高个体首次原生正确率（+44.1 个百分点，92.3% 对 48.2%，复评一致），但**不能归因为纯“时机”**、**不能外推到未见题或整组政策**，且我们新发现**约 23%（31/133）的所谓“在途同伴”实为来源结束后 10–24 秒写手延迟窗内新补位的尝试**，这一调度细节几乎驱动了 `chess-best-move` 的全部正差，也直接暴露出方法上可立刻收割的改进空间。第二步不宣称“收尾更快”的处理完全正确，但总结未解释两份检验分歧的数学原因，也有几处事后归因措辞略微越界。

---

## 按严重程度排列的发现

### 发现 1［高｜限制范围＋揭示调度伪影］约 23% 的“在途同伴”并非真正中段同伴，而是写手 10–24 秒写笔记期间刚补位的新尝试

- **问题**：并发上限为 4 槽；来源尝试占 1 槽，按理说来源结束那一刻最多只有 3 个同期在途同伴。但调度器在来源刚结束（约 0.004 秒后）就立刻启动新尝试补位，而写手写笔记需约 10–24 秒；于是等笔记落板并触发 `split` 时，这个刚开工十几秒、几乎零沉没上下文的新尝试被编进了“在途同伴”名单（这就是为什么绝大多数干净组有 **4 个**而非 3 个在途同伴）。
- **依据**：
  - 逐人核对 [ANALYSIS.json](file:///private/tmp/claude-501/-Users-haitianzhu-Projects-Research/2cb455ea-4b1d-42ab-99f7-2d9a909e7cf5/scratchpad/review_neon_e1_end/result/ANALYSIS.json#L5514-L8840) 中全部 133 名 `peers` 的 `ready_epoch - start_epoch`，结合 [PUBLIC_REVIEW.e1-low-sched.json](file:///private/tmp/claude-501/-Users-haitianzhu-Projects-Research/2cb455ea-4b1d-42ab-99f7-2d9a909e7cf5/scratchpad/review_neon_e1_end/result/PUBLIC_REVIEW.e1-low-sched.json#L1951-L2011)（如 `b06-sp-a4` 结束 0.004 秒后 `b06-sp-a5` 启动、16.8 秒后笔记落板）、[PUBLIC_REVIEW.e1-low-chess.json](file:///private/tmp/claude-501/-Users-haitianzhu-Projects-Research/2cb455ea-4b1d-42ab-99f7-2d9a909e7cf5/scratchpad/review_neon_e1_end/result/PUBLIC_REVIEW.e1-low-chess.json#L832-L892)（`b01-sp-a4` 结束 0.004 秒后 `b01-sp-a5` 启动、19.0 秒后落板）与 [PUBLIC_REVIEW.e1-low-eig.json](file:///private/tmp/claude-501/-Users-haitianzhu-Projects-Research/2cb455ea-4b1d-42ab-99f7-2d9a909e7cf5/scratchpad/review_neon_e1_end/result/PUBLIC_REVIEW.e1-low-eig.json#L1896-L2018)。
  - **分层拆数（全样本 133 人按 `ready_epoch - start_epoch < 25s` 切分，其余最年轻者为 37.6s）**：

| 单元 | 写手延迟窗内新开（<25 秒）送／不送 | 真正中段在途（≥37 秒）送／不送 | 真正中段在途的差 |
|---|---:|---:|---:|
| `scheduler × low` | **5/5（100%）** 对 **2/8（25.0%）** | **21/21（100%）** 对 **10/17（58.8%）** | **+41.2 pp** |
| `largest-eigenval × low` | **1/1（100%）** 对 **1/5（20.0%）** | **15/17（88.2%）** 对 **4/11（36.4%）** | **+51.9 pp**（复评 +46.0 pp） |
| `chess-best-move × low` | **6/6（100%）** 对 **2/6（33.3%）** | **16/19（84.2%）** 对 **13/17（76.5%）** | **+7.7 pp** |
| 三点合计／等权 | **12/12（100%）** 对 **5/19（26.3%）** | **52/57（91.2%）** 对 **27/45（60.0%）** | **等权 +33.6 pp** |

- **影响定性**：**不推翻内部因果有效性**（这 31 人在 `SPLIT.json` 落板前已开始，仍属随机化对象；剔除后 `scheduler` 和 `largest-eigenval` 仍有 +41.2pp 和 +51.9pp 的极大效应），但**显著限制解释范围**：
  1. 它模糊了“在途送达”与“给新开始的人带笔记”的边界——这 31 人本质上是“本应带笔记的新开始者”，只是因调度器未等写手 15 秒就被迫裸跑；
  2. 它使 `chess-best-move` 的表面 +22.8pp 几乎全部由 12 名刚开工的新人贡献（真正中段在途仅 +7.7pp）；
  3. 它拉高了 `scheduler` 不送臂的剩余时间均值（8 名新补位不送同伴平均剩余 **1,041 秒**，含 `b07-sp-a5` 的 2,374 秒，而其余 17 名真正中段不送同伴仅 **531 秒**），同时也因新补位未经过“活过前几分钟不放弃”的幸存筛选（基线仅 26.3% 对 60.0%），且凑巧 19 人进不送、12 人进送，部分抬高了总效应点估计。
- **建议处理**：原已锁定的 [SUMMARY.zh-CN.md](file:///private/tmp/claude-501/-Users-haitianzhu-Projects-Research/2cb455ea-4b1d-42ab-99f7-2d9a909e7cf5/scratchpad/review_neon_e1_end/result/SUMMARY.zh-CN.md) 与 [ANALYSIS.json](file:///private/tmp/claude-501/-Users-haitianzhu-Projects-Research/2cb455ea-4b1d-42ab-99f7-2d9a909e7cf5/scratchpad/review_neon_e1_end/result/ANALYSIS.json) 不改；**另出一份简短的 E 线补充说明/事后诊断备忘录**（注明为事后描述），公开列出“落板前已运行 <25 秒 vs ≥37 秒”的分层表，并在论文里如实交代这一调度机制，下一轮实验前直接修复（见第 6 节）。

---

### 发现 2［高｜限制范围］跨轮次“从整组退到个体＋看两边旧分选点”构成强选择偏倚，E 线不能充当原论题的验证性证据

- **问题**：研究按 B 线（整组 24 对未过）→ C 线（探查两批全未按原规入选、事后放宽检查进 `lste` 后 11 对猜想不成立）→ D 线（整组 26 对未过）→ 用户要求再做一轮“让他看起来能成为一个提升点”→ E 线（改同组个体量法、选出 3 个既往在途优势最大的点、修掉写手空笔记）的轨迹推进。从严苛审稿视角看，这完全符合“换指标、换人群、挑子集直到显著”的外部路径特征。
- **依据**：[DESIGN.zh-CN.md](file:///private/tmp/claude-501/-Users-haitianzhu-Projects-Research/2cb455ea-4b1d-42ab-99f7-2d9a909e7cf5/scratchpad/review_neon_e1_end/design/DESIGN.zh-CN.md#L5-L49)、[SUMMARY.zh-CN.md](file:///private/tmp/claude-501/-Users-haitianzhu-Projects-Research/2cb455ea-4b1d-42ab-99f7-2d9a909e7cf5/scratchpad/review_neon_e1_end/result/SUMMARY.zh-CN.md#L10-L12)、[SUMMARY.zh-CN.md](file:///private/tmp/claude-501/-Users-haitianzhu-Projects-Research/2cb455ea-4b1d-42ab-99f7-2d9a909e7cf5/scratchpad/review_neon_e1_end/result/SUMMARY.zh-CN.md#L182-L183)、[B_SUMMARY.zh-CN.md](file:///private/tmp/claude-501/-Users-haitianzhu-Projects-Research/2cb455ea-4b1d-42ab-99f7-2d9a909e7cf5/scratchpad/review_neon_e1_end/earlier_rounds/B_SUMMARY.zh-CN.md#L7-L22)、[C_SUMMARY.zh-CN.md](file:///private/tmp/claude-501/-Users-haitianzhu-Projects-Research/2cb455ea-4b1d-42ab-99f7-2d9a909e7cf5/scratchpad/review_neon_e1_end/earlier_rounds/C_SUMMARY.zh-CN.md#L18-L29)、[D_SUMMARY.zh-CN.md](file:///private/tmp/claude-501/-Users-haitianzhu-Projects-Research/2cb455ea-4b1d-42ab-99f7-2d9a909e7cf5/scratchpad/review_neon_e1_end/earlier_rounds/D_SUMMARY.zh-CN.md#L16-L38)。
- **需要严格区分两件事**：
  1. **E 线的阳性不是随机噪声撞出来的假阳性**：在全新数据上锁定后 `p ≈ 9×10⁻⁹`（条件核对 `p = 5×10⁻⁶`），即使乘以跨轮次多重校正也远低于 0.05；[ADDENDUM_1.zh-CN.md](file:///private/tmp/claude-501/-Users-haitianzhu-Projects-Research/2cb455ea-4b1d-42ab-99f7-2d9a909e7cf5/scratchpad/review_neon_e1_end/design/ADDENDUM_1.zh-CN.md#L15-L20) 采用的是**严格收紧**的双通过（`AND`）规则，不可能把阴性变成阳性（事实上它正好挡住了第二步）。
  2. **但 E 线存在实质的选点偏倚与“换题求证”**：
     - [SUMMARY.zh-CN.md](file:///private/tmp/claude-501/-Users-haitianzhu-Projects-Research/2cb455ea-4b1d-42ab-99f7-2d9a909e7cf5/scratchpad/review_neon_e1_end/result/SUMMARY.zh-CN.md#L10) 前文写“因为‘没收到笔记的同伴常常做不成’才选的”，弱化了实际上是“看了**两边**旧成绩”的事实（后文第 183 行才写明“看了以前两边的成绩后选的”）；实际上 D 线被排除的 `large-scale-text-editing × medium` 在 A 组整组也仅 24/40（60%），不比 `chess-best-move`（E 线不送臂 65.2%）容易多少，真正排除它的原因是 D 线里两臂差为 −0.2。
     - `scheduler × low` 是反复使用过的开发题；去掉 `scheduler` 后两题合并仍为正（`eig` +57.6pp，`chess` +22.8pp，等权 +40.2pp，复评 +34.3pp），但由评分不稳的 `eig` 主导，而无评分噪声的非开发题 `chess` 单独未达显著。
     - 总结在“结论”里提了 B、D 线未过，但**未提 C 线**（C 线也是围绕共享时机条件假设的失败轮次），也未在正文开头明确把 E 线定性为“在整组检验未过后、为定位机制而设的**有条件诊断实验**”。
- **影响定性**：**限制范围**（E 线不能支撑“总体误报率 0.05 下的普遍有效结论”，只能作为“三点名配置上的机制存在性证据”）。
- **建议处理**：在后续更正/论文中：(1) 统一把三点描述为“看过既往两臂成绩后选定的三个配置”，删掉容易误导的“按对照失败选出的一类难题”表述；(2) 并列报告**去掉开发题 `scheduler` 后的两题合并描述数**；(3) 把 B、C、D、E 四轮的完整演进链（包含从整组到组内的诊断动机，以及 [ADDENDUM_1.zh-CN.md](file:///private/tmp/claude-501/-Users-haitianzhu-Projects-Research/2cb455ea-4b1d-42ab-99f7-2d9a909e7cf5/scratchpad/review_neon_e1_end/design/ADDENDUM_1.zh-CN.md#L3) 是在看过 `scheduler` 公开非分数结局后加上的严格保守核对）在方法/实验演进节一次交代清楚。

---

### 发现 3［高｜限制范围］概念上分不开“来得早（时机）”与“多了一条信息（覆盖率）”，且结果高度依赖干净来源与停止工具交互

- **问题**：
  1. **时机 vs 信息混杂**：E 线比较的是“在途获得笔记”与“本次尝试全程无笔记”，不是“早到 vs 晚到”。[SUMMARY.zh-CN.md](file:///private/tmp/claude-501/-Users-haitianzhu-Projects-Research/2cb455ea-4b1d-42ab-99f7-2d9a909e7cf5/scratchpad/review_neon_e1_end/result/SUMMARY.zh-CN.md#L215) 已经诚实承认这一点，并用“回答两种共享做法唯一不同的那几个人差多少”作辩护；但这一辩护与整组结论之间存在张力——既然系统级整组对比（B、D 线）并未过关，就不能用系统级对比的名义把“有笔记 vs 无笔记”直接称作“共享时机的收益”。
  2. **极度干净的笔记来源条件（未在“不说明的”中列出）**：D 线 54 个跑完的组里 16 组（30%）笔记链断裂（9 组无笔记、7 组来源错）；而 E 线 39 个出笔记的组里，38 组来源首次评分正确（唯一错的 `eig` 第 1 组复评还是对的），写手空笔记修补后 0 组因写手失败缺笔记。E 线实质上是在**“近乎 100% 正确笔记”的理想上限条件下**测得的效应，不能直接代表存在高比例错来源任务（如 `kv-store-grpc`、`lste`）的现实表现。
  3. **与停止工具的强交互（未充分强调）**：C 线已显示在 `largest-eigenval × low` 上，停止工具本身会让 `new_only` 每组少做对 2.8 次（A=15/40 对 C=29/40，见 [PROJECT_STATE_AGENTS.md](file:///private/tmp/claude-501/-Users-haitianzhu-Projects-Research/2cb455ea-4b1d-42ab-99f7-2d9a909e7cf5/scratchpad/review_neon_e1_end/PROJECT_STATE_AGENTS.md#L88)）。E 线 `eig` 不送组 16 人中 12 人自己放弃（导致正确率跌至 31.3%），`sched` 不送组 25 人中 11 人放弃；送达笔记把放弃率压到 4/69（6%）。换言之，E 线极高的效应幅值有相当一部分是在**“挽救被过于悲观的停止工具逼退的 low 档执行者”**，而非单纯加速求解。不过，它也**不纯是停止工具伪影**（见下方第 3 问详析：`safety_ceiling` 两臂为 8/10 对 0/8，且 C 线无停止工具时在途同伴仍有 +41pp 差）。
- **依据**：[SUMMARY.zh-CN.md](file:///private/tmp/claude-501/-Users-haitianzhu-Projects-Research/2cb455ea-4b1d-42ab-99f7-2d9a909e7cf5/scratchpad/review_neon_e1_end/result/SUMMARY.zh-CN.md#L61-L70)、[SUMMARY.zh-CN.md](file:///private/tmp/claude-501/-Users-haitianzhu-Projects-Research/2cb455ea-4b1d-42ab-99f7-2d9a909e7cf5/scratchpad/review_neon_e1_end/result/SUMMARY.zh-CN.md#L186)、[SUMMARY.zh-CN.md](file:///private/tmp/claude-501/-Users-haitianzhu-Projects-Research/2cb455ea-4b1d-42ab-99f7-2d9a909e7cf5/scratchpad/review_neon_e1_end/result/SUMMARY.zh-CN.md#L205-L216)、[ANALYSIS.json](file:///private/tmp/claude-501/-Users-haitianzhu-Projects-Research/2cb455ea-4b1d-42ab-99f7-2d9a909e7cf5/scratchpad/review_neon_e1_end/result/ANALYSIS.json#L8857-L8965)、[D_SUMMARY.zh-CN.md](file:///private/tmp/claude-501/-Users-haitianzhu-Projects-Research/2cb455ea-4b1d-42ab-99f7-2d9a909e7cf5/scratchpad/review_neon_e1_end/earlier_rounds/D_SUMMARY.zh-CN.md#L142-L153)。
- **影响定性**：**限制范围**。
- **建议处理**：在补充说明和论文的限制节中，显式补充“近乎全正确来源条件”与“停止工具放大效应幅值”两条边界；把“早到 vs 晚到”作为下一轮第一优先级实验。

---

### 发现 4［中｜措辞越界与遗漏］总结中有三处措辞超出证据或掩盖关键机制信息

1. **把事后结局拆解写成了因果结论，且对“做到时限”的概括失实**：
   - **位置**：[SUMMARY.zh-CN.md](file:///private/tmp/claude-501/-Users-haitianzhu-Projects-Research/2cb455ea-4b1d-42ab-99f7-2d9a909e7cf5/scratchpad/review_neon_e1_end/result/SUMMARY.zh-CN.md#L208)（“说明的：……差别来自不送的同伴约一半以放弃或做到时限收场”）与第 63–69 行。
   - **问题**：(a) 第 70 行明明标明是事后描述，第 208 行却放进“说明的”并用因果词“来自”；(b) 从 [ANALYSIS.json](file:///private/tmp/claude-501/-Users-haitianzhu-Projects-Research/2cb455ea-4b1d-42ab-99f7-2d9a909e7cf5/scratchpad/review_neon_e1_end/result/ANALYSIS.json#L8865-L8909) 看，**“送”的一边做到时限的人数比例反而高于“不送”**（10/69 = 14.5% 对 8/64 = 12.5%），真正巨大的差距在两处：**一是放弃率悬殊（4/69 对 25/64），二是同样做到时限时送的 8/10 做对、不送的 0/8 做对**！把“放弃”和“做到时限”笼统并称，既掩盖了 `chess` 上送达同伴依然频频被检查员拖到时限（7/25）的事实，也埋没了证明“笔记让人真的做对而非只是讨好检查员”的最强证据（8/10 对 0/8）。
2. **第二步两份检验分歧（p = 0.109 vs p = 0.023，且 95% 区间 0.53–0.94 不跨 1）缺少数学解释**：
   - **位置**：[SUMMARY.zh-CN.md](file:///private/tmp/claude-501/-Users-haitianzhu-Projects-Research/2cb455ea-4b1d-42ab-99f7-2d9a909e7cf5/scratchpad/review_neon_e1_end/result/SUMMARY.zh-CN.md#L21)、[SUMMARY.zh-CN.md](file:///private/tmp/claude-501/-Users-haitianzhu-Projects-Research/2cb455ea-4b1d-42ab-99f7-2d9a909e7cf5/scratchpad/review_neon_e1_end/result/SUMMARY.zh-CN.md#L55)；对应代码 [judgment.py](file:///private/tmp/claude-501/-Users-haitianzhu-Projects-Research/2cb455ea-4b1d-42ab-99f7-2d9a909e7cf5/scratchpad/review_neon_e1_end/package/judgment.py#L183-L189) 与 [check.py](file:///private/tmp/claude-501/-Users-haitianzhu-Projects-Research/2cb455ea-4b1d-42ab-99f7-2d9a909e7cf5/scratchpad/review_neon_e1_end/check/check.py#L58-L66)。
   - **问题**：细心读者会质疑“区间 `[0.53, 0.94]` 明显小于 1 且保守核对 p = 0.023，为什么锁定检验只有 0.109？”实际上原因非常清楚且有教学意义：
     - **原因 A（奇数硬币偏向送臂）**：全轮 9 个奇数组里 7 个硬币落到送臂、仅 2 个落到不送臂，使送臂多出 **5 人**（`sched` 26/25、`eig` 18/16、`chess` 25/23）。锁定的统计量比较的是**总和之差**（`sum_D - sum_W`），多出 5 人会把做对人数的差往上推（这也是为什么 `chess` 正确率锁定 p = **0.024** 而条件核对是 **0.064**！），同时把**秒数总和之差**也往上推（使下尾检验变保守，比如 `chess` 平均秒数少了 27%，总和之差却被 25 对 23 抵消了一大截）。这恰好在真实数据上复现了 Astra 读分前审计发现 1 的正反两面！
     - **原因 B（尺度函数差异）**：`check.py` 对 `log(r_c)` 取平均，赋予 `sched` 的 0.29 倍（`log = -1.22`）远大于 `eig` 的 1.67 倍（`log = +0.51`）的权重；而 `judgment.py` 的 `2*(S_D - S_W)/(S_D + S_W)` 有界于 `(-2, 2)`，在极快一端饱和。
     - **实质原因更重要**：即便不看 p = 0.109，三题时间方向根本**反向**（`sched` 0.29×、`chess` 0.73×、`eig` 1.67×），任何合并均值都不能解读为“普遍收尾更快”。
3. **描述性“实际收到”对比与 token 汇总的两处细节缺口**：
   - **位置**：[SUMMARY.zh-CN.md](file:///private/tmp/claude-501/-Users-haitianzhu-Projects-Research/2cb455ea-4b1d-42ab-99f7-2d9a909e7cf5/scratchpad/review_neon_e1_end/result/SUMMARY.zh-CN.md#L42) 与第 59 行。
   - **问题**：(a) 第 42 行把送臂中 9 名 `requests_after_ready == 0`（7/9 对）剔除来算“实际收到 57/60（95%）”，但对面不送臂保留了 7 名同样 `requests_after_ready == 0`（且 **7/7 = 100% 全对**！）的同伴（`sched` `b10-a4/b12-a1`、`eig` `b06-a3/b11-a7`、`chess` `b06-a4/b09-a1/b13-a6`），两边分母口径不对称（尽管这里仅作描述，且对称剔除后反差更大 95% vs 44%，但按方法规范仍应注明不送臂也有 7 人无后续请求）；(b) 第 59 行报总 token 比 0.90，但未在“不说明的”里指出 **3 个点里有 2 个点（`eig` 87 万对 71 万、`chess` 142 万对 126 万）送臂反而更费 token**，且该数包含笔记落板前的尝试全量 token。
   - 另有一处极小瑕疵：[SUMMARY.zh-CN.md](file:///private/tmp/claude-501/-Users-haitianzhu-Projects-Research/2cb455ea-4b1d-42ab-99f7-2d9a909e7cf5/scratchpad/review_neon_e1_end/result/SUMMARY.zh-CN.md#L103) 折算整组数时写“没有笔记的组算 0 人：3.6、2.4、3.7 人”，其中 `chess` 的 3.69（48/13）其实**未把不完整的第 5 组算作 0**（[analyze.py](file:///private/tmp/claude-501/-Users-haitianzhu-Projects-Research/2cb455ea-4b1d-42ab-99f7-2d9a909e7cf5/scratchpad/review_neon_e1_end/package/analyze.py#L313-L321) 分母只取干净组；若含第 5 组为 48/14 = 3.43，折算 0.78 次），写清“按干净组算”更准确。
- **影响定性**：**措辞与解释清晰度**（不改变核心统计结论）。
- **建议处理**：原文件不改；在上述简短补充说明里一并澄清（并在论文正文中按准确口径写）。

---

### 发现 5［较低｜工程代码稳健性，本轮零影响］中途修复的代码实现有两处轻微脆弱点，但本轮完全未触发

- **问题**：[fix/__init__.py](file:///private/tmp/claude-501/-Users-haitianzhu-Projects-Research/2cb455ea-4b1d-42ab-99f7-2d9a909e7cf5/scratchpad/review_neon_e1_end/fix/__init__.py#L31-L53) 通过精确字符串匹配 `str(exc) == 'unexpected response output item type'` 及遍历异常调用栈帧 `tb.tb_frame.f_locals.get('result')` 来提取 `request_id` 和输出项类型。这种写法在锁定包不改解码器的前提下很聪明，但若后续重构解码器错误文案或局部变量名会静默失配。此外，更根本的隐患是**上游代理仍在给每一笔 Luna 请求暗中挂载 `image_generation` 工具**，虽然本轮后续 0 次触发，未来遇到带图像的题仍有触发风险。
- **影响定性**：对 E 线结果**无任何影响**（在 `chess` 第 2 段一次未触发）。
- **建议处理**：下一轮实验前排查是否能在请求层/代理层禁用未提供的 hosted tools；若无法禁用，把该错误分类做成结构化异常类型而非字符串＋栈帧嗅探。

---

## 对第 1–4 问其余专项问题的集中判断

### 第 1 问补充：第二步处理是否妥当？
- **结论处理完全妥当**：遵循 [ADDENDUM_1.zh-CN.md](file:///private/tmp/claude-501/-Users-haitianzhu-Projects-Research/2cb455ea-4b1d-42ab-99f7-2d9a909e7cf5/scratchpad/review_neon_e1_end/design/ADDENDUM_1.zh-CN.md#L18-L19) 读分前锁定的“两份都过才写”规则，不因条件核对 p = 0.023 而事后放宽，是极好的科研纪律；更重要的是三题方向相反（`sched` 快至 0.29×、`eig` 慢至 1.67×），从科学实质上也不应写“收尾更快”。唯一欠缺的是解释两份检验为何分歧（见发现 4）。

### 第 3 问逐条判断（五大威胁）
1. **组内干扰（SUTVA 破坏）**：
   - **不太可能伪造出 +44pp 的组内正确率差**：容器隔离、`delivery.py` 无泄漏；在 `scheduler` 上送臂和后续带笔记尝试更早结束，反而让拖在后面的不送同伴在后半段独享更多 CPU/RAM。唯一微弱的负面干扰路径是 `largest-eigenval` 这类性能敏感题可能受容器频繁启停的短时 CPU 抖动影响，但这远不足以解释 +58pp 差距（且送臂自己在满并发期跑得也很好）。
   - **但确实破坏“半数送达 → 整组全送”的线性外推**：例如在 `eig` 上，送臂不放弃而多做 110 秒，全组全送时会延迟后续新尝试启动，这正好与 D 线 `eig` 整组用时变慢 1.33× 吻合。因此 `implied_group_gain` 只能作描述，不能当整组政策估计。
2. **停止工具与时限的贡献，算不算“共享时机”的好处？**
   - **时限（`safety_ceiling`）算合理收益，过度敏感的停止工具（`stopped`）部分属于自造放大器**：
     - 实际系统中单次尝试必有时间/轮次预算，笔记让原本会超时失败的尝试在预算内做对（甚至同样撞上时限时送臂 8/10 对、不送臂 0/8 对），这是真实收益；
     - 但在 `eig` 上停止工具本身对基线净有害（C 线去掉它直接多对 2.8 次/组；E 线 `eig` 放弃者里 14/68 其实已经做对）。用笔记把被不良停止策略赶走的人救回来，**一部分是在修补停止工具自己的缺陷**。不能把这部分全归功于共享机制，必须并在低成本消融里测“去掉停止工具后还剩多少”。
3. **检查员放行问题：是真做对了，还是更容易被放行？**
   - **核心是真做对了（原生评分证实），检查员主要充当了时间瓶颈与次级早停诱因**：
     - 最硬的证据在于**从未被检查员放行的尝试**：`safety_ceiling` 组送臂 **8/10（80%）** 原生做对、不送臂 **0/8（0%）**（其中 `chess` 5/7 对 0/6，`eig` 3/3 对 0/0）；`stopped` 组送臂 **3/4**、不送臂 **2/25**。这说明笔记切实帮助执行者在容器里做出了正确答案。
     - 另一方面，Haiku 放行的尝试在两边都有 97–98% 的原生正确率（送 53/54，不送 29/30），假阳性极低；但 Haiku 在 `chess` 和 `eig` 上存在高假阴性（把大量已做对的尝试拦到时限或逼退），这正是 `chess` 上送达同伴仍有 7/25 撞上时限、无法明显省时的关键原因。
4. **分不开“来得早”和“多了一条信息”**：
   - 如发现 3 所述，这是目前**最核心的论题缺口**。E 线证明的是“在途补发信息比不发有用”，尚未证明“早到比晚到有用”或“并非单纯的防放弃提醒”。
5. **`largest-eigenval` 评分不稳、`chess-best-move` 单独不显著、三点是挑的**：
   - `eig` 评分波动（11/112 不一致，4 名在途同伴翻盘）**没有推翻本轮 `eig` 的方向**（复评仍 +45.8pp，条件 p = 0.0032，比 B 线稳健得多），但降低量级精度；
   - `chess` 单独未达显著（条件 p = 0.064，区间跨 0），且扣除写手延迟新补位后真正中段在途仅 +7.7pp；
   - 合起来，现有硬证据主要站稳在 **2 个特定 Luna low 配置（含 1 个开发题 + 1 个评分有噪题）** 上，外部效度很窄。

### 第 4 问逐条判断（中途修复 `unoffered_item_ending_v1_20261127`）
1. **是否最小**：**是**。仅把精确的未提供工具项解码错误归入已有 `known_ending` 路径，不改请求、解码器、送达与锁文件，且第 2 段 0 次触发，未改变任何被分析样本的条件。
2. **是否对两边对称**：**代码上完全对称**；虽理论上不同臂触发该工具的概率未必完全相同，但本轮该事件仅发生于任何分组前的 `b05-sp-a1`（约 1/7,000 笔回复），后续 0 次，故本轮零不对称偏差。
3. **第 5 组“照报不补”对不对**：**完全正确**。严守开跑前锁定的故障原则；且 `b05-sp` 停在任何来源产生和分组之前（无笔记、0 名随机同伴），不补不会引入任何臂间选择偏倚。
4. **“丢掉该输出项、照常执行后面的 `program` 调用”是否更合适**：
   - **作为中途热修：不合适**，Claude 的选择更稳妥。中途改解码器不仅违背“不改运行条件”，更危险的是：(a) 若模型在同一步既调用了生图又写了 `program`，静默丢弃前一项可能导致后续对话状态/引用错位，或悄悄让模型受益于未提供、未计费的托管工具；(b) 它会把上游代理私自挂工具的异常掩盖掉。
   - **作为跨轮次工程修复**：首选在代理/请求层彻底关掉未提供的 hosted tools；若上游强制挂载且未来任务频繁触发，较干净的做法也不是静默执行，而是向模型返回一条显式工具错误（“工具不可用，仅允许调用 `program/done/stop`”）让其重出该步，或者在极低频（<0.1%）下保留现状的 `position_unoffered_item`。

---

## 第 5 问：论文里最多能写成怎样的一句话（及与 B/D 线、11/18 主句的关系）

### 1. 现有 E 线证据支持的最强一句

- **中文**：
  > 在按既往成绩选定的三个 Terminal-Bench 2.0 低档位配置（scheduler、largest-eigenval、chess-best-move；Luna low、带停止工具、Haiku high 检查员）中，当组内首个通过检查的尝试产出笔记时，对当时仍在途的同伴随机分配“下一次请求送达”相比“本次尝试不送达”，按题等权的首次原生评分正确率高出 44.1 个百分点（92.3% 对 48.2%，95% 区间 31.6–56.9 个百分点；预注册单侧随机化检验 p ≈ 9×10⁻⁹，固定臂人数核对 p = 5×10⁻⁶，复评一致），但个人收尾用时的缩短未通过预注册检验且跨题方向不一。
- **英文**：
  > Across three previously selected Terminal-Bench 2.0 configurations (`scheduler`, `largest-eigenval`, and `chess-best-move` under Luna `low` with the stop tool and Haiku `high` verifier), randomly assigning peers active at note publication to receive the note on their next request—rather than withholding it for the rest of the attempt—increased equal-task-weighted first-grade native pass rate by 44.1 percentage points (92.3% vs. 48.2%, 95% CI [31.6, 56.9] pp; pre-registered one-sided randomization test $p \approx 9\times 10^{-9}$, fixed-arm-size check $p = 5\times 10^{-6}$, replicated on re-grading), whereas no overall reduction in remaining completion time was established and per-task time effects diverged in sign.

### 2. 不能写的话（禁用清单）
- 不能写：“在途送达让练完 8 次的整组做对更多 / 用时更少 / 更省 token”。
- 不能写：“在同伴自己常常做不成的**这类题**上普遍有效”（三点是看两边旧分选的，且缺少盲态入选验证）。
- 不能写：“三道题各自均有效”（`chess-best-move` 条件核对 p = 0.064、区间跨 0，且去掉写手延迟新补位后仅 +7.7pp）。
- 不能写：“**实际收到/读了笔记**带来 +44.1 个百分点的提升”（随机化是 ITT 分配，不是实收）。
- 不能写：“证明了**早到优于晚到**”或“优势纯粹来自**共享时机**”（E 线是送与不送，未拆分时机与信息有无）。
- 不能写：“按保守核对收尾显著更快（p = 0.023）”作为正面结论（违反预注册双通过规则，且 `eig` 反向 1.67×）。
- 不能写：“差异完全来自停止工具之外的能力提升”或相反的“纯粹来自停止工具”（应按实测结构分开写）。

### 3. 如何与 B、D 线整组检验没过并排交代才不矛盾、不误导？
采用**“宏观整组政策 vs. 微观个体机制”的双层定量对账结构**，二者非但不矛盾，反而互为解释：
1. **先立宏观事实**：在 B 线（3 题 24 对，+0.63 次/组，p = 0.079，用时 1.01×）与 D 线（4 点 26 对，+0.51 次/组，p = 0.24，用时 1.07×）两轮预注册整组对照中，同等异步排法下“在途送达”相比“仅给新开始者”均**未测出整组做对数或墙钟时间优势**（仅在开发题 `scheduler × low` 上反复重现）。
2. **给出稀释诊断**：整组 8 次中只有约 2.4–3.7 次处于落板在途窗口；部分题基线本就容易做对；且约三成组（D 线 16/54 组）无笔记或来源错误，来源一对一错可造成 5–6 次的整组波动（配对标准差约 2.9 次，26 对仅够检出 ≥1.4 次/组）。
3. **再用 E 线定位机制**：当 E 线锁定 3 个既往表现有空间的低档配置、修复空笔记、并在同组内随机分摊同一份笔记时，受影响个体上显出 +44.1pp 的强因果效应；若忽略组内干扰按平均在途人数折算，对应的理论整组增量（`sched` +1.9、`eig` +1.4、`chess` +0.8 次/组）与 B/D 线在这三题上的整组点估计（+2.0、+1.67、+0.57）完全吻合。同时诚实指出：其中约 23% 受影响者源自写手延迟期补位，且局部救回同伴在 `eig` 上反增用时与 token——这完整解释了**为什么微观上很强的送达机制，在宏观整组指标上难以稳定兑现**。

### 4. 与 11/18 用户点过头的主句差在哪？主句改写建议（供用户决定）

[PROJECT_STATE_AGENTS.md](file:///private/tmp/claude-501/-Users-haitianzhu-Projects-Research/2cb455ea-4b1d-42ab-99f7-2d9a909e7cf5/scratchpad/review_neon_e1_end/PROJECT_STATE_AGENTS.md#L26) 中的 11/18 原主句是：
> “多个 agent 并行练同一道题时，谁先做成就把做法写成笔记，马上送给还在做的同伴；和只把笔记留给之后才开始的同伴相比，练完同样的 8 次尝试用时更少、做对更多（token 看实测）。两种做法排法相同，差别只来自送达的时机。”

**四处核心落差**：
1. **层级落差**：原主句说的是“练完同样的 8 次尝试（整组）”，B、D 线均未测出，E 线量的是“同组在途同伴（个体）”；
2. **指标落差**：原主句说“用时更少”，但 B 线（1.01×）、D 线（1.07×）、E 线（未过且 `eig` 反向 1.67×）全都不支持省时；
3. **范围落差**：原主句泛指“并行练同一道题”，现有证据仅支持 3 个选定的 Luna low 配置（且 `chess` 单独未过）；
4. **归因落差**：原主句写“差别只来自送达的时机”，但 E 线未区分“早到 vs 晚到”与“有笔记 vs 无笔记”。

**给用户的两条主句改写方案（决定权在用户）**：
- **方案 A（基于现有全部数据即可稳健成稿，定位为“机制测量＋端到端瓶颈诊断”论文）**：
  > 多个 agent 并行练同一道题时，不等整波的异步排法本身带来约两成墙钟提速；在相同异步排法下，将首个成功经验“在途送达”给正在做的同伴，虽未在多题整组 8 次的预注册对照中测出普遍的准确率或用时优势（B、D 线），但同组内随机化定位实验（E 线）表明，在基线易中途失败的特定低档配置上，它能将落板时在途同伴的正确率从 48.2% 提升至 92.3%；受影响席位有限、写手延迟补位、笔记来源失真以及“挽救未放弃同伴反增收尾用时”共同限制了局部机制向整组收益的转化。
- **方案 B（若用户计划再补 1–2 轮关键实验以保住“共享时机本身有效＋方法可落地”的更积极主张，须待第 6 节实验验证通过后方可使用）**：
  > 在存在显著中途失败或超时的并行求解配置上，将首个经验尽早（而非延后或仅向新尝试）送达给正在做的同伴，能显著提高在途尝试的求解成功率；但要将这一时机红利稳定转化为端到端的整组收益，需要消除写手延迟补位并协同设计早停/重置与笔记验证机制。

---

## 第 6 问：下一步的优化建议（最重要）

### 一、对 Astra 上午三条建议的评估

1. **Astra 建议 1（盲态写死只看公开数的入选规则，在新配置上验证，约 42 组 / 10.5–21 小时）**：
   - **判断：方向极对，但不可原样照搬“找新题”**。它直击 E 线最致命的外部效度短板（选点偏倚），但 C 线两批探查已经证明本机 Terminal-Bench 2.0 排除安全/生物题后几乎没有“没用过且难度居中”的新题。强找新题极易再次 0 题入选空烧机时。**改进版**：明确限定为“未参与 E 线选点的配置（旧题未测档位＋可用候选，含至少 1 个非 `low` 档位）”，用只看单臂基线的机械阈值筛选，并接受若筛选不出足够配置即以“适用边界窄”如实收尾。
2. **Astra 建议 2（同组直接比“早到 vs 晚到”，约 36 组 / 9–18 小时）**：
   - **判断：最值得排第 1 顺位，但必须修掉三个设计隐患**。(1) 必须先加**写手落板短暂挂起补位**，把刚开工十几秒的新人清出在途名单，否则测不到真正中段同伴的时机差；(2) **不要用统一的固定墙钟秒数延迟**（`eig` 不送中位剩余仅 97 秒，`chess` 单次等待动辄 200 秒，同一秒数在不同题意义完全不同），改用**按题预校准的“延迟 K 笔 Actor 请求”**（如按 E 线中位剩余请求数的一半定 K，避免秒数受 API 抖动和检查员耗时扭曲）；(3) 须把“延迟期间在途同伴提前放弃/超时”作为核心机制路径单列报告——若晚送组因迟到而提前放弃，这本身正是“时机有效”的机制，而非实验失败。
3. **Astra 建议 3（原样复验整组全送对全不送，24 对 / 48 组 / 12–24 小时）**：
   - **判断：不建议原样重跑**。B 线（24 对）和 D 线（26 对）已经证明在配对标准差 ≈ 2.9 次/组下，24 对只能检出 ≥1.5 次/组的超大效应；在老三题上重跑赢了也会被批挑题，在新题上重跑大概率再次欠把握度。**只有先完成方法本身的实质改进**（把局部收益放大、把错来源和收尾耗时打下来），再跑整组对照验证“新方法 vs 强基线”才值这 20 小时。

---

### 二、方法本身的四项改进（直接利用 E 线暴露的机制）

E 线清晰揭示了一个核心事实：**不送组一半以放弃/超时失败，送达组里新开工者 12/12（100%）且快，但已深陷 500–800 秒旧轨迹者仍易撞时限（如 `chess` `b09-a2/a4`），同时 Haiku 检查员在 `chess` 上耗掉了 83% 的总费用（$4.04/$4.86）并把 5 个已做对的送达同伴拖到时限**。方法上可以直接做四项低成本、高杠杆的改造：

1. **写手落板短暂挂起补位（Writer-Barrier Slot Hold）**：来源刚结束、写手正在写笔记的 10–30 秒内，暂不启动该槽位的下一个新尝试（设 30 秒超时保险）。几乎零墙钟代价，就能把约 1 席/组从“盲目裸跑”变成“开局带笔记”。（做科学对照时，基线 `new_only` 也应同步带上这一条，保证基线干净公平。）
2. **按受挫与沉没进度分流：短轨迹原地注入，长轨迹受挫直接“重置上下文＋带笔记”（Inject-vs-Restart）**：
   - 还在早期（如运行时间 < 150–200 秒、尚未卡死）的在途同伴：下一次请求**原地注入笔记**；
   - 已经深陷错误路径（例如已触发 `stop` 请求或已耗时超过单次时限的 40%–50%）的同伴：与其把笔记硬塞进几十轮被错误思路污染的上下文里（还多烧 token、容易拖到时限），不如在笔记落板或它调用 `stop` 时**拦截放弃并清空/压缩对话上下文，保留或重置容器状态、带着笔记重新求解**（或直接把 `stop` 工具改为“若有笔记则触发救生注入/重置，无笔记才正常拒绝/放行”）。从 E 线公开日志看，`sched` 后开工带笔记尝试仅需 110–220 秒即可稳过，远快于老轨迹里拖到 600–870 秒才交卷的同伴。
3. **送什么：在笔记里强制加入“来源通过检查员的自验命令与预期输出”**：
   - 目前笔记偏重做法，导致 `chess` 上送达同伴做对了仍反复被 Haiku 拦下直至超时、`eig` 上有人做对了仍自我怀疑放弃。让写手在相同字数上限内保留两段：**核心解法**＋**来源用于自检通过的最小验证命令/断言**，既能帮在途同伴更快产出检查员认可的证据（直接降 Haiku 费用和收尾时间），也能让接收者在来源万一有错时通过跑自检尽早发现而不是盲从。
4. **控制投递对象与错来源风险（防负迁移）**：
   - 不向已进入 `done` 验证循环的同伴推送（本身无后续请求，但日志和状态机更干净）；
   - 针对 D 线错来源一错毁全组的问题，在易出假阳性放行的任务上，可将“来源校验”加一道轻量硬条件（例如检查员首次一次放行、无 `cap_truncation` 才立即广播；或要求写手仅总结经执行输出证实的命令与结果），先把笔记链稳定性提上来再谈广播时机。

---

### 三、最值得做的四项后续实验（按优先级排序，适配 16 GB Mac、每组 15–30 分钟、$0.2–0.4）

> 共同工程前提：以下所有同组随机化实验，**从第一轮起就直接采用“固定每组送达人数的比例差／对数时间比条件随机化检验”为主检验**（不再用会受奇数组人数不均影响的总和差统计量），并且都在开跑前加入**写手 30 秒挂起补位**，使被随机化的名单真正对应中段在途同伴。

#### 优先级 1：同组“早到 vs 晚到”时机拆解实验（改进版 Astra 建议 2）
- **回答什么问题**：在信息内容完全相同的条件下，**“尽早送达”是否真的优于“晚些送达”**？从而把 E 线混在一起的“时机”与“信息有无”拆开。
- **怎么设计**：
  - **对照与随机化层**：同组内对写手落板时真正中段在途的同伴 1:1 随机分配（均衡分配，奇数组公平硬币）：
    - `immediate`：下一次 Actor 请求立即注入笔记；
    - `delayed`：延迟 **K 次 Actor 请求**后的第一次请求再注入同一份笔记（K 按题先用 2 个开发组校准，目标定在 E 线不送组中位剩余请求数的约 50%——例如 `sched` 约 K=8–10、`eig` 约 K=5–6，开发组不进正式分析；若延迟前已结束则按 ITT 保留）。
  - **选点**：`scheduler × low`（余量大、时间窗长）+ `largest-eigenval × low`（放弃早、测试“赶在放弃前送达”的时机窗）。
  - **主指标**：固定顺序两步——第一步：首次原生正确率差（按题等权，固定臂人数条件随机化单侧检验，α = 0.05）；第二步：个人剩余收尾用时对数比。**必报机制指标**：两臂实际收到比例、延迟期间提前放弃／交卷比例、收到后的正确率。
- **要多少组**：校准 4 组＋正式 2 点 × 16 组 = **36 组**（约 **9–16 小时**，**$8–14**，一台 16 GB Mac 两天内完成；按每组约 2.5–3 名真正中段同伴计，每臂约 45–50 人，可检出约 20–25pp 的差异）。
- **最可能的失败方式**：(1) K 设太小导致晚送组也赶在放弃前拿到笔记、两臂接近持平；(2) K 设太大导致晚送组多数提前放弃，实验虽显阳性却被批评退化成“送 vs 不送”（可在结果中明确用“赶在放弃前送达”来界定这一时机机制）；(3) 去掉写手延迟新补位后每组在途人数降至 2–3 人，若纯时机效应只有 10–15pp 会把握度不足。
- **对论文的价值**：**最高**。它是决定论文还能不能把标题和核心贡献留在“**共享时机（sharing timing）**”上的生死实验；无论正负（即使发现延迟 6 轮效果不减），都能给出极有洞察的系统结论。

#### 优先级 2：去停止工具（No-Stop）的同组随机化稳健性核验（高性价比防线）
- **回答什么问题**：E 线的 +44pp 效应到底有多少是“靠笔记救下被停止工具逼退的同伴”？**拿掉停止工具后，在途送达在准确率与收尾用时上还有多大优势？**（还能顺带检验：拿掉停止工具后，原本在 `eig` 上因不送组早早放弃导致的“送臂反而更慢 1.67×”是否会翻转成**既更准又更快**！）
- **怎么设计**：
  - **对照与随机化层**：完全复用 E 线的同组随机化（加写手缓冲、条件随机化检验），**只改一个因子：关闭 `stop` 工具**。
  - **选点**：优先跑 `scheduler × low (no-stop)` + `largest-eigenval × low (no-stop)`（若预算紧，先单跑 `scheduler × low (no-stop)` 或 `eig × low (no-stop)` 14 组作为诊断，但两题共 24 组合判更够发表门槛）。
  - **主指标**：第一步首次原生正确率差，第二步个人剩余收尾用时比（这里高度预期**两步方向一致**，因为不送组不能提前放弃，只能自己做到交卷或超时！）。
- **要多少组**：2 点 × 12 组 = **24 组**（约 **7–12 小时**，**$6–10**；单点摸底仅 12 组、3.5–6 小时、~$3–5）。
- **最可能的失败方式**：去掉停止工具后，不送同伴继续坚持反而把题做对了，导致正确率差收窄（例如从 +52pp 缩到 +15pp）；但即便如此，**收尾时间差与 token 节省**反而可能大幅显现——这会把机制从“防早停”清晰修正为“无早停时省时省钱、有早停时保正确率”，几乎是**稳赚不赔**的实验！
- **对论文的价值**：**极高且性价比最好**。同时堵死“停止工具伪影”和“为什么 E 线没省时”两大审稿攻击。

#### 优先级 3：盲态预注册单臂筛选规则的新配置验证（改造版 Astra 建议 1）
- **回答什么问题**：事先写死一条**只看无送达基线公开数据、不看送达臂**的入选规则，能否在**未参与 E 线选点的新配置**（尤其是 `medium`/`none` 档位或未入 E 线的任务）上预测并复现同组在途送达的正确率增益？
- **怎么设计**：
  - **盲态筛选（开发组不进检验，落选全公开）**：预先列出 6–8 个未用于 E 线的候选 `题 × 档位`（例如 `tune-mjcf × high`、`kv-store-grpc × low`、`sparql-university × none/low`、`large-scale-text-editing × low` 等，先从公开排除清单后剩余题里排定固定顺序），每点跑 2 组纯 `new_only`；仅当同时满足预设公开门槛（如至少 1/2 组在单次时限 60% 内出笔记、落板时平均真正中段在途 ≥ 2 人、基线未达天花板如未全交卷）即自动入选，凑满 **3 个配置**即止。
  - **正式阶段**：同组内同伴层随机化（加写手缓冲），主指标仅设一步（首次原生正确率差，固定人数条件随机化检验），避免分心。
- **要多少组**：筛查约 10–12 组＋正式 3 点 × 12 组 = **46–48 组**（约 **12–22 小时**，**$10–18**）。
- **最可能的失败方式**：(1) 题库难度断层导致凑不齐 3 个入选点（例如只入选 1–2 个）；(2) 在非 `low` 档位上基线足够强，效应远小于 E 线，36 组无法达到显著。
- **对论文的价值**：**高**（若想把论文结论从“三个挑出来的低档配置”提升到“可预先预测的一类配置”，这是必经之路；优先级略低于 1、2 是因为题库可用池已经非常浅，存在“筛不出 3 题”的现实风险）。

#### 优先级 4：改进版共享方法（受挫重置/注入＋含自验命令的笔记）对强基线的整组配对验证（替代原样 Astra 建议 3）
- **回答什么问题**：把上述方法改进整合后，能否在**整组 8 次的端到端指标（做对数、墙钟、token）**上真正打赢同样带写手缓冲的强基线 `new_only`？
- **怎么设计**：
  - **先做小规模开发调优（6–8 组，单独记账不入检验）**：在 `scheduler × low` 和 `chess-best-move × low` 上验证“受挫重置＋带自验命令笔记”确实能同时把 `chess` 的 `safety_ceiling` 压低、把 `eig`/`sched` 的整组做对和用时同时做优。
  - **正式整组配对**：**组级随机化**（每块内按封存顺序配对跑 `strong_new_only` vs `adaptive_midflight`，两组均带写手 30s 缓冲、新版写手、相同 8 次总尝试上限——“受挫重置”在同一尝试槽内完成上下文重置而不增加总尝试数）。
  - **主指标**：先定唯一主指标（每组 8 次首次原生做对数差，单侧配对随机化检验），整组墙钟比与总 token 比列为次要/描述指标，全部无笔记组与错来源组照算。
- **要多少组**：开发 6 组＋正式 2 点 × 12 对（48 组）= **54 组**（约 **14–26 小时**，**$12–22**）。
- **最可能的失败方式**：整组配对的来源质量方差（~2.9 次/组）依然过大，如果新方法在 8 次里只多对 1.0 次左右，24 对把握度仍不足 60%。因此务必**等优先级 1–2 的机制结果出来、且开发组确认有大增益后再启动**，不要盲目先烧 20 小时。
- **对论文的价值**：**高（锦上添花／升级为系统方法论文）**。如果前两项做成了“严谨的机制与边界发现”，这一项就能决定论文是停在“诊断性实证研究”还是更进一步给出“切实可部署的改进算法”。

---

## 没能核对的东西

按本次只读、不运行命令的审查约束，以及当前副本目录的文件范围，以下事项我**没有核对**（其中数值重算应由同时独立工作的 Astra 核验）：

1. **所有统计量的独立编程重算**：未运行 Python 独立验证 [ANALYSIS.json](file:///private/tmp/claude-501/-Users-haitianzhu-Projects-Research/2cb455ea-4b1d-42ab-99f7-2d9a909e7cf5/scratchpad/review_neon_e1_end/result/ANALYSIS.json) 的精确卷积尾概率 `142157/15850845241344`、200,000 次蒙特卡洛重分 p 值、10,000 次组重抽 95% 区间，以及 [CONDITIONAL_CHECK.json](file:///private/tmp/claude-501/-Users-haitianzhu-Projects-Research/2cb455ea-4b1d-42ab-99f7-2d9a909e7cf5/scratchpad/review_neon_e1_end/result/CONDITIONAL_CHECK.json) 的 200,000 次固定人数重分与文件 SHA-256 哈希。
2. **后两个单元 `SPLIT.json` 的独立种子重算**：Astra 读分前审计只重算了 `scheduler` 全部 13 组和 `largest-eigenval` 前 6 组；我确认了 [analyze.py](file:///private/tmp/claude-501/-Users-haitianzhu-Projects-Research/2cb455ea-4b1d-42ab-99f7-2d9a909e7cf5/scratchpad/review_neon_e1_end/package/analyze.py#L73-L79) 和 [evidence.py](file:///private/tmp/claude-501/-Users-haitianzhu-Projects-Research/2cb455ea-4b1d-42ab-99f7-2d9a909e7cf5/scratchpad/review_neon_e1_end/package/evidence.py#L8-L20) 在代码逻辑上会强制调用 `plan.draw` 校验所有组，但没有独立运行 `plan.draw` 重算 `largest-eigenval` 第 7–14 组和 `chess-best-move` 全部 13 组。
3. **Git 提交史、盲态时序与原始现场文件**：本目录不含 `.git`、锁文件 `LOCK.e1-low-*.json`、批准文件 `AUTHORIZATION.*.json`、原始原生评分目录 `grading/` 与 `grading2/`、账本数据库、`NOTE.json` 笔记原文、执行者完整对话轨迹（如 `b05-sp-a1` 触发 `image_generation_call` 的原始回复、`b03-sp-a4`/`b09-sp-a2` 长时间等待期间实际发生了什么、以及 `eig` 放弃却做对的容器状态），因此无法独立核验“提交次序／是否提前读分”“笔记实际质量”及“上游为何注入 `image_generation`”。
4. **未包含在本副本目录中的外围代码与论文草稿**：未读到 `package/` 之外的其他 E 线模块（如 `protocol.py`、`modes.py`、`review.py`、`accounting.py`、`budget.py`、`cleanup.py`）、上游基础包（`rsi_ours_v1_20261109`、`rsi_ladder_v1_20261109`、`opus_live_round_v1_20261109`）及 `paper_draft_v3_20261124/` 论文初稿原文。
