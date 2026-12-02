# [F 线轮末审查](/private/tmp/claude-501/-Users-haitianzhu-Projects-Research/daf747bf-d554-41ac-8ec0-f48bfa9897d4/scratchpad/astra_fline_review/REPORT.md)

**F 线的两项预定结论站得住。** 在两个按 E 线成绩选定的配置上，117 名在途同伴按组内分配比较，送达侧首次做对率高 **37.84 个百分点**，落板到尝试结束的时间比为 **0.352**。需要另出补充说明的主要是跨轮因果归因、E 线一人的分类，以及故障清单；这些问题均未改变 F 线的主检验。

## 按严重程度排列的发现

**1．高｜没有依据｜把 F 的结果解释成 E 的成因。** F 证明，在 scheduler × low、拿掉停止工具且先等写手的条件下，仍可观察到很大的分配差异。E、F 的 scheduler 差分别为 +0.412、+0.556，“差别没有变小”作为两个点估计的描述成立。它不能证明 E 的差别有多少来自停止工具。largest-eigenval 的 +0.519、+0.201 也不能说明 E 的差别“多半来自救回放弃的人”。两轮还改变了补位、入组人群和检验，F 的点又由 E 的成绩选出。E 时间未过也不能只归因于放弃，其锁定统计量用两臂剩余秒数之和，奇数组导致人数不等，另一个统计量给出了不同的 p。建议 F 总结补充 1 和根目录状态说明分别保留两轮实测值，撤回成因和份额的判断。设计本来就明确排除了这种归因。[F 总结第 28、80–82、196、203 行](/Users/haitianzhu/Projects/Research/10_rsiagent_self_improvement/rsi_fline_result_v1_20261128/SUMMARY.zh-CN.md:80) · [F 设计第 115 行](/Users/haitianzhu/Projects/Research/10_rsiagent_self_improvement/rsi_fline_design_v1_20261127/DESIGN.zh-CN.md:115) · [根目录第 140 行](/Users/haitianzhu/Projects/Research/AGENTS.md:140) · [E 补充第 30 行](/Users/haitianzhu/Projects/Research/10_rsiagent_self_improvement/rsi_eline_result_v1_20261127/SUMMARY_ADDENDUM_1.zh-CN.md:30)

**2．高｜已核实｜半数送达下的比较不能直接外推到整组。** 不送的 59 人中，eig 有 30/32、scheduler 有 27/27 在结束前遇到落板后开工的新人。其中分别有 25、23 人经历了“送侧有人结束 → 新人开工 → 自己结束”的顺序；这 48 例不能逐例认作前人腾出的那个名额。每组固定送几人，还使一个人自己的分配与其余同伴获送的人数相关。随机化检验可反驳“这次分配对任何人的结局都无影响”，不能拆出自己的笔记效应、同伴效应或负载变化的贡献。总结第 26 行说得准确，第 202 行“唯一不同的那几个人”容易漏掉后来者的开工时间。建议明确写出 **57/59** 和政策覆盖比例。把差乘以在途人数得到的每组 +0.6、+1.7 次，只宜用作下一轮的乐观规划情景。[核算输出](/private/tmp/claude-501/-Users-haitianzhu-Projects-Research/daf747bf-d554-41ac-8ec0-f48bfa9897d4/scratchpad/astra_fline_review/tmp/audit.out:13) · [F 总结第 96–103 行](/Users/haitianzhu/Projects/Research/10_rsiagent_self_improvement/rsi_fline_result_v1_20261128/SUMMARY.zh-CN.md:96)

**3．高｜已核实｜收尾更快成立，首次做出正确解的时间未测。** eig 不送侧 17 人做到时限，11 人末态首评正确，复评仍有 9 人正确。达到时限也照常评分，所以“检查员放行才算对”不能制造这里的正确率差；但放行会冻结当时的答卷，继续做可能改好也可能改坏。记录也不能证明这 11 人都曾拿着正确解请求放行。scheduler 不送侧 16 个时限结局里有 1 个做对，“做到时限、做错”同样应加上人数。建议把时间写为**有检查员和时限的协议下，每次尝试从落板到结束的墙钟时间**。第 55 行还混用了两个起点：scheduler 全部 33 名分到送者从落板到交卷的中位数是 147.2 秒；32 名实收者从收到到交卷的中位数是 **113.3 秒**，应分别注明。三种事后读法给出了它的边界。[F 总结第 47、63–68 行](/Users/haitianzhu/Projects/Research/10_rsiagent_self_improvement/rsi_fline_result_v1_20261128/SUMMARY.zh-CN.md:63) · [按结局和观察窗口复算](/private/tmp/claude-501/-Users-haitianzhu-Projects-Research/daf747bf-d554-41ac-8ec0-f48bfa9897d4/scratchpad/astra_fline_review/tmp/audit.out:13)

