# G 线运行包

G 线先检查九道候选题的环境，再用不送笔记的组筛选题目和执行者档位。入选两个或三个配置才开正式轮。正式轮只回答在途同伴被随机分到送达一边后，能否多做对、能否更快收尾。[锁定设计](../rsi_gline_design_v1_20261129/DESIGN.zh-CN.md)

| 环节 | 运行方法 | 主要记录 |
|---|---|---|
| 第 0 步 | 固定提交取题、核对镜像，在空容器做评分自检、克隆清理和指定环境检查 | `TASK_FETCH.json`、`IMAGE_PULL.json`、`STAGE0.json` |
| 筛查 | `screen_hold` 每组 8 次，最多 4 个同时做。落板时登记在途名单，8 个位置始终收不到笔记。先锁公开记录，再由程序读两次评分判门槛 | 每组的 `PUBLIC_REVIEW.json`、`SCREEN_VERDICT.json`，全轮的 `results/SELECTION.json`、`IMAGE_CLEANUP.json` |
| 正式轮 | 沿用 F 线的 `split_free`、60 秒写手等待和随机分法。入选 2 个配置时各 24 组，3 个时各 20 组，每组重新运行 | 每个单元各一份已提交的 `PUBLIC_REVIEW.json`，全轮一份 `ANALYSIS.json` |

筛查首遍按固定次序用 low。换档只用有效组的首次评分，先检查门槛 1 和 4，然后按规则升 medium 或降 none。每题两遍合计最多用一次基础设施故障顶替。两个有效组都过五条门槛，在途同伴合计至少两人首次做错，才入选。正式判断对两项分别选取合格配置，再在各自集合内等权计算。复评分重新计算两项及 Holm。[筛查程序](screen.py) · [判断程序](judgment.py)

## 取题、冻结与第 0 步

以下命令供 Claude 审包后在 `10_rsiagent_self_improvement` 目录用 Bash 或 zsh 执行。保持同一个 shell。题目位于外置卷的 `terminal-bench-v1/gline-v1-tasks`，运行现场位于 `/Volumes/Apple/ResearchRuntime/gline-v1`，运行标识以 `rsi-gline1-` 开头。

```bash
PY=/Volumes/Apple/ResearchRuntime/terminal-bench-v1/venv/bin/python
PKG=rsi_gline_v1_20261129
unset CLINE_CELL BLINE_CELL LADDER_LEG
"$PY" -B -m "$PKG.fetch"
"$PY" -B -m "$PKG.images"
"$PY" -B -m "$PKG.write_lock" --stage0
```

1. 核对两份回执、候选次序、锁中的公开题面摘要、实际 import 命令和 HEAD 主机名。拉镜像后 Docker 磁盘剩余不足 40 GiB 会中止。处理空间后再执行同一入口，已完成的镜像按 ID 复核。
2. 在包内准备 `AUTHORIZATION.stage0.json`。填写 `cell_id="stage0"`、`approved_by_user=true` 和非空的 `user_approval_text`。如实区分用户 11/29 的“写G线”和此前交托 Claude 决定的规模、预算。将运行代码、回执、第 0 步锁和批准文件一起冻结提交。
3. 执行下列命令，核对并提交生成的 `STAGE0.json`。同一份第 0 步锁下，中断后可以复用已完成的逐题记录。该步骤在筛查时钟之外。

```bash
"$PY" -B -m "$PKG.drive" --stage0
```

## 筛查

准备并提交包内的 `AUTHORIZATION.screen.json`。使用 `run_family="rsi-ladder"`、`cell_id="screen"`、`approved_by_user=true` 和真实的 `user_approval_text`。其中 `screen_caps` 的内容如下。

```json
{"hours":24,"luna_usd":25,"haiku_usd":14,"max_requests":65000,"max_tokens":1100000000}
```

```bash
"$PY" -B -m "$PKG.drive" --screen
```

程序为下一个 `gs-档位-短名-序号` 单元生成锁，过 `runner --check` 后运行。屏幕每组只显示五条门槛和下一步结论。保留原组及顶替组的全部公开记录。未知故障在读分前停下，保留现场。已完成的组由驱动从封存记录续算。筛查结束后，程序删除未入选题超过 1 GB 的镜像，保护入选题仍引用的镜像 ID。

