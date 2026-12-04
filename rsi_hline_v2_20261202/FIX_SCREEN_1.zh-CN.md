# 筛查中途的第 1 项修复（Claude，2026-12-02 晚）

**出了什么事**：筛查第 6 组（`hs-low-kvgrpc-1`）跑到一半，19:25:42 整段停下，报错 `exec: <urlopen error [Errno 111] Connection refused>`。

- 检查员按规矩用 `rsi-probe` 去看执行者容器里的服务。镜像里没有 curl，就改用固定的 python3 探测（`rsi_share_v33/services.py`）。
- 服务当时没在监听，探测程序照实输出“Connection refused”，退出码 7。这本来是检查员该看到的观察。
- 锁定前第一轮修改（`f2dd5354f`，核对表第 5 条“环境故障两头都会判错”）给 Docker 外壳 `cleanup.Docker.call` 加了一条判断：读所有 docker 调用的 stderr，里面有共用清单里的词（`connection refused`、`unexpected eof`、`input/output error` 等）就算基础设施。不检查退出码的 `exec` 也照读，而这种 exec 的 stderr 是容器里程序自己的输出。
- 这一回读到的就是探测程序自己的话，被当成 Docker 守护进程连不上，抛错停了整段。执行者和检查员自己跑的命令（`DockerVM.run_script`）也走这条路：服务类的题上，执行者用 curl 连本机端口失败也会把整段停掉。前 5 组没碰上，它们的段都是程序按规则正常收尾的。

**当时机器正常**：docker exec 执行了探测、带回了程序的退出码；内存看守 ok，虚拟机可用 7,358 MiB；两本账本没有没结的请求。

**改了什么**（最小改动）：不检查退出码的 `exec`，只认 Docker 客户端自己的“Cannot connect to the Docker daemon”。其余调用照旧用共用清单，按实测余量判磁盘满的那条也照旧。

- 测试：`test_program_stderr_is_not_a_docker_fault`（6 种情形）和 `test_failed_service_probe_returns_its_observation`。改前 4 项失败，改后全过。
- 全部离线测试逐文件跑，324 项全过。

**这一组怎么算**：程序的规则判不出单一起因，交 Claude 判。Claude 判 `infra`，按规则顶替一次，判定写在 [SCREEN_RULINGS.json](SCREEN_RULINGS.json)。判定早于读分（这一组没有读过分），附现场哈希。这一段已花的钱照记：Muse 72 笔、Haiku 82 笔。

**别的没动**：锁、上限、门槛、入选规则都没改。批准文件改绑了新的代码哈希，旧哈希和原因写在它的 `source_changes` 里。
