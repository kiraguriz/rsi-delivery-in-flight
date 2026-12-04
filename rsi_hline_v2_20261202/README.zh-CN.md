# H 线第二份运行包

这个包依次运行一个开发组、最多两遍的筛查，以及有足够配置入选时的正式轮。Muse Ember 担任执行者和写手，写手固定 high，检查员沿用 Haiku high。每组 8 个位置，最多 4 个执行者同时做题。开发组和正式轮都用 F 线的 `split_free`，在笔记落板时给仍在做的同伴组内随机分送。筛查组只记录名单，所有位置都收不到笔记。[设计第 3 稿](../rsi_hline_design_v1_20261202/DESIGN.zh-CN.md) · [实现说明](IMPLEMENTATION_BRIEF.zh-CN.md)

第一份包的四个试跑组已结束。这份包使用新运行号 `rsi-hline2-*`，新增 39 道候选题、按次序做的环境检查、正式判断，以及 Muse 本地估算输入上界。完整生成请求的 UTF-8 JSON 不超过 436,000 字节、对话只有已知内容块时，跳过平台数 token。其余请求仍先数，超过输入上限就结束该位置。跳过时生成回执保留字节数，供未知请求的两份 token 统计使用。账本仍保留原预留。[题池和次序](POOL_AUDIT.json) · [执行者](muse_actor.py) · [统计](accounting.py)

| 阶段 | 运行号中的单元 | 时钟上限 | Muse | Haiku | 请求数 / token |
|---|---|---:|---:|---:|---:|
| 开发组 | `h0-low-sched-2` | 3 小时 | $3 | $5 | 6,250 / 1 亿 |
| 筛查合计 | `hs-{low或medium}-{短名}-{序号}` | 54 小时 | $50 | $22 | 60 万 / 30 亿 |
| 正式每单元 | `h1-{档位}-{短名}` | 见下 | $20 | 20 组 $14，24 组 $16 | 每组 6,250 / 1 亿，按组数累加 |
| 第二份包合计 | 含上述三阶段 | 146 小时 | $115 | $66 | 100 万 / 70 亿 |

普通单组看守为 Muse $8、Haiku $5，开发组使用表中更小的 Muse 限额。进程内两本账的硬上限分别为 $140、$185。筛查开组前须能容纳 5 笔 Muse 共 $2.46、4 笔 Haiku 共 $4.32，以及下一组的完整时钟、请求数和 token。正式每单元的时钟为组数乘以 `2 × (题目时限 + 600) + 300` 秒，再加清理 1,800 秒。[预算](budget.py)

## 准备和开发组

下列命令供 Claude 审包、取得各阶段真实运行授权后使用。命令从父目录运行，使用同一个 Bash 或 zsh。独立 Python 进程绑定一个单元。批准草稿随包为假，实际批准文字和运行包由操作人核实、提交。

```bash
cd /Users/haitianzhu/Projects/Research/10_rsiagent_self_improvement
PKG=rsi_hline_v2_20261202
PY=/Volumes/Apple/ResearchRuntime/terminal-bench-v1/venv/bin/python
OUT=/Volumes/Apple/ResearchRuntime/hline-v2
unset CLINE_CELL BLINE_CELL LADDER_LEG
export PYTHONDONTWRITEBYTECODE=1
"$PY" -B -m "$PKG.pool_audit"
"$PY" -B -m "$PKG.write_lock" --trial
```

核对 `LOCK.h0-low-sched-2.json`。这一组用原来的 scheduler 题目目录、Muse low、种子 2026120205。填写并冻结同名批准文件，提交运行包、锁和批准后运行。

```bash
cell=h0-low-sched-2
CLINE_CELL="$cell" LADDER_LEG=1 "$PY" -B -m "$PKG.runner" --check &&
CLINE_CELL="$cell" LADDER_LEG=1 "$PY" -B -m "$PKG.runner" --authorization "$PKG/AUTHORIZATION.$cell.json"
```