- 按原分配保留全体，把各臂时限者的剩余秒数相加、除以该臂全部人数。时限这一项在“不送减送”的均值差中，eig 占 **180 秒**，总差 **203 秒**；scheduler 占 **865 秒**，总差 **803 秒**。后一项超过总差，因为其他结局的贡献方向相反。这是观测均值的算术拆分，不能当成时限或放行的因果百分比。
- 只在最终交卷者中描述，送／不送平均剩余时间仍是 eig **147／365 秒**、scheduler **256／476 秒**。交卷受分配影响，两侧交卷者的构成不同。
- 统一看落板后 **120 秒**，此时两点都还无人因时限结束。已经交卷且末态首评正确的人，eig 为 **7/25 对 1/32**，scheduler 为 **13/33 对 2/27**。把每人的观察时间封顶于 120 秒，两臂均值分别为 **103.3／118.2 秒、109.5／115.5 秒**。早期方向仍在，幅度明显依赖时间口径。120 秒是读分后选的窗口，只作描述。没有中间答卷的原生评分，无法估计“早了多少秒做对”。

**4．中｜已核实｜E 线“刚补位”的 31 人有一人不在写手工作期间补位。** 上轮核对实际用的是“落板时开工不足 25 秒”。31 人满足这个条件，其中 30 人在来源结束之后开工。eig 第 1 组的不送者 a6 在 a4 放弃后开工，比来源 a5 结束**早 9.30 秒**，落板时已做 19.92 秒。照 E 补充的年龄口径，F 并排表 **15/17 对 4/11** 完全正确；严格按“来源结束前已开工”，则为 **15/17 对 4/12**，两点等权差从 **0.4652** 变为 **0.4804**。scheduler 不变。F 的 117 人全部满足严格口径。建议给 E 补充和 F 并排表另加这条口径说明，第 43 行也区分“刚开始”和“写手期间补位”。[E 核对代码第 17–29 行](/Users/haitianzhu/Projects/Research/10_rsiagent_self_improvement/eline_endreview_check_v1_20261127/check_claims.py:17) · [E 的 a6 与同组来源记录](/Users/haitianzhu/Projects/Research/10_rsiagent_self_improvement/rsi_eline_result_v1_20261127/e1-low-eig/PUBLIC_REVIEW.json:4200) · [两种口径的独立输出](/private/tmp/claude-501/-Users-haitianzhu-Projects-Research/daf747bf-d554-41ac-8ec0-f48bfa9897d4/scratchpad/astra_fline_review/tmp/accounts.out:25)

**5．中｜已核实｜两份公开审查意见和故障清单有三处可定位的错漏。** 建议另发勘误，保留原锁和原结果。

| 事项 | 已发布 | 现场证据及处理 |
|---|---|---|
| 检查员写满上限 | eig 4 次、scheduler 4 次，共 8 次 | **实际 3+2=5 笔截断**。eig 第 13 组同一位置连续 3 笔，另 1 行是重采耗尽。scheduler 第 9、12 组各 1 笔，各另有 1 行重采处理。我的公开审查代码既输出日志行数，也输出按事件类型筛出的截断笔数，混读两个字段就得到 8。应分别报 5 笔截断、2 条重采处理、1 处耗尽。 |
| eig 第 10 组写手重试 | 第一次“不够具体” | 拒绝记录写的是 **2,118 字符，超过 2,000 上限**。第 5 组才是空笔记。38 组一次写成、2 组第二次写成仍正确。 |
| scheduler 第 7 组代理拒绝 | 故障清单未列 | 落板前有 3 次 CPA 拒绝，a4、a1、a3 分别记等待 51、50、44 秒。账本标记未发到上游、费用为零，已含在请求记录数。它们与整轮 3 笔已发后断流重发是不同事件。我的公开汇总代码漏列了这份日志。 |

