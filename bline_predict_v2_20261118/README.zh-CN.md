# B 线正式轮预测

筛查结束后，用入选题第一波的做对数预测正式轮。每题模拟 8 块。读正式轮分数前锁定结果。

在上一级目录执行。把路径换成筛查文件和结果目录。筛查分了两批时，两批的 `SELECTION.json` 都给，第一批在前（11/19 起）：入选的单元按第二批的 `all_taken`，各点的筛查数据从各自那批取。

```bash
python -B -m bline_predict_v2_20261118.predict --selection <第一批 SELECTION.json> --selection <第二批 SELECTION.json> --out <结果目录>
```

默认串行模拟 1,500 次，种子为 20261118。可用 `--trials` 和 `--seed` 更改。结果目录可以新建。命令完整写好后才发布 `PREDICTIONS.json`，遇到同名文件即报错。同一输入、种子和次数产生相同预测。每次实际锁定的 UTC 时间单独记在 `written_utc`。输入文件的 SHA-256 按原始字节计算。

## 怎么读

- `selected` 按筛查入选顺序列正式单元。`development` 单列 scheduler × low。`scenarios` 的键是笔记起作用的概率。每个预测区间给出模拟试验的 5% 分位数、中位数和 95% 分位数。
- `primary` 比较在途送达与只给新开始的尝试，`wave` 比较在途送达与按波同步。`seconds`、`work`、`calibrated` 都是前组除以后组，低于 1 表示节省。`successes` 是每组 8 次尝试平均多做对几次。比值先在每块取对数，再取平均并还原。
- `sequential` 用有顺序组的同一批 4 块。分子分别是只给新开始的组和在途送达组。`group_means` 是各组平均秒数和做对数。`eight_blocks_hours` 是每次试验中全部 28 组的用时之和，单位为小时。
- `pooled` 在每次试验内对题等权，再跨试验取分位数。`all_selected` 只含入选题。`without_previously_used` 再去掉 tune-mjcf 和 sparql-university。`pass_probability` 按两种 token 算法分别对用时、做对、token 做三项 Holm 校正，另报用时与做对同时通过的概率。预测用单侧符号翻转检验的正态近似；正式判断用精确置换检验，并固定每题先跑在途送达的块数，近似不固定这一点，所以略乐观。不足三题各 6 对，通过概率一律记 0（11/19 前还要求合计 24 对）。没有题时效应记为 null。
- `screen` 给出第一波和带笔记开局的原始计数、做对率（做对数除以有分数）、用时中位数及产出笔记的块数。`duration_check` 在各情形下并列实测与模型的单次尝试用时中位数。`screen_over_model` 大于 1 表示实测较慢。缺少实测用时就记为 null。该诊断用独立随机数在后验中位数上各抽 4,096 次，供估计时钟余量。

## 模型假设

每道入选题用第一波的 right 和 graded 构造 Beta(1 + right, 1 + graded − right)。取全部 20 个等概率片的中点。每次试验每题抽一个 p，8 块共用。筛查的带笔记做对率和两组用时只作描述。开发题用 Beta(31, 41)，只模拟笔记效用为 1 的情形。

时长取自原机制模型的 scheduler 样本池，按题目时限除以 1,800 缩放。写手秒数保持原尺度。low 和 medium 各用本档池，high 借 medium 池，none 借 low 池（模型里没有 none 的数据），缺失的失败时长也借 medium。笔记效用取 1 或 0.5，作用对象是每次收到笔记的尝试。模型里是“做对”触发写手，真实系统是检查员放行的 done 触发，来源可能是错的。

模型按全部块完整运行估算。`work` 用组内尝试的活动秒数之和代理 token。`calibrated` 给每次尝试再加上同档 scheduler 校准的固定开销，按题目时限同比缩放。两者都用于预测 token 比值。
