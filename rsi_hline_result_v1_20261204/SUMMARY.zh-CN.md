# H 线的结果：筛查只选出 1 个配置，正式轮不开

2026-12-04 写。设计见 [rsi_hline_design_v1_20261202](../rsi_hline_design_v1_20261202/DESIGN.zh-CN.md)（第 4 稿），运行包见 [rsi_hline_v2_20261202](../rsi_hline_v2_20261202/README.zh-CN.md)，试跑见 [rsi_hline_trial_result_v1_20261202](../rsi_hline_trial_result_v1_20261202/SUMMARY.zh-CN.md)。逐组的判定在运行包的 `results/hs-*/SCREEN_VERDICT.json`，汇总在 `results/SELECTION.json`（提交 `fa1955919`）。

## 结论

按锁定的读法，程序给出的那一句（`analyze --no-formal`）：

> 按事先写死的规则，39 道 Muse 没当执行者做过的题里，环境检查不过 0 道，两遍共筛了 43 个点，只有 1 个配置入选，不够开正式轮，这一轮的问题未检验。

入选的那一个是 regex-log × low。这一轮要回答的问题是：换成 Muse Ember 当执行者和写手，在按写死的规则选出的配置上，F 线的效应还在不在。这个问题**没有被检验**。F 线的结果仍只落在 Luna 上、看过以前成绩后选出的两个配置上。

## 做了什么

- **候选**：从 G 线的题池审计出发，按写死的规则剩 39 道（排除安全类和生物类，限 1 个 CPU、不超过 2G 内存、时限不超过 1,800 秒；去掉没有验证过解法的题；去掉 E、F 线正式配置用过的三道；去掉环境有缺陷的 prove-plus-comm）。Muse 在这个研究里没当执行者做过其中任何一道。次序由种子 20261202 定。
- **筛查组**：照 F 线的做法，8 次尝试、最多 4 个同时、不带停止工具。执行者 Muse low，写手 Muse high，检查员 Haiku high。笔记写好、通过检查后不送给任何人。
- **入选**：同一个点的两个有效组都要过五条门槛，两组在途的人合计还要做错至少 2 个。五条门槛是：
  1. 干净：最多 1 个位置因请求未知没有分；
  2. 有笔记，且至少 2 个在途的人；
  3. 来源做对；
  4. 两次评分一致；
  5. 检查员花费不超过 $0.55，用时不超过上限。

  第一遍用 low。只有 low 上两组一次都没做对的题，第二遍挪到 medium。至少 2 个配置入选才开正式轮。
- 每组先锁定公开记录，再由程序读这一组的分、判门槛。

## 逐点的去向

62 个组：干净 57、基础设施 3（都顶替了）、题自身 2。开始了 486 个位置，首次评分有分的 466 个。

| 去向 | 题（low，除非另注） |
|---|---|
| **入选** | regex-log：两组都 7/8，在途各 3 人、各错 1 人 |
| 两组都过五条门槛，但在途合计做错不到 2 人（12 道） | kv-store-grpc（第 1 组基础设施，顶替）、code-from-image、sqlite-db-truncate、tune-mjcf、pytorch-model-cli、pytorch-model-recovery、pypi-server、build-pmars、cancel-async-tasks、write-compressor、custom-memory-heap-crash、hf-model-inference：24 个组做对 7 或 8 次，在途 66 人全对 |
| 有效组没过门槛（low 上停，20 道） | query-optimize、nginx-request-logging、headless-terminal、cobol-modernization、gcode-to-text、log-summary-date-ranges、polyglot-c-py、configure-git-webserver（第 1 组基础设施，顶替）、git-multibranch、fix-git、modernize-scientific-stack、multi-source-data-merger、build-cython-ext、large-scale-text-editing、sparql-university、sqlite-with-gcov、raman-fitting、constraints-scheduling、adaptive-rejection-sampler、mailman |
| low 上 0/8，挪到 medium 仍 0/8（4 道） | caffe-cifar-10（low 第 1 组基础设施，顶替）、path-tracing、make-doom-for-mips、extract-moves-from-video |
| 题自身的坏组（2 道） | make-mips-interpreter（一组用完自己的 1 亿 token 看守）；mteb-retrieve（被内存看守硬停，属混合故障，Claude 读分前判 task，不顶替） |

各门槛没过的组数（62 组里，一组可以不过好几条）：门槛 1 有 7 组，门槛 2 有 18 组，门槛 3 有 15 组，门槛 4 有 6 组，门槛 5 有 12 组。

## 和锁定的预测对照

- 环境检查：预测 39 道里 1–5 道不过，实际 0 道，在区间下面。
- 筛查：预测入选 0–3 个，最可能 1–2 个，实际 1 个，在区间里。预测第二阶段开的可能约四到五成，没开，和预测不矛盾。两位审查员的估计（Astra 约 1 个入选，Neon 1–2 个）也都和结果相符。
- 正式轮的三条预测以开了为条件，这一轮不适用。

## 事后的描述（不是检验）