证据分别在 [eig 截断事件](/Volumes/Apple/ResearchRuntime/fline-v1/rsi-fline1-f1-low-eig-2/transport/CAP_TRUNCATIONS.jsonl:1)、[scheduler 截断事件](/Volumes/Apple/ResearchRuntime/fline-v1/rsi-fline1-f1-low-sched-1/transport/CAP_TRUNCATIONS.jsonl:1)、[写手拒绝原因](/Volumes/Apple/ResearchRuntime/fline-v1/rsi-fline1-f1-low-eig-2/notes/b10-sx/writer/1/NOTE_REJECTED.json:1)、[代理拒绝事件](/Volumes/Apple/ResearchRuntime/fline-v1/rsi-fline1-f1-low-sched-1/transport/CPA_REFUSALS.jsonl:1) 和 [审查程序第 23–44、164–170 行](/Users/haitianzhu/Projects/Research/10_rsiagent_self_improvement/rsi_fline_v1_20261127/review.py:23)。

**6．中｜已核实｜配置选择、复评和来源限制了适用范围。** 两个点都是看过 E 两臂结果后选出的，scheduler 是开发题，F 全部 40 组都有笔记。锁定的 p 适用于这一轮给定配置的分配，不能充当从 B 线开始一路选题、改问题的总误报率。eig 的 160 个位置两次评分有 33 个不同，其中送侧同伴 4 个、不送侧 9 个；scheduler 的 160 个全一致。eig 首评与复评的正确率差分别为 +0.201、+0.215，单点精确 p 为 0.0878、0.1323；重抽区间与随机化检验构造不同。建议把“eig 只是同向”限定在**正确率**，其时间比是 0.513，单点描述性 p 为 0.000040。4 个首评错误的来源组全部保留，同伴送 4/5、不送 4/6；其中 3 个来源复评转对，另有 3 个原来正确的来源转错。不能据这四组认定“错误笔记也有效”。6 名分到送而未收者全部交卷、首评全对，删掉他们会按处理后的行为选人。总结第 172 行宜写“未系统抽取不依赖笔记的配置”；eig 不送侧已有 23/32 做对。[F 设计第 26–37 行](/Users/haitianzhu/Projects/Research/10_rsiagent_self_improvement/rsi_fline_design_v1_20261127/DESIGN.zh-CN.md:26) · [两次评分记录](/Users/haitianzhu/Projects/Research/10_rsiagent_self_improvement/rsi_fline_result_v1_20261128/ANALYSIS.json:6812) · [核算输出](/private/tmp/claude-501/-Users-haitianzhu-Projects-Research/daf747bf-d554-41ac-8ec0-f48bfa9897d4/scratchpad/astra_fline_review/tmp/audit.out:10)

**7．低｜有争议｜“第一次测出时间好处”需要写清对照。** 在 B–F 线、排法相同、专门比较是否给在途同伴送达的**正式预定判断**中，这个说法成立。B 的主用时比 1.01，开发题 scheduler 的 0.59 单列；B 对按波同步的次要比较已有 0.78、p=0.0007，包含调度差异。C 最终两题的整组主用时比 0.83、p=0.175；D 的用时本来就只报不判；E 的锁定时间检验 p=0.109，开跑后补定的核对 p=0.023，未通过联合判据。建议直接写“F 是 B–F 线中首次按预定规则确认在途同伴的**落板后收尾时间**缩短”。[B 总结第 66、71–82 行](/Users/haitianzhu/Projects/Research/10_rsiagent_self_improvement/rsi_bline_v2_result_v1_20261121/SUMMARY.zh-CN.md:66) · [C 总结第 25 行](/Users/haitianzhu/Projects/Research/10_rsiagent_self_improvement/rsi_cline_lste_result_v1_20261125/SUMMARY.zh-CN.md:25) · [D 总结第 23 行](/Users/haitianzhu/Projects/Research/10_rsiagent_self_improvement/rsi_dline_result_v1_20261126/SUMMARY.zh-CN.md:23) · [E 总结第 21 行](/Users/haitianzhu/Projects/Research/10_rsiagent_self_improvement/rsi_eline_result_v1_20261127/SUMMARY.zh-CN.md:21)

## 独立重算