等这一段退出，核对 `TERMINAL.json` 和 `CLEANUP.json`。查看公开记录，核对 8 个位置、随机名单、送达、未知请求、跳过和实际数 token 的次数，再输入当次审查意见。

```bash
CLINE_CELL="$cell" "$PY" -B -m "$PKG.review" --show
IFS= read -r comment
CLINE_CELL="$cell" "$PY" -B -m "$PKG.review" --lock --out "$PKG/results/$cell" --comment "$comment"
```

提交 `results/h0-low-sched-2/PUBLIC_REVIEW.json` 后执行下一条。程序只汇总本单元的一组，先写读分标记，再写 `results/TRIAL/DEVELOPMENT.json`。这是开发数据，只作描述。进入下一阶段前归档并提交开发结果。

```bash
"$PY" -B -m "$PKG.trial"
```

## 取题和筛查

操作人在联网环境执行取题。程序从 `laude-institute/terminal-bench-2` 的提交 `69671fbaac6d67a7ef0dfec016cc38a64ef7a77c` 获取入池任务，在外置盘的 `hline-v2-tasks/` 校验文件。原生评分所用文件随题保存，跳过参考解。此步不拉镜像。生成的筛查锁固定取题回执、题池、各题公开输入、设计和判断种子。

```bash
"$PY" -B -m "$PKG.fetch"
"$PY" -B -m "$PKG.write_lock" --screen
```

按设计完成锁前审查，核对 `TASK_FETCH.json`、`LOCK.screen.json` 和 `AUTHORIZATION.screen.json`，填写实际批准并提交。筛查用以下命令脱离会话运行。重复启动前确认原驱动已退出，续跑使用同一命令。

```bash
mkdir -p "$OUT"
nohup "$PY" -B -m "$PKG.drive" --screen </dev/null >>"$OUT/screen-driver.log" 2>&1 &
```

- 按种子 20261202 的固定次序从 low 开始。首次轮到才拉镜像、钉住镜像 ID 和仓库摘要，再查最后一个 WORKDIR、空容器两次评分、克隆和适用探针。主机盘至少剩 100 GiB，虚拟机至少剩 40 GiB。基础设施报错保留现场，修复后接着跑。每道题的镜像、环境结论和清理回执在 `results/environment/<短名>/`。
- 每个单元先锁公开记录，再由程序读取两次评分。五条门槛要求组完整、至少两个在途同伴且有笔记、来源做对、已评分位置的两次评分全一致、检查员整段至多 $0.55 且组用时至多两倍题目时限加 600 秒。组完整允许一个有公开未知标记且两次都缺分的位置。两个有效组都过门槛且在途同伴至少两次明确做错才入选。
- 第二遍只考虑 low 上有有效组、这些组都过门槛 1 和 4、全部已知首评分合计零次做对的题，包括七错一未知。档位升到 medium。彻底出局就按摘要核对并清理镜像，可能再筛的保留到第二遍，入选的保留给正式轮。
- 同有题自身和基础设施故障证据时不顶替。未收录的故障且没有题自身证据时，驱动停在读分前。Claude 查看该单元的 `FAULT_SCENE.json` 及所列公开文件，在 `SCREEN_RULINGS.json` 的 `rulings` 中追加 `cell`、`category`（`task` 或 `infra`）、`reason`、`epoch`（Unix 秒）及现场文件本身的 `scene_sha256`，提交后续跑。读分标记绑定分类与审查材料。每题两遍合计最多顶替一次。
- 若控制进程异常消失，先保全现场并确认虚拟机已停。在运行过的单元上用下面的命令生成中断记录。程序核对进程、锁和虚拟机状态，自行取公开文件摘要。然后按该阶段的续跑命令恢复。

```bash
"$PY" -B -m "$PKG.interruption" "$cell" "$leg"
```

