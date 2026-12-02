# [E 线轮末独立审查报告](/private/tmp/claude-501/-Users-haitianzhu-Projects-Research/2cb455ea-4b1d-42ab-99f7-2d9a909e7cf5/scratchpad/review_astra_e1_end/REPORT.md)

**总结的主判站得住**，在三个按旧成绩选定的配置上，分到送笔记的在途同伴首次原生评分正确率按配置等权高 **44.14 个百分点**，个人收尾更快未通过预定的联合判据。最需要更正的是“差别来自放弃或超时”这一因果解释，以及把“分到送”写成“马上收到”。

## 一、按严重程度排列的发现

**1．高｜已核实｜组内干扰限制了因果结论的范围。** 这个随机化比较能回答，在同一组约半数在途者获分配送达时，两侧的结局是否随分配而不同。四个运行槽共用，结束就补位，后开工者都能得到笔记。按现场开始和结束时间重建，64 名不送者中，**47 人**在自己结束前遇到了落板后新开工的同伴。**41 人**经历了“同组送侧有人结束 → 新人开工 → 自己结束”的顺序，三题分别为 22、5、14 人。资源竞争确有发生的机会，时间顺序本身无法说明是哪一次结束促成了补位，也无法给出对照侧因此多对或少对了多少。均衡分配还使自己的分配与其余同伴中获送的人数相关。在既定名单和分配规则下，随机化检验能反驳“这次分配对任何人的结局都无影响”，单凭它分不开自己的笔记效应和同伴效应。[调度代码第 56–78 行](/Users/haitianzhu/Projects/Research/10_rsiagent_self_improvement/rsi_ours_v1_20261109/groups.py:56) · [现场重算](/private/tmp/claude-501/-Users-haitianzhu-Projects-Research/2cb455ea-4b1d-42ab-99f7-2d9a909e7cf5/scratchpad/review_astra_e1_end/rows.out:3)。

总结第 103、105、215 行和根规则第 125–126 行的“受影响的那几个”“唯一不同的那几个人”，宜在另附说明中写成“**直接参与分配的在途同伴**”。1.9、1.4、0.8 次的乘法算对了。把它解释为整组收益，还要求改变送达比例时个人效应可沿用，且后开工者的成绩不随补位和负载改变。可用现有记录再按落板时**尚余几个位置未开始**分层，列出补位时刻、请求延迟、两侧结局。按实际重叠时长所作的比较只能作描述，因为活得久的人更容易遇到补位。[总结第 85–105 行](/Users/haitianzhu/Projects/Research/10_rsiagent_self_improvement/rsi_eline_result_v1_20261127/SUMMARY.zh-CN.md:85) · [根规则第 120–131 行](/Users/haitianzhu/Projects/Research/AGENTS.md:120)。

**2．高｜已核实的是结局分布，“差别来自……”没有依据｜限制机制解释。** 不送侧 32 个首次评分错误中，31 个以放弃或时限结束。这足以写成“错误集中在这两种结局”。25 名放弃者里，23 人曾请求停止被拒，22 人至少被拒两次，16 人被拒满五次。20 人在落板后仍被拒过，18 人在落板后至少被拒两次。送侧 4 名放弃者中，2 人曾被拒。规则在时限前半段最多拒绝五次。一旦越过半程或已被拒五次，下一次停止请求可获准。拒绝可能标记本来就做不下去，也可能改变继续工作的方式，不能把 22/25 当作归因比例。[总结第 61–70、203–208 行](/Users/haitianzhu/Projects/Research/10_rsiagent_self_improvement/rsi_eline_result_v1_20261127/SUMMARY.zh-CN.md:61) · [停止规则第 45–68 行](/Users/haitianzhu/Projects/Research/10_rsiagent_self_improvement/rsi_ours_v1_20261109/sending.py:45) · [按时刻重算](/private/tmp/claude-501/-Users-haitianzhu-Projects-Research/2cb455ea-4b1d-42ab-99f7-2d9a909e7cf5/scratchpad/review_astra_e1_end/rows.out:25)。

