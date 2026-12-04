# H 线轮末审查｜Astra（运行包实现者）

**H 线在论文中的原句**　“按事先写死的规则，39 道 Muse 没当执行者做过的题里，环境检查不过 0 道，两遍共筛了 43 个点，只有 1 个配置入选，不够开正式轮，这一轮的问题未检验。”H 线用 Muse Ember 作答、写笔记，仍由 Haiku high 检查。唯一入选的是 **regex-log × low**，正式轮至少需要两个配置（`DESIGN_H.zh-CN.md` 第 85–92、110–111 行）。

## 一、独立重算

按 `pkg/results/hs-*/PUBLIC_REVIEW.json` 的 `rows[].started/graded`、`groups[].peers/hold` 和段记录，结合 `SCREEN_VERDICT.json` 的 `missing_first`、`missing_second`、`source_first`、`stable`、`first_correct`、`wrong_in_flight` 重算，再对照 `SELECTION.json`。39 份 `environment/*/ENVIRONMENT.json` 的 `status` 均为 `pass`。副本缺逐位置两次原生评分，分值只能核到逐组读数。

| 逐点去向 | 题目短名，同 `pkg/LOCK.screen.json` 的 `tasks[].short` |
|---|---|
| low 入选 1 点 | relog。两组各 7/8，在途各 3 人、各错 1 人 |
| low 两组全过，在途错不足 2 人，12 点 | kvgrpc、cfi、sqltrunc、mjcf、ptcli、ptrec、pypi、pmars、cancel、wcomp、cmhc、hfmi。24 组在途 66 人全对 |
| low 有效组未过，止于该档，20 点 | qopt、nginx、hterm、cobol、gcode、logdate、poly、gitweb、gitmulti、fixgit、modsci、merger、cython、lste、sparql、gcov、raman、constr、ars、mail |
| low 题自身坏组，2 点 | mipsint、mteb，均未顶替 |
| low 升档 4 点，medium 淘汰 4 点 | caffe、path、doom、emv。四题在 low 各只有一个有效组，均 0/8。medium 的 emv 是 **7 错、1 未知**，其余三题 8 错。`SUMMARY_H.zh-CN.md` 第 24、36 行应更正 |

**62 组**中干净 57、基础设施 3（各顶替一次）、题自身 2。486 个位置开始，466 个首次有分，20 个缺分。门槛 1 至 5 各有 **7、18、15、6、12** 组未过，可重叠。29 组全过，在途 80 人都有分，76 对、4 错，错在 nginx-1、relog-1、relog-2、ars-1 各一人。57 个干净组按首次做对 **0 至 8 个**顺排，组数为 **8、0、2、1、2、1、4、12、27**。分母要区分已开始和有分，例如 qopt 是 8 个开始、3 个有分、2 个对。nginx-2 和 sqltrunc-2 均为 7 对、1 未知。

**账本与时钟。** 两份 `ledger_*_hline.csv` 只取 `run_id` 以 `rsi-hline2-hs-` 开头的行，累加 `estimated_usd`，缺值取 `reserved_usd`。Muse 12,715 笔、$15.048251220（$15.05，约 5.00 亿 token），Haiku 12,247 笔、$15.880552755（$15.88）。按请求 ID 对照 `ledger_*_releases.csv`，Muse 的 4 笔预留各 $0.492，**3 笔使位置结局未知**（sqltrunc-2、mail、medium-emv），**1 笔是 medium-doom 的 HTTP 500 原请求，随后重发**。总结第 66 行把 doom 同时列入了两类。另有 15 次 429 限流重试。Haiku 4 笔未知各 $1.08、服务器错误重发 0 笔。按 `context/screen-driver.log` 八对 start/exit 相减，共 106,035 秒，即 **29.5 小时**（取一位小数），墙钟 32.86 小时。58 个有 `groups.seconds` 的组合计 21.250 小时。加上试跑和开发组约为 $18.2／$16.9（`context/H_TRIAL_SUMMARY.zh-CN.md` 第 21 行）。总结第 74 行的账本累计额缺全账，不能独立核到分。

## 二、开跑后的处理