筛查每组的 Haiku 看守为 $5，同组各段合计。整个筛查共用 $14 和 24 小时，各段运行用时相加。开组前和组内撞限时，程序核对筛查与整轮余量，须容纳一组整段的时钟（最坏用时和余量）加清理、4,000 次请求、6,000 万 token、Haiku $4.32 和 Luna $1.53。组内撞上筛查或整轮上限时，该点记“没筛完”，入选表给出停止的遍次和候选序号。门槛 5 使用组所在段的 Haiku 总额，含未标组名的预留，上限 $0.40。

提交 `results/SELECTION.json`、各筛查组的公开记录和判定、自动生成的筛查锁及 `IMAGE_CLEANUP.json`。若 `open_formal` 为假，执行以下命令即得到本轮规定的结论。

```bash
"$PY" -B -m "$PKG.analyze" --no-formal
```

## 正式轮

若 `open_formal` 为真，执行下列命令。程序按照已提交的入选次序生成每个正式单元的锁和批准草稿。

```bash
"$PY" -B -m "$PKG.write_lock"
```

逐份核对配置、种子、组数、金额和时钟，按真实授权填写文字并确认 `approved_by_user`。锁和完成的批准文件均须先提交。每个单元启动前按最坏时钟检查整轮余量，无法容纳的单元记录在自己的 `results/<单元>/NOT_STARTED.json`。

```bash
"$PY" -B -m "$PKG.drive"
```

整轮上限 112 小时、Luna 90 美元、Haiku 50 美元、20 万次请求、32 亿 token。每个正式单元上限为 Luna 22 美元、Haiku 14 美元、4.5 万次请求、7 亿 token。进程内 Haiku 账本硬上限 165 美元。时钟与请求预留见[预算代码](budget.py)。

一段未干净收尾时保留现场。段首空容器自检出现 1 分，筛查终止该题或正式轮终止该单元。只有确认是评分脚本或容器启动报错才自动续段，每个单元最多两次。已开始的正式组按原样保留。

正式单元因其他故障中断，查明原因并修复后，用 `"$PY" -B -m "$PKG.drive" "<单元>:<下一段号>"` 只续这个单元。前面各段都要有 `TERMINAL.json` 且清理通过。新段从下一个未开始的块继续。故障确认无法修复时，末段清理通过后执行 `"$PY" -B -m "$PKG.drive" --end "$cell" --reason "$reason"`，理由写一句话。将生成的 `results/<单元>/UNIT_END.json` 与该单元的公开记录一起提交。用无参数的 `drive` 按入选顺序继续。

## 公开审查与一次读分

下面的函数按入选次序列出正式单元。逐个查看 `--show`，核对名单、故障和送达审计后，在终端输入该单元的实际审查意见。每个单元的公开记录分别提交。整单元因预算未开的，提交它的 `NOT_STARTED.json`。

```bash
gline_cells() {
  "$PY" -B -c 'import json,sys
for r in json.load(open(sys.argv[1]))["selected"]:
    print("g1-{effort}-{short}".format(**r))' "$PKG/results/SELECTION.json"
}
reviews=()
while IFS= read -r cell; do
  folder="$PKG/results/$cell"
  if test -f "$folder/NOT_STARTED.json"; then continue; fi
  CLINE_CELL="$cell" "$PY" -B -m "$PKG.review" --show || break
  if ! test -f "$folder/PUBLIC_REVIEW.json"; then
    printf '请输入 %s 的实际审查意见：' "$cell" >/dev/tty
    IFS= read -r comment </dev/tty || break
    CLINE_CELL="$cell" "$PY" -B -m "$PKG.review" --lock --out "$folder" --comment "$comment" || break
  fi
  reviews+=("$folder")
done < <(gline_cells)
```

所有有运行现场的单元都封存并提交后，执行下面两行。第一行只看公开汇总。第二行检验各现场都被已提交的记录覆盖，且每个单元已有结局。程序先在固定的 `results/ANALYSIS/` 中原子创建 `SCORES_READ.json`，写下提交号和时间，再读取两次评分并发布 `ANALYSIS.json`。读分中途中断也会保留标记，后续调用会拒绝再次读分。

```bash
"$PY" -B -m "$PKG.analyze" --public "${reviews[@]}"
"$PY" -B -m "$PKG.analyze" --out "$PKG/results/ANALYSIS" "${reviews[@]}"
```

每项的 `included` 和 `excluded` 给出参与判断的配置和排除原因，`first_grade` 和 `second` 分别给出两次读法。另附每组、每个已开始位置、第 0 步和筛查全表，以及 F 线的历史描述数。离线复核命令和实机待核项见[交付报告](DELIVERY_REPORT.zh-CN.md)。
