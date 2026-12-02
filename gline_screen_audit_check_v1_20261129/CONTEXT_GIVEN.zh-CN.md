# 这次审计的背景（Claude 写）

- G 线的设计和运行包锁定前，你们各审过两次（见 PACKAGE_REVIEW_CHECK.zh-CN.md）。11/29 05:47 起按锁定的规则筛查。现在第一遍（low）跑到第 5 道 caffe-cifar-10（还在跑，不在材料里）。
- 已经判完的 4 道题、6 个筛查组：
  - custom-memory-heap-crash：gs-low-cmhc-1（过）、gs-low-cmhc-2（门槛 5 不过）→ 第二遍挪到 none。
  - mteb-retrieve：gs-low-mteb-1 坏在 Luna 账本写锁超时（判基础设施，开顶替组）；gs-low-mteb-2 跑完时主机外置盘写满、容器快照导不出 → 判基础设施；顶替用完 → 出局。
  - extract-moves-from-video：gs-low-emv-1，8 次全错，没有来源、没有笔记 → 第二遍挪到 medium。
  - prove-plus-comm：gs-low-ppc-1，来源做错，在途 2 人也错 → 第二遍挪到 medium。
- 开跑后 Claude 自己改了三处（不是 Astra 写的，只跑了离线测试，没人审过），全在 POST_START_CHANGES.diff 和 ledger_index_v1_20261129/：
  1. 两个账本加三个索引，并把 mteb-1 留在 pending 的那一笔释放成 unknown_released（runs/rsi-gline1-gs-low-mteb-1-1/LEDGER_RELEASE.json）。
  2. 公开审查认出 “no space left on device”，归为基础设施故障 host_disk（screen.py、review.py）。
  3. 开每一段前查主机外置盘剩余，不足 100 GiB 不开（runner.py）。
- **Claude 刚发现的问题（请独立核对，不要直接采信）**：执行环境把每个容器的工作目录写死成 /app（docker_vm_excerpt_lines60-110.py，原文件 rsiagent_return_v3/docker_vm.py 第 83 行 `--workdir /app`，第 204 行告诉模型工作目录是 /app）。九道候选题里只有 prove-plus-comm 的 Dockerfile 是 `WORKDIR /workspace`（tasks/*/environment/Dockerfile）。原生评分在容器的当前目录下按相对路径找 plus_comm.v。Claude 看了 ppc 第 1 个位置的对话（runs/rsi-gline1-gs-low-ppc-1-1/positions/b01-sh-a1/actor/transcript.json）：模型找到了 /workspace/plus_comm.v，补完证明，coqc 编译通过；评分记 0。所以 ppc 的“来源做错”可能是环境的问题，不是题难。第 0 步只查了“空的提交得 0”（反向检查），没查“做对能得 1”。
- 材料里没有评分程序的测试原文和输出（grading*/native 去掉了），只有每个位置的 SCORE.json（两次评分的分数）。runs/ 下也去掉了容器快照、传输记录和 STREAM_EVENTS。
- 筛查组的分是程序按设计读的（门槛 3、4 要用）；正式轮还没开，没有任何正式数据。
