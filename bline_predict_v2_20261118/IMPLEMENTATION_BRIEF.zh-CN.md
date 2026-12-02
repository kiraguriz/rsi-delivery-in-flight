# 实现说明：正式轮各题的预测（读分前锁定）

2026-11-18，Claude 写给实现者（GPT 6.2 Astra）。

[正式计划](../rsi_bline_design_v2_20261118/FINAL_PLAN.zh-CN.md)第 3 步：筛查出结果后，用筛查量到的数重算机制模型对每道入选题的预测，在读正式轮的分之前锁定。筛查还在跑，`SELECTION.json` 还没有。请现在把程序写好，筛查一结束 Claude 跑一条命令就能出预测。

## 硬性约束

- 只在本目录（`bline_predict_v2_20261118`）里写文件。别的目录只读。
- 不提交、不暂存、不推送。不调用模型，不启动虚拟机或 Docker，不往 `/Volumes/Apple/ResearchRuntime` 写任何东西。
- 不读任何评分文件，不读 `/Volumes/Apple/ResearchRuntime/bline-v2` 下面的东西。
- 测试要轻、串行跑（筛查正在这台机器上跑）。

## 先读

- `../rsi_bline_design_v2_20261118/power.py`、`power2.py`：四种组的模拟（`group`）、`usefulness`、token 的两种算法（`work` 和加了固定部分的 `calibrated`）。**直接导入复用，不要重写。**
- `../bline_predict_v1_20261114/predict.py`：`beta_midpoints`、`scaled`。
- `../mechanism_model_v1_20261113/`：`fit.pools`、`ATTEMPTS.json`。
- `../task_screen_bline_v2_20261118/select.py`、`rule.py`：`SELECTION.json` 的格式。要用的字段：
  - `taken`：入选的筛查单元名（`s2-...`），按次序。
  - `results[单元]`：`task`、`effort`；`first` 和 `with_note` 各是一个计数表（`started`、`graded`、`right`、`done`、`done_right`、`statuses`、`median_active_seconds`）；`note_blocks`。
- `../rsi_bline_v2_20261118/plan.py`：正式轮的单元名（`s2-` 换成 `b2-`）、开发题 `b2-low-sched`。`judgment.py`：主判断用的统计量。
- 题的时限：`rsi_bline_v1_20261114.tasks`（git-multibranch 是 900 秒，筛查包 `protocol.adopt_tasks()` 里加的；不要为了取时限去绑定运行包的 protocol，本包里写一张小表即可：tune-mjcf 900、pytorch-model-cli 900、largest-eigenval 900、code-from-image 1200、git-multibranch 900、sparql-university 900、llm-inference-batching-scheduler 1800）。

## 要做的

`predict.py`，命令：

```bash
python -m bline_predict_v2_20261118.predict --selection <SELECTION.json> --out <结果目录>
```

写一次 `<结果目录>/PREDICTIONS.json`（已存在就报错，不覆盖）。

### 每道入选题怎么填模型

- **不带笔记的做对率 p**：不知道，用筛查第一波的数。`Beta(1 + right, 1 + graded - right)`，切成 20 个等概率的片，取各片中点（`beta_midpoints`）。不做截断。一道题的 8 块共用一个 p，每次试验重抽。
- **时长**：scheduler 的池子按“题的时限 / 1800”缩放（`scaled`），和计划里算把握时一样。写手的秒数不缩放。
- **池子用哪个档位**：low 用 low，medium 用 medium，high 用 medium（没有 high 的池子，输出里注明）。失败时长照 `power2.py` 的做法从 medium 借。
- **笔记管不管用**：两个情形都算，`usefulness = 1`（和 scheduler 上一样）和 `0.5`。
- **token**：两种都算，`work` 和 `calibrated`（`power2.fixed_part`）。
- 开发题 `b2-low-sched`：p 用 `Beta(31, 41)`（`power.py` 里 `sched-low` 的设定），时限 1800，`usefulness` 固定为 1。单列，不并进合计。

### 要预测的量

和正式轮的判断用同一套统计量（`judgment.py`）：一道题 8 块，每块各模拟一个 `round`、`new_only`、`on_finish` 组；其中 4 块再加一个 `sequential` 组。

每道题、每个情形，在很多次试验上给出分布（5%、中位、95%）：

- 主对照（`on_finish` 对 `new_only`）：
  - 用时比：8 块的 `log(on_finish / new_only)` 取平均再取指数。
  - 做对差：8 块的 `on_finish − new_only` 的平均（每组 8 次里多做对几次）。
  - token 比：同用时比的算法，`work` 和 `calibrated` 各一份。
- 对按波同步（`on_finish` 对 `round`）：同样三项。
- 顺序组（4 块）：`new_only / sequential`、`on_finish / sequential` 的 token 比和用时比。
- 各组的平均用时（秒）、平均做对数，和这道题 8 块的预计小时数：`(8 × 三组用时之和 + 4 × 顺序组用时) / 3600`。

合计（只算入选的新题，题和题等权，和主判断一样）：

- 上面主对照三项的分布。
- 三项各自通过的概率、“用时和做对都过”的概率：三项 Holm 0.05，检验用 `power2.sign_flip_p` 的正态近似即可（输出里写明是近似，正式判断用的是精确检验）。对数不够（少于 24 对，或不足三题各 6 对）时通过概率记 0。
- 另报一份去掉以前用过的题（tune-mjcf、sparql-university）的合计。

### 和筛查的实测并排放（只描述，不进模型）

每道题在输出里并排列出：

- 筛查第一波的做对率、带笔记开局的做对率。
- 筛查第一波、带笔记开局各自的用时中位数（`median_active_seconds`），和模型里对应的中位数（不带笔记的一次尝试、带笔记开局的一次尝试，在 p 的后验中位数上）。两者的比值也列出。Claude 定时钟时要看模型的时间尺度偏了多少。

### 输出里还要有

- `SELECTION.json` 的 sha256、入选单元、种子、试验次数、`formal_scores_read: false`、写出时间。
- 模型来源：`mechanism_model_v1_20261113` 没改；组的模拟来自 `rsi_bline_design_v2_20261118.power`。
- 模型已知的缺口，原样写一句：模型里是“做对”触发写手，真实系统是检查员放行的 done 触发，来源可能是错的。

### 规模

4 道题、两个情形，整条命令在这台机器上 3 分钟内跑完。种子固定，同样的输入给出同样的输出。次数做成参数，测试里用很小的次数。

## 测试（`test_predict.py`）

- 用手写的假 `SELECTION.json`（3 道题和 4 道题各一份）跑小规模：输出的结构齐全；同样输入两次结果相同；已有 `PREDICTIONS.json` 时报错。
- p 的后验：第一波 12 次做对 6 次时，20 个中点的中位数在 0.5 附近；做对 3 次时明显偏低。
- `usefulness = 1` 时主对照的用时比中位数小于 1、做对差中位数大于 0；`usefulness = 0.5` 时效应更小。
- 只有 2 道题时通过概率是 0。
- 开发题单列，不影响合计。

## README

简单的中文，短句：这个包做什么、怎么跑、输出怎么读、模型的假设。

## 交付

写完后给一份简短的报告：建了哪些文件、测试命令和结果、和这份说明不一样的地方及理由、你发现的没想到的问题。
