# 筛查中途的第 3 项修复（Claude，2026-12-03 凌晨）

**出了什么事**：筛查第 22 组（`hs-low-caffe-1`，caffe-cifar-10 × low）01:56:00 在开组前停下，报错 `Docker operation failed: image: Error response from daemon: No such image: sha256:9e48389b…`。

- 每段开头有一个技术检查（往一个公开镜像里写个标记、读回来核对），它按 ID 固定用镜像 `sha256:9e48389b…`（`opus_live_round_v1_20261109` 的 `IMAGE`）。代码注释写的是 scheduler 的镜像，实际是 `alexgshaw/configure-git-webserver:20251031` 那一份：两个名字曾指向同一份内容，scheduler 这个名字现在指向 `sha256:19e79aa4…`。
- configure-git-webserver 两组跑完都没入选，程序按规则删它的镜像。清理只按名字比对“还要用的镜像”名单，不比 ID，也不知道技术检查要用这份。那时这个名字是这份镜像在虚拟机里唯一的名字，删名字就把镜像一起删了。
- 下一道题 caffe-cifar-10 第 1 段：预检、反查（空答案两次评分都是 0）都过了，题目镜像在。到技术检查这一步找不到镜像，整段停下。这一组没有开始，没有发出任何模型请求。

**改了什么**（最小改动）：

- `images.cleanup` 也按 ID 比对：和技术检查的镜像同 ID，或和还要用的候选镜像同 ID 的，都保留不删，记 `retained_shared_ref: true`。只按名字比对的那条照旧。
- 测试：`test_cleanup_keeps_an_image_another_name_still_needs`（2 种情形，改前都失败）。全部离线测试逐文件跑，331 项全过。
- 镜像已恢复：按 gitweb 记录里的摘要 `alexgshaw/configure-git-webserver@sha256:9e48389b…` 拉回同一个 ID（1.8 秒），另打本地标签 `rsi-technical-marker:9e48389b`，以后的清理碰不到它。经过记在 [TECHNICAL_IMAGE_RESTORE.json](TECHNICAL_IMAGE_RESTORE.json)。排查时还按名字拉了一次 scheduler 的镜像（44 MB），它本来就是开发题的镜像，留着。gitweb 原来那份清理记录不改。

**这一组怎么算**：程序的规则判不出单一起因，交 Claude 判。Claude 判 `infra`，按规则顶替一次，判定写在 [SCREEN_RULINGS.json](SCREEN_RULINGS.json)。判定早于读分（这一组没有分），附现场哈希。

**别的没动**：锁、上限、门槛、入选规则、技术检查本身都没改。批准文件改绑了新的代码哈希，旧哈希和原因写在它的 `source_changes` 里。
