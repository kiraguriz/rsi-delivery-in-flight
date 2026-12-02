# 给 GPT 6.2 Astra 的实现说明：C 线第二批的运行包

2026-11-24，Claude 写。这份说明是规格。你觉得哪条不对，照你的判断写，但要在交付报告里逐条说明偏离了什么、为什么。

## 目标

按[第二批的设计](../rsi_cline_design_v2_20261124/DESIGN.zh-CN.md)，在本目录 `rsi_cline_v2_20261124/` 里写出运行包和分析代码，离线测试通过。**不发起任何真实运行。**

这个包是 [C 线第一版的包](../rsi_cline_v1_20261123/README.zh-CN.md)的下一版。做法：把第一版的代码文件抄进本目录再改（它们之间用相对导入，抄过来就能用）；第一版磁盘上的文件一个字节不动。**改动越少越好**：除了下面列出的，行为要和第一版完全一样，Claude 会用 `diff -ru ../rsi_cline_v1_20261123 .` 逐行审。

## 硬约束

1. **只在本目录里新建、修改文件。** 别的目录不改，也不留新文件（包括 `__pycache__`，跑 Python 一律带 `-B`）。
2. **不提交、不暂存、不推送。**
3. **不调用模型，不启动虚拟机或 Docker，不往 `/Volumes/Apple/ResearchRuntime` 写任何东西。** 那里可以只读地看目录结构、账本的表结构、已结束运行的公开记录（`PUBLIC_REVIEW.json`）。不要打开任何评分文件（`SCORE.json`、`RESULT.json`、`grading*/`），不要读任何题的隐藏测试、参考答案。排除清单（`cleanup_followup_20261103/TASK_EXCLUSIONS.json`）上的题不读题面。
4. 测试只跑离线的，不并行。命令：

   ```bash
   cd /Users/haitianzhu/Projects/Research/10_rsiagent_self_improvement
   env -u CLINE_CELL -u BLINE_CELL -u LADDER_LEG PYTHONDONTWRITEBYTECODE=1 /Volumes/Apple/ResearchRuntime/terminal-bench-v1/venv/bin/python -B -m pytest -q -p no:cacheprovider rsi_cline_v2_20261124/<测试文件>
   ```

   一个进程只能绑定一个包的单元，本包的两个测试文件分开跑。
5. 不读 API key，不打印任何凭据文件。

## 先读什么

1. [第二批的设计](../rsi_cline_design_v2_20261124/DESIGN.zh-CN.md)和[第一版的设计](../rsi_cline_design_v1_20261123/DESIGN.zh-CN.md)。
2. `../rsi_cline_v1_20261123/` 的全部 `.py`、`README.zh-CN.md`，以及一份锁定文件（`LOCK.c1-low-eig.json`）和一份批准文件的样子。
3. `../ledger_read_wait_v1_20261124/`（读账本多等一会儿的修复，第一版里只从 `c1-low-eig` 第 2 段起登记）。

## 要抄过来的文件

`__init__.py`、`plan.py`、`protocol.py`、`write_lock.py`、`modes.py`、`cleanup.py`、`budget.py`、`runner.py`、`launch.py`、`drive.py`、`review.py`、`accounting.py`、`selection.py`、`analyze.py`、`judgment.py`、`test_runtime.py`、`test_analysis.py`。

不抄：`fetch.py`、`images.py` 和它们的记录（题目文件和镜像都已经在了）、任何 `LOCK.*.json`、`AUTHORIZATION.*.json`、旧的说明和报告。

## 要改的地方

### 1. 点和次序（`plan.py`）

- `PREFIX = 'rsi-cline2-'`。另留 `V1_PREFIX = 'rsi-cline1-'`。
- 第二批的候选，按这个次序，每个带档位。题目文件夹照第一版 `plan.CANDIDATES` 里同一道题的写法：

  | 次序 | 题 | 短名 | 档位 |
  |---|---|---|---|
  | 1 | regex-log | relog | none |
  | 2 | large-scale-text-editing | lste | medium |
  | 3 | headless-terminal | hterm | none |
  | 4 | sqlite-with-gcov | gcov | medium |
  | 5 | fix-git | fixgit | none |
  | 6 | write-compressor | wcomp | medium |
  | 7 | kv-store-grpc | kvgrpc | none |
  | 8 | constraints-scheduling | constr | none |
  | 9 | modernize-scientific-stack | modsci | none |

- 单元名：探查 `cq-<档位>-<短名>`（如 `cq-none-relog`、`cq-medium-lste`），正式 `c2-<档位>-<短名>`。种子：正式 `2026112400 + 次序`，探查再加 30。
- `EIG = 'c1-low-eig'` 留在 `POINTS` 里（`kind='formal'`，题 largest-eigenval，档位 low，种子和第一版相同），另加一个字段标明它是第一版的包跑的。`run_id(EIG, leg)` 要给出第一版的名字（`rsi-cline1-c1-low-eig-<段>`）。**本包不运行它**：`write_lock`、`runner`、`launch`、`drive` 遇到它都拒绝；它只在分析里出现。
- 没有试跑单元（`TRIAL` 去掉）。
- `PROBES` 是上面 9 个探查单元的次序。`SELECTION`：`order=PROBES, fixed=EIG, used_before=True, take_first=2, minimum_tasks=2`，五条 `conditions` 的文字和第一版完全相同，另加 `batch=2`。
- 六种排法 `ORDERS`、`schedule()` 的做法不变。

### 2. 预算（`budget.py`）