取消停止工具的反事实仍未知。C 线无停止工具时，largest-eigenval 的在途者是送侧 15/16 对、对照 10/19，large-scale-text-editing 是 19/23 对、9/20。两配置整组每 8 次多对 1.50，原始 p=0.03，Holm 后 0.09。有无停止工具的正确数差之差 p=0.76。方向提示收益可以伴随其他结束方式出现，但 C 按整组分配、在途者是事后子集，且其中一格在定第二批前已读分。它不能给出 E 的无停止工具效应。现有 E 数据较干净的描述是按**落板前**有无拒停分层。有记录者送 35/38 对、不送 22/36，没记录者 29/31 对、10/28。两层都有差，只给曾求停者送笔记可能漏掉收益。[C 线总结第 22–28、71–80 行](/Users/haitianzhu/Projects/Research/10_rsiagent_self_improvement/rsi_cline_lste_result_v1_20261125/SUMMARY.zh-CN.md:22) · [E 线设计第 37–41 行](/Users/haitianzhu/Projects/Research/10_rsiagent_self_improvement/rsi_eline_design_v1_20261127/DESIGN.zh-CN.md:37)。

**3．高｜已核实｜检查员、评分不稳和选点分别限制了什么可以推广。**

- **检查员。** 送侧交卷者 53/54 对，不送侧 29/30 对。其余结束方式合起来仍分别有 11/15、3/34 做对。首次原生评分覆盖所有 133 名同伴，所以优势不能只靠“把检查员放行记作正确”生成。投递钩子只给执行者加笔记，检查员不直接收这条提示。但执行者可能更会解题，也可能更会提供可核验的证据。检查员放行或退回又改变最终接受原生评分的工作状态。交卷是分配后的事件，“交卷者几乎都对”不能分开这两条路径。公开板上落板后记录的检查退回为送侧 17 次、涉及 13 人，不送侧 22 次、涉及 20 人。可再列首次申报、退回到再申报的时距和不同终局的原生分，不能由此恢复首次申报时的原生分。[投递代码第 3–14、30–36 行](/Users/haitianzhu/Projects/Research/10_rsiagent_self_improvement/rsi_ours_v1_20261109/delivery.py:3) · [退回事件重算](/private/tmp/claude-501/-Users-haitianzhu-Projects-Research/2cb455ea-4b1d-42ab-99f7-2d9a909e7cf5/scratchpad/review_astra_e1_end/diagnostics.out:13)。
- **评分。** eigenval 的 112 个位置有 11 个两次不一致，随机同伴中送侧 1 个由对变错，不送侧 2 个由错变对、1 个由对变错。该点差由 57.64 降至 45.83 个百分点。另两点共 220 个有双分的位置全一致。描述性地去掉 eigenval，余下两点等权差仍为 **37.39 个百分点**。复评支持合并方向，但两遍评分都可能受同一题的评分特性影响。来源是首个获放行者，39 个出笔记组中有 1 个来源首次原生评分错误，宜避免一概写“谁先做对”。[总结第 35–44、184–188 行](/Users/haitianzhu/Projects/Research/10_rsiagent_self_improvement/rsi_eline_result_v1_20261127/SUMMARY.zh-CN.md:35) · [敏感性重算](/private/tmp/claude-501/-Users-haitianzhu-Projects-Research/2cb455ea-4b1d-42ab-99f7-2d9a909e7cf5/scratchpad/review_astra_e1_end/diagnostics.out:14)。
- **选点。** 三个配置的历史两臂成绩都看过，scheduler 还是开发题。E 的尝试是新的，旧分没有进入检验。这支持对三个具名配置的合并判断，无法验证一条可在新配置上使用的筛选规则。chess 单项的锁定 p=0.0241，固定人数 p=0.0637，区间跨零，各点原本也只报不判。第 10 行只写“因为不送者常做不成才选”说轻了，第 183 行的披露较完整。B、C、D 后改问题再做 E，也不能把 E 的 p 当作整条研究路线的误报概率。[设计第 33–48 行](/Users/haitianzhu/Projects/Research/10_rsiagent_self_improvement/rsi_eline_design_v1_20261127/DESIGN.zh-CN.md:33) · [总结第 177–187 行](/Users/haitianzhu/Projects/Research/10_rsiagent_self_improvement/rsi_eline_result_v1_20261127/SUMMARY.zh-CN.md:177)。