- **三项修复。** ① kvgrpc 把容器内服务拒连错当 Docker 故障，修外壳、判 infra 正确。② gitweb 是 Muse 给错参数，解码器却停了整组，按整组停因判 infra 可辩护。修后只终止该位置、照样评分，已知回复未重发。它改变了后续同类尝试的结束条件，应披露为运行中改动。③ caffe 的技术镜像被清理器误删，组未开始、零请求，按原摘要恢复并按 ID 保护，判 infra 正确。三次顶替均未带来入选（`pkg/FIX_SCREEN_{1,2,3}.zh-CN.md`、`pkg/SCREEN_RULINGS.json` 第 5–34 行）。
- **mteb 与 mipsint。** mteb 的 `rows[].position_faults` 有 5 个位置触及内存限制，`processes[].pressure` 记持续换页停机。混合故障按设计第 137 行必须不顶替，判 task 正确。`pressure_groups=null` 时程序仍转交 Claude，留下本应排除的人工裁量。mipsint 的 `admission_refusal` 当场记为 `group/muse/tokens`，按第 91 行自动判 task 正确。下一笔预留会突破 1 亿的组上限，该段两本账实记约 9,904 万 token（`pkg/muse_actor.py` 第 282–292 行）。
- **人工释放与停机。** Haiku 四笔均在段结束后依 11/10 授权只释放名额，`audit_json.replay_prohibited=true`，保留缺分和费用，符合 `RESEARCH_RULES.zh-CN.md` 第 3–7 行。nginx 的一笔、gitmulti 的两笔挡住下一段。gitweb 那笔随解码器停机处理，总结第 58 行的“每次”不准。外置盘 80.4 GiB 低于 100 GiB，wcomp-2 发请求前停，用户腾至 252 GiB 后按原锁续跑，未消耗顶替。09:38 停机，11:55 才记下。续跑后另有看守空档，驱动按原题序完成（驱动日志第 187–191 行，`PROGRESS_H.zh-CN.md` 第 2–4 行）。
- **挑结果的空间。** 四项人工判定均满足“现场 → 裁决 → 读分标记”，现场哈希、裁决哈希和 62 份公开记录哈希吻合，`pkg/AUTHORIZATION.screen.json` 的 `source_changes` 与最终源码哈希也吻合。未见按本组得分挑顶替的证据。Claude 当时可见前组门槛，又能解释新故障及改绑代码，尤其应披露 gitweb、mteb 两例。本副本无 Git 历史，不能独立认证提交时刻（`pkg/screen.py` 第 29–64 行）。

## 三、事后描述与论文边界

总结第 49–52 行宜写成“low 的 53 个干净组中，27 组 8/8。每题只取首个干净组则是 18/37”。首个有效组过关才跑第二个，不能由此估计题库难度。76/80 只描述通过五关的在途同伴，筛查没有送达对照。与 C、G 的相似之处只能定性描述。干净组中，在途有人错的 11 组有 7 组卡在其他门槛。坏组除 mipsint、mteb 外，gitweb-1 也有 1 人错。“Luna 居中的题换 Muse 多半全对”缺逐题配对统计，已有的 ars 在 Luna 两组均 1/8，在 Muse 为 5/8、6/8。“没有更低档可挪”只对本轮准确。设计审查记载 `minimal` 在 11/18 的 Messages 测试中返回 HTTP 400，早于第 0 步，原始回执未收入本包。H 预设只向 medium 升档，其他接口或设置能否更低，本轮未测（`context/G_SUMMARY.zh-CN.md` 第 44–45 行，`context/H_DESIGN_REVIEW_CHECK.zh-CN.md` 第 18 行）。

**保留 12/02 主句。** 在看过 E 线成绩后选定的 scheduler 和 largest-eigenval 两个 Luna low 配置上，不带停止工具，落板时仍在做的 117 个同伴在组内随机分配。相对本次尝试全程不送，分到下一次请求送达的一边，原生评分做对率高 38 个百分点（两题等权，96.0% 对 58.2%）。有检查员和时限时，从落板到结束的用时为不送一边的 0.35 倍（两题几何平均）。B、D 的整组检验未测出差别，C 的预设检验未过，E、F 跨轮比较也无法单独归因于停止工具。G 入选 0 个，H 入选 1 个，均未检验新配置上的效应（`context/F_ADDENDUM_1.zh-CN.md` 第 18、47 行，`context/G_ADDENDUM_1.zh-CN.md` 第 35–48 行）。

建议保留原总结、另发勘误，转入论文写作。单开 regex-log 或放宽门槛，都会让已读成绩决定是否检验。论文不能写早送优于晚送、整组更快或做对更多、模型更早算出正确解，也不能据此断言效应可推广，或断言 Muse、Luna 上没有效应。换模型与换配置同时发生，1/43 只能报告为本池按本规则的筛查结果。
