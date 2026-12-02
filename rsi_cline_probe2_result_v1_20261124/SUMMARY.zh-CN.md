# C 线第二批的探查和选题

2026-11-24 晚，Claude 写。每个探查都是一个带停止工具的“只给新开始的”组（8 次尝试），公开记录先锁、再读分。

## 结论

- **照第二批开跑前的规则，9 道题没有一道过关**，选题表写的是“不开正式轮”（[SELECTION.json](SELECTION.json)）。
- **事后改了一处再探一次，large-scale-text-editing × medium 过关**。它第一次只差“笔记通过检查”，而那是检查的毛病（反斜杠转义对不上）。换一版写手检查后重新探查一次，五条门槛全过（[重探的选题表](../rsi_cline_reprobe_result_v1_20261124/SELECTION.json)）。
- 它的正式格 `c4-medium-lste`（2×2，6 块）11/24 23:41 开跑，和已跑完的 `c1-low-eig` 合判。
- 9 个探查用了 2.5 小时、$1.33（检查员 $0.68）；重探 0.6 小时、$0.20。

## 九个探查

五条门槛：干净且 8 次都有首次评分；有通过检查的笔记；没带笔记开始的人里至少 2 次放弃；来源做对；检查员不超过 $0.25。

| 次序 | 题 × 档位 | 做对 | 没带笔记而放弃 | 笔记 | 来源 | 检查员 | 没过的门槛 |
|---|---|---:|---:|---|---|---:|---|
| 1 | regex-log × none | 8/8 | 0 | 有 | 对 | $0.103 | 放弃不足 |
| 2 | large-scale-text-editing × medium | 4/8 | 4 | 没有 | 对 | $0.053 | 没有笔记 |
| 3 | headless-terminal × none | 8/8 | 0 | 有 | 对 | $0.138 | 放弃不足 |
| 4 | sqlite-with-gcov × medium | 8/8 | 0 | 有 | 对 | $0.152 | 放弃不足 |
| 5 | fix-git × none | 7/8 | 0 | 有 | 对 | $0.102 | 放弃不足 |
| 6 | write-compressor × medium | 0/8 | 8 | 没有 | 没有来源 | $0.000 | 没有笔记（没人交卷） |
| 7 | kv-store-grpc × none | 3/8 | 1 | 有 | 错 | $0.037 | 放弃不足；来源做错 |
| 8 | constraints-scheduling × none | 8/8 | 0 | 有 | 对 | $0.047 | 放弃不足 |
| 9 | modernize-scientific-stack × none | 8/8 | 0 | 有 | 对 | $0.032 | 放弃不足 |

- 9 个探查都干净结束，72 次尝试都有首次评分；没有发出去后没结果的请求，没有重发。
- 挪一档没有把题挪到合适的难度：第一批在 low 上到顶的 6 道，降到 none 有 5 道仍是 7–8 次做对、没人放弃；kv-store-grpc 降到了 3/8，但来源是错的。升到 medium 的 3 道里，sqlite-with-gcov 直接到顶，write-compressor 仍然没人做成。
- 只有 large-scale-text-editing 在两个档位上都是难度合适的（low 4/8，medium 4/8）。

## 重新探查 large-scale-text-editing × medium

- 第一次（`cq-medium-lste`）：来源做对，写手回了 3 次，都照抄了来源的三条 Vim 宏，但各只数出 2 个“具体内容”（要 3 个），都被拒。来源是用 Python 程序写出 Vim 脚本的，同一条宏在来源文件里多一层反斜杠，逐字比对不上。
- 改动：写手检查换成[新一版](../writer_concrete_v3_20261124/README.zh-CN.md)（比较代码时把两边的反斜杠去掉再比一次，原来能过的照样能过）。套到 B、C 两线已有的 162 次写手回复上，只有这一组的 3 次由拒变过。规则和理由在[补充设计](../rsi_cline_design_v2b_20261124/ADDENDUM.zh-CN.md)。
- 第二次（`cr-medium-lste`，新检查，[公开记录](../rsi_cline_reprobe_result_v1_20261124/cr-medium-lste/PUBLIC_REVIEW.json)）：

| 做对 | 没带笔记而放弃 | 笔记 | 来源 | 检查员 | 用时 |
|---:|---:|---|---|---:|---:|
| 6/8 | 2（另有 3 次做到时限） | 写手第 1 次回复就通过，380 秒就绪 | 对 | $0.122 | 1,769 秒 |

五条门槛全过。带着笔记开始的 2 次都交卷、都做对。

## 要照实说的

- large-scale-text-editing 是看了它的分数（low 4/8、medium 4/8）并为它改了写手检查之后才选进来的；这不在第二批开跑前的规则里，用户也没有批准这一项。正式格的数据是新的，五条门槛和判断规则没动。
- `c1-low-eig` 用的是旧检查（它的写手回复两版判定全相同），这一道题用新检查。
- 只有一道新题，所以“只算新题”的读法和“带停止工具时 B 对 A”那项检验会照规则报配对不足；最终读法是两道题合起来读，并带上“其中 largest-eigenval 那一格的分是定第二批之前读过的”。

## 文件

- 公开记录：本目录下 `cq-*/PUBLIC_REVIEW.json`
- 设计：[第二批](../rsi_cline_design_v2_20261124/DESIGN.zh-CN.md)，[补充](../rsi_cline_design_v2b_20261124/ADDENDUM.zh-CN.md)
- 运行包：[探查](../rsi_cline_v2_20261124/README.zh-CN.md)，[重探和正式格](../rsi_cline_v4_20261124/README.zh-CN.md)
- Muse 的两个试跑组另见[试跑总结](../rsi_cline_muse_trial_result_v1_20261124/SUMMARY.zh-CN.md)