**4．中｜已核实｜第二步判得对，“读法一致”容易误读。** 正确性过门后，时间这一步**判过、没通过**。锁定检验比较两臂剩余秒数之和的标准化差，奇数组允许多出来的一人换边，p=0.108999。补充检验固定每组实际送几人，比较各配置均值比的平均对数，p=0.022845。0.53–0.94 是按组重抽所得的均值比区间，和锁定检验用的统计量、参考分布不同，两者可以同时成立。建议另注“时间单项两种检验跨在阈值两侧，按事先写定的双门槛，未确认加速”。两份检验共用同一批人和结局，不能算两次独立重现。eigenval 的 1.67 倍是点估计，区间 0.90–3.00。“反而更慢”也应带上“点估计”。[总结第 14–25、46–59 行](/Users/haitianzhu/Projects/Research/10_rsiagent_self_improvement/rsi_eline_result_v1_20261127/SUMMARY.zh-CN.md:14) · [补充第 9–20 行](/Users/haitianzhu/Projects/Research/10_rsiagent_self_improvement/rsi_eline_design_v1_20261127/ADDENDUM_1.zh-CN.md:9)。

**5．中｜已核实｜名单、未实收和边界处理正确，标题与固定判词宜加注。** 我从现场的开始、结束、来源和落板时刻还原名单，按三个锁里的种子复现全部分配。42 组中 41 组干净，39 组有笔记，其中 1 组落板时已无人，38 组有人，36 组两边都有人。这 36 组按正确率比较是送侧高 25、相等 9、低 2。名单上提前结束者为零，133 人均有两次评分。“组干净、有评分”原则上含有分配后筛选，本轮唯一坏组尚无人获分配，实际没有由此损失已分配者。规则保留原抽签位置，以公开结束时刻排除落板前已结束者。距边界两秒只作标记。唯一一例 chess `b01-sp-a3` 落板后 1.687 秒结束，分到送、未实收、评分对。描述性去掉它，合并差从 44.14 变为 43.97 个百分点。[名单代码第 22–52 行](/Users/haitianzhu/Projects/Research/10_rsiagent_self_improvement/rsi_eline_v1_20261127/evidence.py:22) · [边界复算](/private/tmp/claude-501/-Users-haitianzhu-Projects-Research/2cb455ea-4b1d-42ab-99f7-2d9a909e7cf5/scratchpad/review_astra_e1_end/diagnostics.out:14)。

送侧实收 60/69，九名未收者来自 eigenval 四人、chess 五人，合计七名做对。不送侧实收 0/64。全部按原分配分析是正确的。57/60 对 32/64 的实收比较会选择能继续到下一次输入的人。建议另附措辞更正，将总结标题、第 7、25 行和根规则第 121、125 行的“马上收到”统一解释成“分配至下一次执行者输入送达”。第 16、27 行和根规则第 123、128 行已经给出了合适口径。[总结第 23–44 行](/Users/haitianzhu/Projects/Research/10_rsiagent_self_improvement/rsi_eline_result_v1_20261127/SUMMARY.zh-CN.md:23)。

**6．较低｜已核实｜故障处理合适，修复条件比事故略宽。** 停段前 6,997 份有结果的 Luna 回执中，只有 chess `b05-sp-a1` 含未知输出项。同一完整 HTTP 200 回复内有 `image_generation_call` 和正常 `program`。后段 1,813 份也未再遇到，全部 8,810 份有结果的回执都列有上游图片工具。修复沿用“已知中断、就地评分”的既有路径，保留原有故障优先次序，没有重发或执行那笔回复。**本轮采用终止该次尝试的处理更合适。** 丢掉图片项再执行后面的调用会改变解码和后续上下文，还要假设后面的动作可以脱离未获提供的工具使用而解释。[回执类型核对](/private/tmp/claude-501/-Users-haitianzhu-Projects-Research/2cb455ea-4b1d-42ab-99f7-2d9a909e7cf5/scratchpad/review_astra_e1_end/receipts.out:12) · [修复说明第 7–34 行](/Users/haitianzhu/Projects/Research/10_rsiagent_self_improvement/unoffered_item_ending_v1_20261127/README.zh-CN.md:7)。