- **Muse low 在这个池上大多全对**：57 个干净组里，做对 8/8 的 27 组，7/8 的 12 组，0/8 的 8 组（4 道题，low 和 medium 各 4 组），其余 10 组在 2/8–6/8 之间。和 G 线、C 线两批探查一样，能用的点落在“人人做对”和“没人做对”两头。
- **过了五条门槛的组里，在途的人几乎都不靠笔记做对**：29 个组全过，在途 80 人，首次评分只错 4 人（nginx-request-logging 第 1 组 1 人，regex-log 两组各 1 人，adaptive-rejection-sampler 第 1 组 1 人）。Luna low 上停在中间的题，到了 Muse low 多半全对。
- **在途有人做错的有效组，大多卡在别的门槛上**：gcode-to-text、large-scale-text-editing、path-tracing 来源做错（门槛 3）；raman-fitting 来源做错，检查员花费也超了（门槛 3、5）；polyglot-c-py 两次评分不一致（门槛 4）；mailman 两次评分不一致，检查员花费也超了（门槛 4、5）。另有两道题的坏组（make-mips-interpreter、mteb-retrieve）在途也有人做错，按规则不算。
- Muse low 没有更低的档可挪：Messages 格式下 `minimal` 被拒绝（设计第 0 步），所以太容易的题这一轮没有出路。这一条设计里写明了，是有意的取舍。

## 照报的故障和开跑后的改动

各条的详细经过在[当前进度](../../当前进度.md) 12/02 18:00 至 12/03 21:10 的条目里。

1. **检查员的未知请求不自动释放**（设计只让程序在组后释放执行者的）。共 4 笔，都是 HTTP 200 后回复流中途断了：nginx-request-logging 第 2 组 1 笔，configure-git-webserver 第 1 组 1 笔，git-multibranch 第 1 组 2 笔。每次驱动都在下一段开头停下，没发请求。Claude 按用户 11/10 的“交给你来办”释放名额后接上；这 4 笔照记未知，各按预留 $1.08 记账。
2. **kv-store-grpc 第 1 组**（12/02 19:25）：我们给 Docker 外壳加的判断把检查员探测程序输出的“Connection refused”当成了守护进程故障。按最小改动修好，读分前判 infra，顶替一次（[说明](../rsi_hline_v2_20261202/FIX_SCREEN_1.zh-CN.md)）。
3. **mteb-retrieve 第 1 组**（12/02 23:14）：被内存看守硬停。这一组的容器把虚拟机内存几乎占满，主机交换区本来也高，两边都有份。按设计的混合故障不顶替，Claude 在读分前判 task（[判定](../rsi_hline_v2_20261202/SCREEN_RULINGS.json)）。
4. **configure-git-webserver 第 1 组**（12/03 01:19）：Muse 把 `done` 的数组参数写成 JSON 字符串，解码器不认。改成只结束那一次尝试、照样评分，读分前判 infra，顶替一次（[说明](../rsi_hline_v2_20261202/FIX_SCREEN_2.zh-CN.md)）。
5. **caffe-cifar-10 第 1 组**（12/03 01:56，开组前）：我们的镜像清理只按名字比，把技术检查用的同一份镜像删了。改成也按 ID 比，镜像按摘要拉回，判 infra，顶替一次（[说明](../rsi_hline_v2_20261202/FIX_SCREEN_3.zh-CN.md)）。
6. **外置盘不够 100 GiB**（12/03 09:38，write-compressor 第 2 组开组前，没发请求）：用户自己整理外置盘腾到 252 GiB，12:20 接上。Claude 没删任何文件。
7. **make-mips-interpreter 第 1 组**：一组用完自己的 1 亿 token 看守，按规则算这道题的坏组，不顶替。
8. **看守有空档**：Claude 在会话里开的后台等待随会话结束而停，4 小时一次的定时看守卡在权限提示上。09:38 那次停机到 11:55 才记下。12:29 之后到 21:00 没有会话内的看守，但这段时间驱动没停。21:16 起加了一个和会话脱钩的只读看守（驱动不在了就弹桌面通知），12/04 00:26 筛查正常结束后关掉，定时看守也停了。
9. 执行者的未知请求 4 笔（mailman、sqlite-db-truncate 第 2 组、make-doom-for-mips × medium、extract-moves-from-video × medium 各 1 笔），由程序在组后释放、照记未知。Muse 按服务器报错重发 1 笔。

每次改代码后都跑了全部离线测试（最后一次 331 项全过），批准文件改绑了新的代码哈希。入选规则和门槛开跑后没有改动。

## 花费

- 筛查的时钟（各段运行的用时相加，含环境检查和拉镜像）29.5 小时，上限 54 小时。各组用时合计 21.3 小时。墙钟 12/02 15:33 至 12/04 00:24，约 32.9 小时，含停下等处理的时间。
- Muse $15.05（上限 $50），约 5.0 亿 token，12,715 笔请求；Haiku $15.88（上限 $22），12,247 笔请求。两项都含未知请求按预留记的部分。
- 账本现在的总数：Haiku $131.30／$200，Muse $19.20／$140。Luna 这一轮没用。
- 加上试跑（Muse $2.48、Haiku $0.95）和改动后的开发组（Muse $0.66、Haiku $0.06），H 线合计 Muse 约 $18.2，Haiku 约 $16.9。

## 这一轮不能说明的

程序锁定的“不能推出”清单原样照列：

- 早到胜过晚到；
- 整组更快、做对更多；
- 入选规则之外的题；
- 入选配置以外的档位，别的检查员；
- 带停止工具时会怎样；
- 换模型和按规则选配置各自起了多少作用，分不开；不能说在 Luna 的新配置上同样成立；
- 没过或第二阶段没开，不能说明 Muse 或 Luna 上没有这个效应；
- 别的执行者模型；入选配置之外的 Muse 档位。

另外：只入选 1 个，不能说明在 Muse 上“这类配置很少”。43 个点、39 道题，只是这个池、这套门槛下的数。