下表均先列送、再列不送。eig 指 largest-eigenval × low。脚本从现场开工登记、位置结束锁、屏障和逐请求笔记哈希重建名单，每个位置的两份评分各只取 `rewards.reward`。对组内总人数 (n)、做对人数 (s)、固定送达人数 (k)，枚举送侧做对 (i) 人的权重 `C(s,i) × C(n−s,k−i)`，先卷积各组再按两题等权比例差取含等号的上尾。时间独立重分 200,000 次，沿用锁定种子并作加一校正；区间按题分别重抽整组 10,000 次。没有调用仓库的判断程序。[核算脚本](/private/tmp/claude-501/-Users-haitianzhu-Projects-Research/daf747bf-d554-41ac-8ec0-f48bfa9897d4/scratchpad/astra_fline_review/audit.py:94) · [统计输出](/private/tmp/claude-501/-Users-haitianzhu-Projects-Research/daf747bf-d554-41ac-8ec0-f48bfa9897d4/scratchpad/astra_fline_review/tmp/audit.out:1) · [正式分析](/Users/haitianzhu/Projects/Research/10_rsiagent_self_improvement/rsi_fline_result_v1_20261128/ANALYSIS.json:6374)

| 项目 | 总结 | 独立重算 |
|---|---|---|
| 首评正确，eig／scheduler | 23/25 对 23/32；33/33 对 12/27 | 相同。单点精确 p 分别为 64/729、8/1594323 |
| 首评两点等权 | 96.0% 对 58.2%，差 0.38，p=1.6×10⁻⁶ | 96.000% 对 58.160%，差 0.378403，95% 区间 0.2459–0.5077。p=1888/1162261467=1.62442×10⁻⁶ |
| 时间均值、中位数 | eig 213 对 416 秒（143 对 481）；scheduler 256 对 1059 秒（147 对 1288） | 均值 213.26／416.01、255.93／1058.78。两点比 0.51265、0.24173；单点重分分别命中 7、0 次 |
| 合并时间及 Holm | 0.35（0.28–0.44），p=1/200001；两项通过 | 0.352023（0.2750–0.4383），联合重分命中 0 次。首评做对先过 0.025，时间再过 0.05。1/200001 是模拟分辨率下限 |
| 复评 | eig 21/25 对 20/32；合并差 0.39，p=2.3×10⁻⁵ | scheduler 仍为 33/33 对 12/27；合并差 0.385278（0.2319–0.5417），p=2207818/94143178827。时间先过 Holm，做对再过。无缺分，最坏填法相同 |
| 在途者结局，首评对／人数 | 交卷 53/54 对 23/26；时限 2/3 对 12/33；其他 1/1 对 0 人 | 逐项相同。实际收到者 50/52，对照中落板后仍有请求者 33/57。按原分配直接合计 56/58 对 35/59 |
| 全部位置 | eig 160 开始、132 对、28 错；scheduler 160 开始、145 对、15 错 | 共计划并开始 320，首评 277 对、43 错、0 未知、0 未开始；复评 127+145=272 对。eig 交卷 108/126、时限 23/33、其他 1/1；scheduler 交卷 144/144、时限 1/16 |
| 组、来源、屏障 | 40 个干净组；平均组用时 1285／1642 秒，落板 522／430 秒；每组在途 2.85／3 人 | 相同。来源首评 16/20、20/20；屏障 40 次由笔记放行，11.75–39.05 秒，38 组实际挡过下一位置的登记，0 次超时，等待中 0 个新登记。40 组送侧比例高／平／低为 19／20／1 |
| 花费、请求、token | eig $5.46、10,959 笔；scheduler $4.65、6,214 笔；合计 $10.11，Haiku $4.42，3.07 亿 token | 按运行名只读汇总两本账，分别 $5.458870、$4.654234，合计 $10.113105，其中 Haiku $4.421130；17,173 笔，记账 307,042,935 token。在途者整次尝试均值 119.53 万对 217.87 万，比例 0.549，包含落板前消耗 |
| 时长及其余故障 | 16.5 小时，首段自检失败；Luna 断流重发 3、无工具回复 66、过期内存等待 142 | 三段过程计时共 16.548 小时，驱动首尾 16 小时 39 分 30 秒。首段 0 组、0 请求、清理通过；断流 1+2，均已按规则释放并重发，未解决未知 0；无工具 39+27，等待 105+37。Haiku 服务器错误重发 0，放弃及拒绝停止均 0。其余错漏见发现 5 |