实现只匹配异常类型和精确报错文字，记录请求号和项类型，但即使取不到这些元数据也会归为已知中断。没有把图片项、执行者身份或已完成回执设为必要条件。它是小范围接入，并非只能匹配这一例。两臂走同一代码，若未来某侧调用次数更多或工具选择改变，撞上它的概率仍可不同。下版宜收紧到已验证的回执条件。第 5 组照报不补符合开跑前规则，5 次已开始、4 次评分为错、1 次缺分、3 次未开始，无笔记、无人分配。后段从第 6 组起，新增分支实际触发零次。**没有随机同伴因这项修复被剔除或改判**，损失的是一个可能产生信息的完整组。指定离线测试 **66 项通过**。[修复代码第 31–71 行](/Users/haitianzhu/Projects/Research/10_rsiagent_self_improvement/unoffered_item_ending_v1_20261127/__init__.py:31) · [接入第 131–155 行](/Users/haitianzhu/Projects/Research/10_rsiagent_self_improvement/rsi_eline_v1_20261127/runner.py:131) · [设计第 104–108 行](/Users/haitianzhu/Projects/Research/10_rsiagent_self_improvement/rsi_eline_design_v1_20261127/DESIGN.zh-CN.md:104)。

## 二、独立重算与总结逐项对照

仅从指定的两份 `SCORE.json` 中提取 `rewards.reward`，以运行段和位置编号连接现场分配、投递及结束记录，再与三个公开记录、两份分析 JSON 对照。下表的 p 均为单侧，成对列出时依次为锁定检验、固定人数核对。区间均为 95%。[现场取数脚本](/private/tmp/claude-501/-Users-haitianzhu-Projects-Research/2cb455ea-4b1d-42ab-99f7-2d9a909e7cf5/scratchpad/review_astra_e1_end/ledger_rows.py) · [独立检验脚本](/private/tmp/claude-501/-Users-haitianzhu-Projects-Research/2cb455ea-4b1d-42ab-99f7-2d9a909e7cf5/scratchpad/review_astra_e1_end/recompute.py)。

| 首次评分 | 总结所报送／不送（正确数/人数） | 独立重算送／不送 | 总结差［区间］ → 重算 | 总结 p → 重算 p（锁定／固定） |
|---|---|---|---|---|
| scheduler | 26/26，12/25 | 26/26，12/25 | .52［.32,.72］ → .5200［.3214,.7200］ | .00001／.00003 → .00001206／.00003000 |
| largest-eigenval | 16/18，5/16 | 16/18，5/16 | .58［.36,.79］ → .5764［.3571,.7871］ | .0015／.0003 → .001549／.000345 |
| chess-best-move | 22/25，15/23 | 22/25，15/23 | .23［−.02,.48］ → .2278［−.0234,.4783］ | .024／.064 → .024089／.063730 |
| 三配置等权 | 92.3%，48.2% | 92.296%，48.156% | .44［.32,.57］ → .4414［.3161,.5686］ | 9×10⁻⁹／.000005 → 8.9684×10⁻⁹／1/200001 |

直接合计是 **64/69 对 32/64**。我以每组人数和正确人数计算所有允许分法的组合数，奇数组的两种臂大小都纳入，再按配置分母合并精确上尾。锁定统计量为 **0.495915**，精确 p 为 **142157/15850845241344**。论文要报的普通比例差是 **0.441405**。另用封存种子独立组内重分 20 万次，固定人数核对的总体尾部命中零次。再把同一条件检验完全枚举，得 **3.7433×10⁻⁹**。发布的 1/200001 是模拟分辨率，两者相容。“更保守”指新增发表门槛，并不保证每个 p 更大。[锁定结果第 5164 行起](/Users/haitianzhu/Projects/Research/10_rsiagent_self_improvement/rsi_eline_result_v1_20261127/ANALYSIS.json:5164) · [两种独立算法输出](/private/tmp/claude-501/-Users-haitianzhu-Projects-Research/2cb455ea-4b1d-42ab-99f7-2d9a909e7cf5/scratchpad/review_astra_e1_end/inference.out:1)。