`results/hs-*/` 保存 `PUBLIC_REVIEW.json`、`SCORES_READ.json`、`SCREEN_VERDICT.json`。`results/SELECTION.json` 记录每遍结果、已查环境数 C、环境不过数 X、未轮到数 U、已筛点 M、入选配置 K，以及撞上限时的位置和未筛点。等待驱动退出并核对镜像清理记录，提交筛查输出和对应的锁。如果 `open_formal` 为假，生成设计规定的结论即结束。

```bash
"$PY" -B -m "$PKG.analyze" --no-formal
```

## 正式轮

`open_formal` 为真时，按已提交的入选次序生成正式锁和批准草稿。入选 2 个配置时每个 24 组，3 个时每个 20 组。核对每单元的配置、镜像、组数、时钟和种子，逐份填写实际批准，提交后启动驱动。

```bash
"$PY" -B -m "$PKG.write_lock"
# 完成各正式单元的批准与冻结后再启动
nohup "$PY" -B -m "$PKG.drive" </dev/null >>"$OUT/formal-driver.log" 2>&1 &
```

发生故障后，已开始的组照报。需要续段时设置实际单元和下一段号，运行下面第一条；驱动退出后用上面的无参数命令继续其它单元。若已决定结束不可恢复的单元，使用第二条，给出实际的一行理由。记录在 `results/<单元>/UNIT_END.json`。整单元因整轮余量不足而未开时会有 `NOT_STARTED.json`。

```bash
nohup "$PY" -B -m "$PKG.drive" "$cell:$leg" </dev/null >>"$OUT/formal-driver.log" 2>&1 &
# 仅在确定结束该单元时使用
"$PY" -B -m "$PKG.drive" --end "$cell" --reason "$reason"
```

下面逐个读取入选名单、查看公开记录并封存审查意见。先提交各单元的审查和结束记录，包括未开单元的决定，然后执行最后两条分析命令。

```bash
formal_cells() {
  "$PY" -B -c 'import json,sys
for r in json.load(open(sys.argv[1]))["selected"]:
    print("h1-{effort}-{short}".format(**r))' "$PKG/results/SELECTION.json"
}
reviews=()
while IFS= read -r cell; do
  folder="$PKG/results/$cell"
  if test -f "$folder/NOT_STARTED.json"; then continue; fi
  CLINE_CELL="$cell" "$PY" -B -m "$PKG.review" --show || break
  if ! test -f "$folder/PUBLIC_REVIEW.json"; then
    printf '请输入 %s 的实际审查意见\n' "$cell" >/dev/tty
    IFS= read -r comment </dev/tty || break
    CLINE_CELL="$cell" "$PY" -B -m "$PKG.review" --lock --out "$folder" --comment "$comment" || break
  fi
  reviews+=("$folder")
done < <(formal_cells)

# 完成公开审查并提交后
"$PY" -B -m "$PKG.analyze" --public "${reviews[@]}"
"$PY" -B -m "$PKG.analyze" --out "$PKG/results/ANALYSIS" "${reviews[@]}"
```

分析覆盖所有已开始的位置。主判断按随机分到哪一边计算。时间最坏读法把送的一边结束于未知请求的位置推至原时限，使用与主读法相同的重分。两种读法取较大的 p 参与 Holm。人数够而统计量为空的项目以 p = 1 进入校正，另报无法估计。输出包括两次评分、各单元的坏组、分组后是否还请求、实际收到及其延迟、按位置和分组列出的 Muse 故障。固定读分标记和结果在 `results/ANALYSIS/`。[判断和措辞](judgment.py) · [正式分析](analyze.py)

每段原始公开记录在 `$OUT/rsi-hline2-<单元>-<段号>/`。Muse 数 token 决策在段目录的 `transport/COUNT_SKIPPED.jsonl`。该组结束后释放的 Muse 未知名额逐笔记入段目录的 `capacity_releases/`，操作人据此补记当前进度。筛查活跃时钟在 `$OUT/screen-clock/`，拉取、重试、检查和清理都计时，停机排查的间隔排除。[离线复核与交付边界](DELIVERY_REPORT.zh-CN.md)