组成本与整轮成本亦分别核过。整轮还含未归到正式组的 16 笔、$0.002656，报告到美分不受影响。开跑前记载的 Haiku $105.34、Luna $120.34 加本轮增量，按美分与 $109.76、$126.03 相符。[账本核算](/private/tmp/claude-501/-Users-haitianzhu-Projects-Research/daf747bf-d554-41ac-8ec0-f48bfa9897d4/scratchpad/astra_fline_review/accounts.py:10) · [逐提供方输出](/private/tmp/claude-501/-Users-haitianzhu-Projects-Research/daf747bf-d554-41ac-8ec0-f48bfa9897d4/scratchpad/astra_fline_review/tmp/accounts.out:1) · [驱动日志](/Volumes/Apple/ResearchRuntime/fline-v1/drive-fline-20261127.log:1)

**每组核对。** 每格依次为「8 次里做对数 · 组用时秒 · 落板秒 · 等写手秒 · 送侧对/人数 · 不送侧对/人数」。40 行所有数值与总结相同，两个臂人数之和也与逐组在途数相同。第 10 组文字备注的错误见发现 5。[总结原表](/Users/haitianzhu/Projects/Research/10_rsiagent_self_improvement/rsi_fline_result_v1_20261128/SUMMARY.zh-CN.md:105) · [逐行比对代码](/private/tmp/claude-501/-Users-haitianzhu-Projects-Research/daf747bf-d554-41ac-8ec0-f48bfa9897d4/scratchpad/astra_fline_review/audit.py:82)

| 组 | largest-eigenval | scheduler |
|---:|---|---|
| 1 | 6 · 935 · 358 · 22 · 1/1 · 2/2 | 7 · 1956 · 342 · 13 · 2/2 · 0/1 |
| 2 | 6 · 1177 · 454 · 21 · 1/1 · 1/2 | 8 · 574 · 246 · 14 · 2/2 · 1/1 |
| 3 | 7 · 1437 · 360 · 12 · 1/1 · 1/1 | 8 · 678 · 324 · 13 · 2/2 · 1/1 |
| 4 | 7 · 1827 · 594 · 14 · 2/2 · 1/1 | 8 · 802 · 367 · 16 · 2/2 · 1/1 |
| 5 | 6 · 1358 · 448 · 27 · 1/1 · 0/2 | 7 · 1802 · 395 · 17 · 2/2 · 0/1 |
| 6 | 7 · 1473 · 427 · 14 · 1/1 · 1/1 | 7 · 1948 · 481 · 14 · 2/2 · 0/1 |
| 7 | 6 · 1963 · 1418 · 16 · 1/1 · 2/2 | 7 · 2101 · 281 · 14 · 1/1 · 1/2 |
| 8 | 6 · 610 · 306 · 13 · 2/2 · 0/1 | 7 · 1986 · 1289 · 16 · 2/2 · 0/1 |
| 9 | 7 · 1216 · 347 · 20 · 1/1 · 2/2 | 6 · 1844 · 501 · 12 · 1/1 · 0/2 |
| 10 | 8 · 1017 · 605 · 39 · 2/2 · 1/1 | 7 · 1927 · 409 · 16 · 1/1 · 1/2 |
| 11 | 7 · 946 · 376 · 16 · 1/1 · 2/2 | 6 · 2146 · 261 · 18 · 1/1 · 0/2 |
| 12 | 7 · 592 · 172 · 13 · 1/1 · 2/2 | 8 · 1844 · 556 · 16 · 1/1 · 2/2 |
| 13 | 6 · 1778 · 235 · 15 · 2/2 · 1/1 | 7 · 1801 · 635 · 12 · 2/2 · 0/1 |
| 14 | 3 · 1430 · 387 · 14 · 0/1 · 0/2 | 7 · 1928 · 337 · 12 · 2/2 · 0/1 |
| 15 | 7 · 1892 · 988 · 15 · 0/1 · 1/1 | 8 · 1280 · 414 · 13 · 2/2 · 1/1 |
| 16 | 7 · 1034 · 549 · 14 · 1/1 · 1/2 | 7 · 1928 · 457 · 18 · 2/2 · 0/1 |
| 17 | 7 · 1460 · 297 · 19 · 1/1 · 2/2 | 8 · 1414 · 322 · 12 · 2/2 · 1/1 |
| 18 | 8 · 1125 · 828 · 18 · 2/2 · 1/1 | 7 · 1871 · 316 · 16 · 2/2 · 0/1 |
| 19 | 7 · 1071 · 742 · 17 · 1/1 · 1/2 | 8 · 1123 · 196 · 18 · 1/1 · 2/2 |
| 20 | 7 · 1362 · 547 · 13 · 1/1 · 1/2 | 7 · 1883 · 465 · 12 · 1/1 · 1/2 |