| 复评或时间 | 总结 | 独立重算 |
|---|---|---|
| 复评正确性 | 仅 eigenval 变为 15/18 对 6/16，差 .46［.21,.72］，合并 90.4% 对 50.2%，差 .40［.27,.54］ | eigenval 差 .4583［.2071,.7238］，合并 90.444% 对 50.239%，差 .4021［.2691,.5396］，锁定 p=7.1955×10⁻⁹，固定人数 p=1/200001 |
| scheduler 剩余秒数 | 均值 204/694，中位 141/623，比 .29［.19,.45］，p=.000025／.00001 | 204.35/694.10，141.02/622.93，比 .2944［.1940,.4511］，p=.000025／.000010 |
| eigenval 剩余秒数 | 274/164，156/97，比 1.67［.90,3.00］，p=.95／.91 | 273.95/163.83，156.41/97.15，比 1.6722［.9037,2.9986］，p=.94824／.91014 |
| chess 剩余秒数 | 292/399，311/272，比 .73［.47,1.12］，p=.19／.10 | 291.59/398.94，310.58/271.77，比 .7309［.4711,1.1236］，p=.19336／.09718 |
| 时间合并 | .71［.53,.94］，p=.109／.023 | 配置均值比的几何平均 .71126［.53064,.94064］，20 万次分别命中 21,799、4,568 次，加一后 p=.108999／.022845 |

区间独立按配置重抽干净组 10,000 次，保留零同伴组，区间与发布值吻合到舍入精度。按配置和组号逐行核过总结表内全部 42 行的分数、人数和时间字段。eigenval 第 2 组最后一名执行者在 967.76 秒结束，写手在约 980.09 秒结束，表里的组用时 980 秒符合 `practice_seconds` 口径。三个配置的干净组平均用时重算为 1,406、991、1,459 秒，平均落板时间为 406、533、581 秒。[组时间取值第 130–139 行](/Users/haitianzhu/Projects/Research/10_rsiagent_self_improvement/rsi_eline_v1_20261127/analyze.py:130) · [分布和区间重算](/private/tmp/claude-501/-Users-haitianzhu-Projects-Research/2cb455ea-4b1d-42ab-99f7-2d9a909e7cf5/scratchpad/review_astra_e1_end/inference.out:5)。

| 结局、全部位置或成本 | 总结 | 独立重算 |
|---|---|---|
| 送侧各终局，按交卷／放弃／时限／检查截断列正确数与人数 | 53/54、3/4、8/10、0/1 | 53/54、3/4、8/10、0/1 |
| 不送侧各终局，同序 | 29/30、2/25、0/8、1/1 | 29/30、2/25、0/8、1/1 |
| 全部位置，按计划／开始／对／错／缺分／未开始 | scheduler 112/112/82/30/0/0，eig 112/112/55/57/0/0，chess 112/109/74/34/1/3 | 三行逐项一致，合计 **336/333/211/121/1/3** |
| 机器小时／总美元／其中 Haiku 美元／请求数 | sched 5.6/3.16/.87/4054，eig 3.9/2.25/1.15/5675，chess 5.9/4.86/4.04/6559 | 5.583/3.16438/.86993/4054，3.949/2.25438/1.14685/5675，5.915/4.85997/4.03664/6559 |
| 整轮与 token | 15.4 小时、$10.28，其中 Haiku $6.05，16,288 请求、2.56 亿 token，同伴平均 99 万对 110 万 | 15.447 小时、$10.27873，其中 Haiku $6.05343，16,288 笔含 3,738 笔计数请求，记账 256,018,184 token，同伴均值 986,603 对 1,098,463，比 .8982 |

各点同伴整次尝试的平均 token，送／不送依次为 64.60 万／119.59 万、87.33 万／70.71 万、142.24 万／126.48 万，均与总结的整数万口径一致。