- `OUT_ROOT`、`ROUND_CAPS`、`HAIKU_CEILING_USD` 和第一版相同（接着用同一轮的上限）。
- `RUN_PREFIXES = (plan.V1_PREFIX, plan.PREFIX)`：整轮已用的花费、请求、token、机器时间要把第一版的运行和本包的运行都算进去。
- 探查单元的上限照第一版（2.5 小时、$10、4,000 个请求、6,000 万 token、检查员 $8）。正式单元照第一版留零，等 Claude 选题后填；`EIG` 不需要上限（不在本包运行）。去掉第一版里给 `EIG` 填数的那几行。

### 3. 绑定和运行（`protocol.py`、`runner.py`、`launch.py`、`drive.py`、`write_lock.py`）

- `CLINE_CELL` 没设时不再默认 `EIG`：默认取 `PROBES[0]`。绑定到 `EIG` 时，凡是要运行或写锁的入口都报错，说明这一格是第一版跑的。
- 锁定文件的 `schema` 改成 `rsi-cline/2-lock`，其余字段照第一版；`selection`、`judgment` 用本包的。
- `runner.py` 里的修复登记：读账本多等一会儿（`ledger_read_wait_v1_20261124`）对本包**所有单元从第 1 段起**生效；第一版里别的登记照抄（对当前单元从第 1 段起）。
- 任务文件夹：第一版用 `plan.CANDIDATES` 的三元组往 `tasks.TASKS` 里登记，本包的候选多了档位一列，登记的做法照旧。largest-eigenval 已在题表里。
- 档位 `none`、`medium` 要过 `original.effort_check`；过不了就在交付报告里写明卡在哪，不要绕。

### 4. 选题（`selection.py`）

- `assess()` 一个字不改。
- `select()`：按 `plan.PROBES` 的次序，过关的前 2 个记进 `taken`（`cq-` 换成 `c2-`），`taken` 以 `EIG` 开头；`open_formal = len(taken) >= 2`。`schema` 改成 `rsi-cline/2-selection`。`--public`、`--progress`、`--out` 的用法不变。

### 5. 分析和判断（`analyze.py`、`judgment.py`）

分析要同时读两种单元：

- `c1-low-eig`：公开记录在 `../rsi_cline_eig_result_v1_20261124/c1-low-eig/`，锁定文件在第一版的包目录里，锁里的 `selection` 是第一版的，运行名用第一版的前缀。核对它时照第一版对它的核对办法（可以直接调用第一版包里的函数，或按单元取对应的锁目录和前缀；哪种改动少用哪种）。
- 本包的正式单元 `c2-*`：锁在本目录，核对照第一版的做法。

输出（`ANALYSIS.json`）在第一版的基础上：

- `formal`：照第一版，连 `EIG` 在内的全部正式单元（这是锁定的主读法）。
- `new_only`：同样的两步判断（`primary`、`interaction`、`stop`、`text`）只用新题算一遍。有 2 道新题各 5 对才算“够”；不够时 `text` 是“配对不足”那一句。
- `stop_successes_new`：新加的一项检验。只用新题，比较 B 对 A（`on_finish` 对 `new_only`）的组内做对数，单侧（B 更多），用和主判断同一种精确置换检验（`metric(pairs, 'successes', test=True)` 那一套），0.05，至少 2 道新题各 5 对才判，不和别的一起校正。给出效应量、95% 区间、p、`sufficient`、`passed` 和读法：
  - 过了：`带停止工具时，在途送达让组内做对更多，在新题上重现了。`
  - 没过：`largest-eigenval 上看到的多做对 2.4 次，在新题上没有测出来。`
  - 不够：`配对不足，判断不完整。`
- `final`：最后的读法。`new_only` 够判时取 `new_only` 的读法，并注明和 `formal` 的读法一样不一样；不够时取 `formal` 的读法，后面加一句`其中 largest-eigenval 那一格的分是定第二批之前读过的。`
- 第一版已有的其余各项（`per_cell`、`second_grade`、`eig_second_grade`、`tools`、`peers`、`all_positions`、`grade_agreement`、`sensitivity`、`public.before_note` 等）照旧；`excluding_eig` 可以留着，也可以并进 `new_only`，交付报告里说明。
- `judgment.RULE` 里把上面两条新加的规则写进去（英文，和现有条目同样的写法），这样它们进锁定文件。

### 6. 测试

把两份测试改到本包上，全部通过。至少要有：

- 候选的次序、档位、单元名、种子；`run_id` 对 `EIG` 给第一版的名字、对新单元给新前缀；运行入口拒绝 `EIG`。
- `budget.round_use` 把两种前缀的运行都算进去（用临时账本和临时目录）。
- 选题：过关的前 2 个入选、第 3 个过关的不取；一个都不过时 `open_formal` 为假。
- 分析：用合成数据（`EIG` 加两道新题），`formal`、`new_only`、`stop_successes_new`、`final` 都算得出来；只有 1 道新题时 `new_only` 和 `stop_successes_new` 读作配对不足，`final` 带上那句说明。
- 读账本多等一会儿从第 1 段起登记。

## 交付

- 代码和测试。
- `README.zh-CN.md`：照第一版 README 的写法，写本包怎么用（探查、选题、正式轮、锁公开记录、读分的命令），和第一版不同的地方列清楚。
- `DELIVERY_REPORT.zh-CN.md`：做了什么、每个文件相对第一版改了什么、测试命令和结果、偏离本说明的地方、你拿不准要 Claude 定的地方。

写法要求：中文说明用直白的话，不用黑话；代码注释用英文，和第一版一致。