## 实现、冻结与会话交接

**已核实。** 屏障开始、登记新人、按单调钟判超时和发布分配由同一组锁串行化；板锁保护逐位置可见性。独立按预封种子重建 40 组洗牌和奇数余位硬币，结果逐人一致。用实际开始、结束时刻重新取名单，无提前结束者，无等待中补位者。320 个位置的公开结束锁和送达日志哈希吻合。落板后新开的 154 个位置首请求都带同一组的笔记；不送者没有一次可见，送者下一次有请求即注入。公开界面能证明请求带有笔记，不能证明模型采用了它。两个臂走同一套无停止工具、放行和评分路径。指定离线测试结果为 **90 passed in 9.26s**。[分配](/Users/haitianzhu/Projects/Research/10_rsiagent_self_improvement/rsi_fline_v1_20261127/plan.py:31) · [屏障及可见性](/Users/haitianzhu/Projects/Research/10_rsiagent_self_improvement/rsi_fline_v1_20261127/delivery.py:17) · [登记](/Users/haitianzhu/Projects/Research/10_rsiagent_self_improvement/rsi_fline_v1_20261127/scheduler.py:33) · [无停止工具路径](/Users/haitianzhu/Projects/Research/10_rsiagent_self_improvement/rsi_fline_v1_20261127/modes.py:21) · [现场独立核对](/private/tmp/claude-501/-Users-haitianzhu-Projects-Research/daf747bf-d554-41ac-8ec0-f48bfa9897d4/scratchpad/astra_fline_review/audit.py:24)

**已核实的实现边界。** 写手重试先调用 `expired()`，释放组锁后才调用 `ask()`。如果进程恰在两步之间停顿，代码不能严格保证跨过截止点后绝不发出请求；迟到的稿件仍会在板锁处被拒绝。现场 40 组都在 40 秒内放行，没有证据显示此次受影响。下一版应把保证写成“截止后不再准入重试”，记录准入与实际发送时间，并在发送入口复核剩余期限。[写手第 39–44 行](/Users/haitianzhu/Projects/Research/10_rsiagent_self_improvement/rsi_fline_v1_20261127/writer.py:39) · [超时与迟到稿处理](/Users/haitianzhu/Projects/Research/10_rsiagent_self_improvement/rsi_fline_v1_20261127/delivery.py:25)

**已核实的次序。** 判据于 11/27 17:31 提交，17:55:13 的 `5a6ee4257` 又把整轮上限从 44 改为 48 小时，并提交运行包、协议锁和授权；17:56:04 驱动发起。因此“17:31 设计改定”适用于判据，完整设计最后一次修改在 17:55。三段 `WORK_START.json` 的协议锁哈希与仓库一致。检查 `git --no-optional-locks log` 及相对冻结提交的路径差异，开跑后没有提交或当前工作树中可见的设计、锁、授权或判据改动。授权文件写明是常设交托，F 没有逐项获批。[设计改动记录](/Users/haitianzhu/Projects/Research/10_rsiagent_self_improvement/rsi_fline_design_v1_20261127/DESIGN.zh-CN.md:136) · [授权说明](/Users/haitianzhu/Projects/Research/10_rsiagent_self_improvement/rsi_fline_v1_20261127/AUTHORIZATION.f1-low-sched.json:8)