**已核实的记录差异只需另附口径说明。** chess 公开评语记检查员 $4.03，逐组归属小计确为 $4.03371。含未归到具体组的请求是 $4.03664，故总结写 $4.04 正确。同一评语的成功重取样“6 处”少计第一段 1 处，两段共 **7 处**，总结已更正。2.56 亿是含两笔失败请求预留的记账量，按分析的两种用量估法则为 **253,900,273–254,156,273**。15.447 小时是四段 `CLEANUP.elapsed_seconds` 之和，首段发起到末段退出的日历跨度为 15 小时 43 分 44 秒。均不改变主判。[chess 公开评语第 4 行](/Users/haitianzhu/Projects/Research/10_rsiagent_self_improvement/rsi_eline_result_v1_20261127/e1-low-chess/PUBLIC_REVIEW.json:4) · [逐笔核账](/private/tmp/claude-501/-Users-haitianzhu-Projects-Research/2cb455ea-4b1d-42ab-99f7-2d9a909e7cf5/scratchpad/review_astra_e1_end/receipts.out:1) · [驱动日志第 1–13 行](/Volumes/Apple/ResearchRuntime/eline-v1/drive-eline-20261127.log:1)。

其余故障清单吻合。两个干净无笔记组均八人放弃、无来源。chess 第 8、11 组空笔记各重问一次成功。eigenval 第 1 组来源首次评分错，其三个同伴照计。该配置全部放弃者中 14/68 首评对。Luna 两次无结果重发均在 scheduler 不送侧，另有 eigenval 一次无工具调用。Haiku 无服务器错误重发。检查员截断 15 笔，按配置为 0、3、12，两处耗尽重采次数，分别是 eigenval 送而未收的 `b05-sp-a2` 首评错、chess 不送的 `b06-sp-a4` 首评对。内存读数过期等待 35+36+14+21=106 次，未解决的未知请求为零。[现场事件计数](/private/tmp/claude-501/-Users-haitianzhu-Projects-Research/2cb455ea-4b1d-42ab-99f7-2d9a909e7cf5/scratchpad/review_astra_e1_end/rows.out:24) · [总结故障清单第 177–190 行](/Users/haitianzhu/Projects/Research/10_rsiagent_self_improvement/rsi_eline_result_v1_20261127/SUMMARY.zh-CN.md:177)。

## 三、锁定、修复与读分次序

**已核实。** 本地时间依次为 00:18:41 设计提交，00:40:00 运行包、三锁和开跑前的名单澄清提交（`c7358d764`），00:40:40 驱动发起。06:32:36 scheduler 公开记录（`7aa3a1d3c`）。08:13:40 补充规则（`909e1c8a7`），08:19:40 核对程序（`6057782f6`）。10:35:28 eigenval 公开记录（`9cded8b7f`）。12:27:29 故障修复（`ba7146713`）。16:26:58 chess 公开记录（`632e77d8c`）。正式分析文件系统记录的创建时间为 **16:27:30**，条件核对文件为 **16:27:49**，两者于 **16:28:05** 提交（`7b4588834`，直接父提交就是 chess 公开记录）。四段运行锁摘要均与仓库一致，分析所指三份公开记录和核对所指分析文件的 SHA-256 也一致。开跑后原设计正文、三份锁、原判断和分析程序均无提交改动。新增了补充规则和核对程序，运行入口、README 和故障处理有明示改动。`f72981285` 仅把进度条目的 16:45 更正为 16:33。依据为 `git --no-optional-locks log/show/diff`、文件 `stat` 与各段 `WORK_START.json`。[总结第 218–223 行](/Users/haitianzhu/Projects/Research/10_rsiagent_self_improvement/rsi_eline_result_v1_20261127/SUMMARY.zh-CN.md:218)。

**没有依据认定提前读取或使用 E 原生分数。** 能证实的是已发布分析晚于三份公开记录和核对程序。补充规则是在 scheduler 的交卷、放弃和时间已经公开后写的，因此宜称“开跑后、读原生分前补定”。旧轮分数用于选点是明示事实。运行中自动评分、据检查员放行选来源，以及实验者读取原生分数，是三件不同的事。正式入口的独占锁仅保护同一输出目录，Git 和产物时间不能证明任何人或进程此前从未读过、或该入口在其他目录从未运行。[补充第 3、22–24 行](/Users/haitianzhu/Projects/Research/10_rsiagent_self_improvement/rsi_eline_design_v1_20261127/ADDENDUM_1.zh-CN.md:3) · [分析入口第 202–235 行](/Users/haitianzhu/Projects/Research/10_rsiagent_self_improvement/rsi_eline_v1_20261127/analyze.py:202)。

## 四、论文最多可以写的一句话

