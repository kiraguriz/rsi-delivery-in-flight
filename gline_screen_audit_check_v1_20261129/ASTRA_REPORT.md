**六组判定与 `SCREEN_VERDICT.json` 全部对上。ppc 的原生分数确实是两遍全 0，但按公开题面，8 个位置都完成了证明。建议在执行 `medium` 前暂停 ppc，保留原判，单列评分环境更正。**

### 1. 六组独立重算

每组都启动了 8 个位置。门槛依次为干净且双评齐全、有笔记且至少两人在途、来源首评正确、双评一致、费用和用时均合格。`1` 为过，`0` 为未过。费用取整段 Haiku 金额。判据见 [LOCK.stage0.json 第 72 行](/private/tmp/claude-501/-Users-haitianzhu-Projects-Research/daf747bf-d554-41ac-8ec0-f48bfa9897d4/scratchpad/astra_gline_screen_audit/pkg/LOCK.stage0.json:72)。

| 组 `gs-low-` | 归类 | 门槛 1–5 | 来源首分 | 首评对 / 缺 | 在途 / 其中错 | Haiku 美元 / 组秒 | 状态 / 第二遍 |
|---|---|---|---|---|---|---|---|
| cmhc-1 | clean | `11111` | a2＝1 | 8 / 0 | 3 / 0 | .35364 / 2087.84 | pending / stop，待第二组 |
| cmhc-2 | clean | `11110` | a3＝1 | 8 / 0 | 3 / 0 | .57112 / 2250.06 | rejected / none |
| mteb-1 | infra | `00000` | a1＝0 | 1 / 1 | 0 / 0 | .11642 / 缺 | pending / stop，待顶替 |
| mteb-2 | infra | `01001` | a3＝0 | 1 / 2 | 3 / 1 | .12596 / 1825.64 | rejected / stop，顶替用尽 |
| emv-1 | clean | `10011` | 无来源 | 0 / 0 | 0 / 0 | .02468 / 4192.99 | rejected / medium |
| ppc-1 | clean | `11011` | a1＝0 | 0 / 0 | 2 / 2 | .05297 / 363.96 | rejected / medium |

重算用了各现场的 `SCHEDULE.jsonl`、`BOARD.jsonl`、`PUBLIC_LOCK.ended_epoch` 和两份 `SCORE.rewards.reward`，并核对了组锁、送达记录和公开审查的哈希。mteb-1 的笔记见 `LATE_NOTE.json`，未落板；a8 缺双评，且无 `GROUP.seconds`。mteb-2 的 a4、a6 缺双评，在途三人是 a1 错、a2 对、a4 未知。费用因材料不含逐笔账本，只能用 `PUBLIC_REVIEW.processes[0].cost_by_provider.haiku.usd` 重判门槛，请求笔数与 `CLEANUP.ledgers.haiku.own_calls` 六组均相符。

### 2. 开跑后三处改动

- **账本索引与释放正确。** 两库各加三个索引，事务核对前后行数、计费金额及 token 合计。mteb-1 已终止，a8 的已知、未知两次结账都遇写锁；仅该笔由 `pending` 转为 `unknown_released`，保留 **$0.306、1,178,000 token**，未重发。公开记录中唯一重发属于 a6。符合研究底线，组判定不变。见 `ledger_index_v1_20261129/__init__.py` 第 37–49、67–87 行，现场 `LEDGER_RELEASE.json` 第 3–14 行及 `PUBLIC_REVIEW.processes[0].requests_without_result`。
- **磁盘归因对本案正确，通用规则写宽了。** mteb-2 的 `DOCKER_EVENTS.jsonl` 第 1–5 行同时有 daemon commit I/O 错误和写主机快照卷空间耗尽，a4、a6 各有 `INTERRUPTED_DOCKER.json`。旧程序在未知故障处停下，新程序才产出 `infra → rejected/stop`；此前没有封存判定被翻转。`review.py` 第 160–168 行汇总全段 stderr，`screen.py` 第 76–79 行又可匹配任一位置的 Docker 中断。应关联故障位置、操作及目标卷，混合或无法归因时仍停查，才能符合设计第 304–314 行。
- **100 GiB 是新增的开段条件。** 它保留了原有五门槛、换档、顶替和预算规则；现场确实在 10.4 GiB 时拦下 emv，清理后才开组，未改变六组判定。应注明生效版本，并确认查到的是外置卷，避免挂载缺失时沿父目录查到系统盘。见 `runner.py` 第 98–114 行、`SCREEN_LOG.txt` 第 64–70 行。