**已核实的交接瑕疵；额度中断只是环境问题。** 11/28 本地时间，eig 公开锁写于 **01:19:35**、提交于 **01:19:48**（`f06c719b2`）；scheduler 写于 **10:40:28**、提交于 **10:40:45**（`78640c41a`）。人工意见写成 01:25、10:41，第一处约差六分钟，根目录“一两分钟”应更正。驱动 10:35:34 已结束；只有 scheduler 的公开锁、随后正式读分和总结由接手会话完成。正式分析文件创建于 **10:41:36**，10:48:44 随总结构成提交 `cd31e7062`，其中的两份公开锁摘要与实际文件一致。记录支持“两个公开锁先提交，随后报告一次正式分析”。代码核对标记、摘要及运行覆盖，独占创建限于同一输出目录，没有检查公开锁是否入 Git，也没有全局的分数读取审计。**没有依据认定抢先或重复读分，也没有足够证据独立证明此前任何进程从未读过。** 时间端点和交卷结局本来就已公开。建议在补充中区别机器时间、人工意见和实验者对调用次数的陈述。[两次锁与交接记录](/Users/haitianzhu/Projects/Research/当前进度.md:16) · [分析入口](/Users/haitianzhu/Projects/Research/10_rsiagent_self_improvement/rsi_fline_v1_20261127/analyze.py:210) · [总结的时间声明](/Users/haitianzhu/Projects/Research/10_rsiagent_self_improvement/rsi_fline_result_v1_20261128/SUMMARY.zh-CN.md:207)

## 论文最多能写的一句话

**中文。** 在按既往成绩选定的 Luna low 同题配置上，笔记落板时仍在途的同伴经组内随机分配后，分到下一次请求送达的一侧在带停止工具的 E 轮和不带该工具、先等写手的 F 轮均有较高的末态原生做对率（各轮配置等权，分别高 44 和 38 个百分点），且仅 F 轮按预定规则确认了更短的落板后收尾时间（两配置的时间比几何平均为 0.35）。

**English.** On same-task Luna-low configurations selected using prior results, within-group randomization of in-flight peers to note delivery at their next request yielded higher final native-grader success than withholding the note for the rest of the attempt in both E and F (equal-configuration gains of 44 and 38 percentage points, respectively), while only F, which removed the stop tool and held refills until writer release, confirmed shorter time from note publication to attempt termination under its prespecified test (geometric mean time ratio 0.35).

论文应把 E 的三点、133 人和 F 的两点、117 人分行列出。E 的 +44 点包含刚开工者，按年龄剔除后为描述性的 +34 点；F 复用了其中两点，不能合成一次未选点的独立验证。紧接着报告 B 的整组主比较（三题 24 对，8 次总做对数 +0.63，区间 −0.13 至 1.38，用时比 1.01）和 D 的整组主比较（四点 26 对，+0.51，−0.60 至 1.57，用时比 1.07 仅描述）。这两轮没有确认整组优势，也没有排除小幅收益。11/18 用户同意尝试的主句要求同样排法、**整组八次练完既更快又做对更多**；F 随机分的是在途同伴，从落板才开始计时，两侧的后来者均可带笔记开工，且 F 关闭了原方法的停止工具。[11/18 主句](/Users/haitianzhu/Projects/Research/AGENTS.md:26) · [B 主比较](/Users/haitianzhu/Projects/Research/10_rsiagent_self_improvement/rsi_bline_v2_result_v1_20261121/SUMMARY.zh-CN.md:13) · [D 主比较](/Users/haitianzhu/Projects/Research/10_rsiagent_self_improvement/rsi_dline_result_v1_20261126/SUMMARY.zh-CN.md:14)

**不能写**“早到胜过晚到”“读过笔记使个人成功率提高 38 点”“首次算出正确解快了 65%”“两个点分别验证有效”“错误来源的笔记同样有用”“整组节省时间、token 且做对更多”“E 的好处主要靠救回放弃者”或“能推广到新题、其他档位或练完后的能力”。

## 下一步，按优先级

**1．先出勘误，把故障和时间端点做成可复算的表。** 本轮即可回答数字错在哪里、时间方向是否只出现在长时限末端。另发补充，附事件类型与唯一请求数、E 的两种入组口径、两臂从落板起在固定时点的“已交且末态正确／全体”曲线，以及组内重叠人数。对照仍按原分配；不新增随机化和主检验。下一版本再把时间字段与 Git 提交号自动写入公开锁，把写手拒绝原因原样分类，给截断与处理事件各一列。**0 个新组，约 1–2 小时人工核查，新增模型费 $0。** 最容易犯的错是把事后曲线选成新的胜负标准。论文价值是让人能审计收尾收益来自何种可观测结局。