**中文**　在按既往成绩选定的 scheduler、largest-eigenval 和 chess-best-move 三个 Luna low 配置上，使用停止工具、Haiku high 检查员和当前写手时，我们将笔记写好时仍在执行的 133 名同伴在各自组内随机分配，下一次输入送达笔记一侧的首次原生评分正确率比本次尝试不送的一侧高 44.1 个百分点（配置等权 92.3% 对 48.2%，按组重抽的 95% 区间为 31.6–56.9 个百分点，预定单侧随机化 p=8.97×10⁻⁹）。

**English**　Across three Luna-low configurations selected using prior results (scheduler, largest-eigenval, and chess-best-move), with the stop tool, Haiku-high verifier, and current note writer, the 133 peers still working when their group’s note became available were randomized within groups, and those assigned to receive it at their next input had a 44.1-percentage-point higher first-pass native grading success rate than those assigned to have it withheld for that attempt (equally weighted across configurations, 92.3% vs. 48.2%, group-bootstrap 95% CI 31.6–56.9 points, prespecified one-sided randomization p=8.97×10⁻⁹).

**应紧接着交代整组结果。** B 的 24 对整组每 8 次多对 0.63 次，区间 −0.13 至 1.38，原始 p=0.079，Holm 后 0.24。D 的 26 对为 +0.51，区间 −0.60 至 1.57，p=0.24。整组用时比分别为 1.01、1.07。两轮预定整组正确数检验均未通过，也未排除小收益。11/18 用户同意尝试的主句同时要求**整组八次做对更多、墙钟更短**。E 改了分配层级、分析人群和时间起点，只在个人正确性上过门。三个结果可以并排，不宜合判。[B 总结第 16–24 行](/Users/haitianzhu/Projects/Research/10_rsiagent_self_improvement/rsi_bline_v2_result_v1_20261121/SUMMARY.zh-CN.md:16) · [D 总结第 16–23 行](/Users/haitianzhu/Projects/Research/10_rsiagent_self_improvement/rsi_dline_result_v1_20261126/SUMMARY.zh-CN.md:16) · [11/18 主句](/Users/haitianzhu/Projects/Research/AGENTS.md:25)。

**不能写**“实际读笔记使成功率翻倍”“早到胜过晚到”“三个配置各自有效或能推广到这类难题”“取消停止工具仍能提高 44 个百分点”“收益来自说服检查员或阻止放弃”“全送使整组更快、更多正确、更省 token”，也不能据此宣称持续学习或跨题迁移。

## 五、下一步的优先级

以下是独立备选预算，均按一台 16 GB Mac、每组 15–30 分钟和 $0.2–0.4 估算。若只开一轮，我选第一项。

### 1．同一份笔记早到对晚到

先用两次评分完全一致的 scheduler 和 chess。落板时照 E 在组内随机，一侧下次执行者输入送，另一侧在落板满 **60 秒**后的首次输入送，提示、笔记、检查员和停止规则相同。主指标是所有入名单者的首次原生正确率差，配置等权，同时锁定实收率、两臂实际延迟及时间差为描述指标。晚送前结束者保留原分配。

每配置 20 组，共 **40 组，10–20 小时，$8–16**。现有两题不送者中，43/48 有下一次输入，40/48 在满 60 秒后仍有输入机会，故延迟有现场依据。风险是部分人两策略会在同一输入收到，另一些人晚侧完全收不到。须公布这两类比例，若晚侧大量未收，只能解释为延迟政策的代价。它最直接回答论文标题中的“时机”，阳性或阴性都有辨别力。[输入时刻重算](/private/tmp/claude-501/-Users-haitianzhu-Projects-Research/2cb455ea-4b1d-42ab-99f7-2d9a909e7cf5/scratchpad/review_astra_e1_end/diagnostics.out:1)

### 2．在新配置上验证事先写死的入选规则

先列并封存四个合规候选及顺序，优先未用任务族，若只能用旧题新档位就标明。每配置先做 3 个仅给后来者的筛选组。例如预定至少 2 组出笔记、合计至少 6 名在途者、其中首次评分错误至少三分之一。按顺序取最多三个合格配置，每个另做 12 个正式组，落板时组内随机送／不送，主指标为正式配置等权的首次正确率差。完整公布落选者，筛选数据不入主检验。