### 3. ppc 与其余八题的环境

**ppc 的目录错配成立；评分器具体在哪一步判零，材料不足以坐实。** 运行器强制并告知 `/app`，镜像却把原题放在 `/workspace/plus_comm.v`。按 a1 至 a8 顺序，`positions/b01-sh-a*/actor/iter_*/trace.txt` 的第 **05、03、05、07、03、03、07、04** 次迭代分别留下成功编译和 `.vo` 产物证据，八份哈希均与位置公开锁相符；a3 另有 `iter_07` 的 `coqchk` 成功记录。因此来源 a1 和在途 a3、a4 也都完成了公开任务。两遍原生共 16 个零照报。相对路径误判与现场吻合，评分脚本及输出已移除，不能确认唯一原因。见 `docker_vm_excerpt_lines60-110.py` 第 21–26、60–61 行，ppc `Dockerfile` 第 10–13 行、`instruction.md` 第 6–11 行。

**其余八题的最终 `WORKDIR` 全是 `/app`，未发现另一道可确认必败的题。** CMHC 有 16 次首评为 1；MTEB 两组各有一次为 1。EMV 的域名预检为 `untestable`，但现场 a1 的 `iter_14/trace.txt` 第 46–52 行已读出视频及 3 分 10 秒时长。COBOL 的源码、输入和数据均按题面复制到位。仍有三类未验证的限制：

- Caffe 要下载、CPU 编译并训练 500 次；缺 Python 导致并发预检未测成，另附的 Caffe 公开审查中八个位置都触及内存上限。HF 只验证了四容器导入，权重下载、2 GiB 内推理及后台服务仍待验证。见两题 `instruction.md`、`STAGE0.json` 第 3091、3648 行及 Caffe `PUBLIC_REVIEW.rows[].position_faults`。
- Mailman 已装服务，但需写 `/etc`、本地投递且保有运行进程；HF 同样依赖后台进程。只读、断网的检查员克隆不能证明服务在原生评分时仍可访问。见 Mailman `instruction.md` 第 9–16 行、运行器摘录第 25–37 行。
- ARS 题面明确要求自行安装 R，输出写 `/app`；镜像只额外复制了加密包，公开题面没有解密依赖。软件源可达性仍未验证。见 ARS `instruction.md` 第 16–20 行、`Dockerfile` 第 3–7 行。

### 4. ppc 的处置

锁定规则给出的第二遍去向确为 `medium`。**建议暂停执行该项，先做无模型的评分正对照**：用一份满足公开题面的已编译证明，经同一原生评分入口，仅改变工作目录，对照 `/app` 与 `/workspace`。第 0 步的空提交双零只能排查假阳性。若确认目录导致假阴性，另版修复并锁定工作目录，原 low 组、两个零分序列、分母和成本全部保留，与更正并排报告；跳过旧版 `medium` 也应明确记为方案偏离。若对照排除评分异常，再按原锁推进。依据为 [设计第 130–145、295 行](/private/tmp/claude-501/-Users-haitianzhu-Projects-Research/daf747bf-d554-41ac-8ec0-f48bfa9897d4/scratchpad/astra_gline_screen_audit/DESIGN_G.zh-CN.md:130)及[研究底线第 10–17 行](/private/tmp/claude-501/-Users-haitianzhu-Projects-Research/daf747bf-d554-41ac-8ec0-f48bfa9897d4/scratchpad/astra_gline_screen_audit/RESEARCH_RULES.zh-CN.md:10)。