**2．把 scheduler 的整组随机试验提上日程。** 它直接回答最难从 F 推出的结果：改变整组送达政策之后，最后一个位置是否更早结束，八份答卷是否多做对。建议先检验 **F 的无停止工具、共同写手屏障版本**。每个相邻时间块配两组，随机哪组先跑、哪组全送或全不送在途者，分配在落板前对执行路径隐藏。两组后来者均带笔记开工，无笔记或有故障也按预定口径保留。两个主指标为八次首评总对数及从首次开工至全组练完的墙钟，用配对随机化、预定方向及 Holm；两项都通过才写双重整组收益。

规模不能拿“在途者 1.7 次”直接反推。作规划用的单侧 0.025 正态近似，假设配对做对数差的标准差是 2，80% 把握检出 +1.7、+1.0、+0.6 次分别需 **11、32、88 个有效对**。假设配对对数时间差的标准差是 0.5，时间比 0.80 需 **40 对**，0.90 需 **177 对**。这些方差是情景假设；B 开发题只有 7 对，F 的半送组无法给出两个纯策略的配对方差。建议固定 **56 对、112 组，28–65 小时，$22.4–33.6**。若取得 50 个有效对、真实效应为 +1 和 0.80，两个边际把握约 94% 和 88%，两项同时通过的保守近似下界约 83%；做对差的标准差若是 2.5，单项即降到约 81%。开跑前按上述情景复核离散配对检验，锁定故障计法，不因中期结果补组。最大风险是笔记让同伴早结束，却没改变全组最慢的位置。即使成功，论文也只得到**一个开发配置、该无工具版本**的整组结论。

**3．另做未参与选点的新配置验证。** 在过滤排除题后先锁定候选顺序和门槛。例如最多 6 个从未用于选点的配置，每点先跑 2 个只给新开工者的筛查组；入选要求两组都在预定时点前出笔记、各至少 2 名在途者，且对照既非全对也非全错。锁定明确的时点（如各题时限的一半）、计分与误差处理，按顺序取前两个合格配置；不足两个即报告筛查结果。筛查数据与正式数据分开。正式每点新开 24 组，照 F 在组内分配，主指标为两题等权首评正确率差，收尾为预定次要指标。**最多 12+48=60 组，15–35 小时，$12–18。** 最大风险是重现 C 线的无人入选，或新点效应很小；公布全部筛查分母，禁止看送侧成绩替换新点。论文价值是首次检验一条可复用的入选规则，而非再给 scheduler 添一次显著结果。

**4．无停止工具的“早到对晚到”保留，但排在前两项实跑之后。** 两臂用同一份笔记，同组在落板时分配为下一请求送或落板满 180 秒后的下一请求送。在 F 不送侧回放这个延迟，scheduler 的 27 人里 **18 人会错开请求、6 人还是同一次、3 人没有晚送机会**；15 名最终做错者全有晚送机会。eig 对应为 **25、0、7 人**。建议先在 scheduler 固定 **40 组，10–23 小时，$8–12**。主指标可锁为“落板后 600 秒内已放行且末态首评正确”的原分配比例差，另报最终做对、实收率、实际请求间隔；两臂都可能未收，照分配保留。主要失败方式是晚臂追上、比较精度不足，或两边差在覆盖人数。论文价值是检验一个明确延迟的政策；即使有差，也须结合覆盖率说明能否进一步归因于早到本身。[F 请求时刻回放](/private/tmp/claude-501/-Users-haitianzhu-Projects-Research/daf747bf-d554-41ac-8ec0-f48bfa9897d4/scratchpad/astra_fline_review/tmp/audit.out:20)

以上均按这台 16 GB Mac 串行、每组 15–35 分钟和 $0.20–0.30 估算，不含维护时间。三项实跑若全做，最多 212 组、约 53–124 小时、总费用 $42.4–63.6。Haiku 账面余量 $90.24，仍须为每一轮另定上限。这里的优先级是审查建议，未发起运行。

## 没能核对的东西

能核实提交与正式产物的先后，不能从这些文件独立证明所有进程的历史读取次数、精确到秒的分析启动时刻、原会话的私有额度状态或 Git 未记录的瞬时改动。自检第一段的失败、零请求和清理有公开证据；未另读自检评分内容。账本复算限于本轮具名运行，未重审所有历史消费。按约束未查题目测试、参考解、候选内容或模型私有思考，因此不能裁决 eig 两次原生评分哪个更接近真实正确性，也不能知道第一次何时做对、模型是否采用笔记或放行的因果份额。本审查只在当前工作目录生成报告和核算材料，研究仓库及运行现场均未改动。