三个入选时 **48 组，12–24 小时，$9.6–19.2**，仅两个入选为 **36 组，9–18 小时，$7.2–14.4**，不足两个则在 12 个筛选组后报覆盖不足。风险是小样本阈值不稳、无合适新配置，以及只选中会出笔记的配置。它能把“看过两边，挑三个有差的点”推进为能前瞻执行的适用条件，旧题新档位只支持档位外推。[本轮选点和题库限制](/Users/haitianzhu/Projects/Research/10_rsiagent_self_improvement/rsi_eline_design_v1_20261127/DESIGN.zh-CN.md:33)

### 3．把拒停时刻用作一次可检验的救援机会

在 scheduler、eigenval 用独立新组，此前在途者暂不投递。若已有笔记而该同伴第一次在落板后请求停止、且按原规则本应被拒，当场在同配置、同组触发次序上按预封存随机序列分配“原拒停反馈加笔记”或“仅原反馈”。保持拒停规则及次数上限、时限、检查员和后开工者送法一致。以触发者首次原生正确率差为主，同时报每组触发数、额外秒数、token 和复评。触发先于本人这次分配，避免按最终是否放弃倒选样本。

每配置 24 组，共 **48 组，12–24 小时，$9.6–19.2**。E 两题不送者中分别有 15/25、11/16 人在落板后被拒停，说明有触发机会。风险是同组只有一个触发者或触发过晚，应预定跨组平衡及人数不足的判法，eigenval 需并报复评。它能检验方法是否能在原本就要重试的输入上救回尝试。E 中落板前无拒停者也有大差，故现阶段没有理由把普遍早送替换成“只救求停者”。若研究目标改为估计**移除工具**的作用，需要把有无工具在组级随机，再在各组内随机送／不送，另报两种设置产生的名单人数。

### 4．整组全送对全不送，只为检验原主句投入

在固定配置、同版写手和调度器下，按配置和相邻时段配对，块内随机两组的顺序。一组全部在途者送，另一组全不送，后开工者两边均送。主指标每组计划 8 次中的首次原生正确数，先过才判完整组墙钟，无笔记、坏组、缺分及极端填法预定照报，另列成本。若使用三个已选点，结论仍限于这些配置。

**24 对、48 组，12–24 小时，$9.6–19.2**。按 D 的配对差标准差约 2.89、单侧 5%、80% 把握度粗估，只够找每组约 **1.5 次**的大收益，每组 0.5 次约需 **207 对、414 组，104–207 小时，$83–166**。最可能仍是正点估计加宽区间。只有这个层级能直接回答八次总正确数和墙钟，若坚持 11/18 主句，它的逻辑优先级升到第一，小预算下不应许诺检出半次收益。[D 线精度依据](/Users/haitianzhu/Projects/Research/AGENTS.md:115)

前三个实验若要发表确认性判断，宜在开跑前把**报告的效应量及重分统计量写成同一个量**，用既有名单模拟检出能力，再冻结单一主判断。现有三个配置足以校准人数、投递机会和预算，不宜再用来挑哪套检验能过。

## 六、未能核对的事项

没有覆盖全机、不可改写的文件访问日志，无法独立证明历史上绝对只读过一次分。没有检查候选内容、私有思考、题目测试或参考解，因此不能核实哪一步真正解出了题、检查员为何放行、两次原生评分哪次更接近真值。缺失的 chess 第 5 组完整结局、全送／全不送、取消停止工具和保证两侧都实收后的纯时间效应，均无本轮反事实观测。两份无结果的 Luna 请求也没有上游回执可核工具表。

全局余额未读取。D 结束时报告的 Haiku $99.29、Luna $116.11 加上本轮逐笔费用，与报告的 $105.34、$120.34 按美分舍入后相符。本次只在审查工作目录写入脚本、临时测试产物和报告，研究仓库、运行现场及论文均未修改。需要的更正宜另发轮末说明，保留封存文件和已发布总结。[D 线期末账数](/Users/haitianzhu/Projects/Research/10_rsiagent_self_improvement/rsi_dline_result_v1_20261126/SUMMARY.zh-CN.md:200)。
