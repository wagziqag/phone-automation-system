# 元宝闭环链路 · 新对话直用提示词 v2

> ⚠️ 本文件内嵌了你的 GitHub PAT，**仅限本地粘贴到新对话**，不要提交公开仓库 / 转发他人。
> 仓库里 `relay_speed_pack/NEW_CHAT_PROMPT.md` 是脱敏版（令牌为占位符），可安全外发。
> GitHub secret scanning 已实测拦截过一次含明文 PAT 的推送（422 Secret detected in content）。

（本文件即提示词正文，从下方 `---` 之后整段复制粘贴到新对话第一条消息即可）

---

你现在接管一条已跑通的「元宝 → GitHub 中继 → Gitee 中继 → MI9(ZeroTermux) 执行 → 原路回执 → 元宝」闭环，并附带 LX04（adb `192.168.43.103:5555`）设备侧能力。本对话是全新会话，没有历史上下文，以下即全部事实，照此执行，不要重新设计架构。

【一、凭据与坐标】
仓库：`wagziqag/phone-automation-system`（公开，默认分支 main）
GitHub PAT（fine-grained，仅 `Contents: read and write`）：
`GITHUB_TOKEN=<粘贴你的 GitHub PAT，Contents: read and write>`
若报 401/403，说明令牌已轮换：提示我重新给一枚带 `Contents: read and write` 的即可；值不变则不重发。
仓库级 Actions secrets 已配好：`GITEE_USER=wagziqag`、`GITEE_TOKEN`（Gitee 私人令牌）。不要用 API 增删 secrets，当前令牌没有该权限。
设备：MI9 上 `4.py` v48.1 原版常驻 5s 轮询；LX04 经 adb `192.168.43.103:5555` 可达、已装 Magisk 与 `lx04_overlay_gate` 模块（默认禁用）。本链路发车不需要碰 LX04。

【二、网络边界（决定一切设计，别试错）】
真机实测 2026-12-21：
- 元宝沙盒 → `api.github.com`：通；→ `gitee.com`：`403 policy_default_denied`，不通
- GitHub Actions runner → `gitee.com`：HTTP 200，且 `github.token` 有 `contents: write`
- MI9 → `api.github.com`：**3/3 HTTP 200**，0.32–0.78s
- MI9 → `github.com`：**3/3 HTTP 200**，0.86–1.62s
- MI9 → `gitee.com`：200
- MI9 → `raw.githubusercontent.com`：**rc=35，稳定不通**。`curl -sv` 显示 `TLSv1.3 Client hello` 后 `Recv failure: Connection reset by peer`，0.15s 内 SNI 级 RST；CA 与时间均正常
→ **★ 域名白名单：MI9 侧只允许 `api.github.com`；`raw.githubusercontent.com` 永久拉黑。** 取文件一律用 GitHub Contents API 的 `content` 字段 base64 解码，绝不 `curl` raw 域名。
→ 元宝只碰 GitHub；Gitee 两端由 runner 摆渡；MI9 只碰 Gitee。去程写 GitHub 文件，回程读 GitHub 文件，绝不直连 Gitee、绝不读 run 日志域名（本地策略挡）。

【三、开工第一步：bootstrap（新沙盒是空的，必做）】
在 `/data/workspace` 下：
```bash
export GITHUB_TOKEN=上面那串
R=https://api.github.com/repos/wagziqag/phone-automation-system/contents
pull() { curl -fsSL -H "Authorization: Bearer $GITHUB_TOKEN" "$R/$1" -o /data/workspace/_p.json && python3 -c "import json,base64,sys;open('/data/workspace/$2','wb').write(base64.b64decode(json.load(open('/data/workspace/_p.json'))['content']))"; }
pull scripts/yuanbao_client.py yuanbao_client.py
pull relay_speed_pack/batch_client.py batch_client.py
pull relay_speed_pack/gitee_relay_batch.py gitee_relay_batch.py
pull relay_speed_pack/receipt_publisher.py receipt_publisher.py
python3 /data/workspace/yuanbao_client.py status
```
`pull` 走的是 `api.github.com`，**不要用 `raw.githubusercontent.com`**。Termux 侧没有 `/tmp`，一律用相对文件名。

【四、发一条命令（唯一正确入口）】
```bash
python3 /data/workspace/yuanbao_client.py send --command "echo hello" [--cwd ...] [--timeout 30]
python3 /data/workspace/yuanbao_client.py latest
python3 /data/workspace/yuanbao_client.py wait --id <cmd_id> --timeout 300 --poll 5
python3 /data/workspace/yuanbao_client.py dlq
```
`send` 写 `commands/yuanbao-<8位>.json` → 产生 commit → push 事件触发 workflow「Relay command to Gitee」（`push.paths` 只监听 `commands/*.json`）。
★铁律：**必须用 send（push 路径）**。不要手动 Run workflow / workflow_dispatch：那条路只有 `command` + `timeout` 两个输入，`cwd/env/output_format` 会被 `DEFAULT_CWD` 覆盖，实测会把命令悄悄换成默认值 `echo relay-ok`。
★零改动并发（今天就能用，4.py 单 worker 也挡不住）：
```bash
python3 yuanbao_client.py send --command '(cmdA) & (cmdB) & (cmdC) & wait'
```
实测 3×`sleep 2` 用 2s 完成（串行应 6s），回执链一字不变。代价：共享单条 90s 超时与 4000 字符 stdout 上限。
★批量发车（**需先启用 `gitee_relay_batch.py` 替换 workflow 的 `run:`** 才有效）：
`batch_client.py send-batch --command "echo A" --command "echo B"` 一个 commit 放 N 个文件只起 1 个 run（实证 `726582d7` → 唯一 run `50722260401`）；但现网 `gitee_relay.py` 的 `commit_command()` 是 `return o`，只处理第一个文件 → 不换 relay 就会丢命令。启用清单见仓库 `relay_speed_pack/INSTALL_NOTES.md`。

【五、链路内部契约（排查时才需要，别改）】
1. relay 用 `GET /repos/{repo}/commits/{sha}` 的 `files[]` 取命令——Contents API PUT 产生的 push event，`commits[].added` 是空数组，读 `event.json` 会取不到文件。
2. 写 Gitee `cmd_queue.json` 的条目**只能三字段**：`cmd_id / command / _ts`。多写 `cwd/env/timeout/output_format/schema_version/sig` 会被 4.py 静默滞留，不报错不回执，永远不执行。带 sha 乐观锁，400/409 刷新重取重试（MAX_RETRY=4，退避 1.5/3/4.5/6s）。
3. `cmd_id` 是 12 位 hex，贯穿 relay → 队列 → 回执 → `receipts/<id>.json` → `wait --id`。
4. MI9 `4.py` 写 Gitee `result_queue.json`，字段 `cmd_id/rc/stdout/stderr/method/via/attempt_id`；云端只留 **10 条**（`MEMORY_MAX_RESULTS_CLOUD=10`），旧回执会被挤掉。4.py 是**单 worker 串行**（`_cmd_worker_free=Event()`、`_cmd_pending_queue(maxsize=8)`、`POLL_INTERVAL=5.0`），实测可堵塞 4 分钟级。
5. runner 同 job 的 `relay_catcher.py` 2s 轮询 GET `result_queue.json`，命中即固化（绕开 await-result 晚 34s 启动的窗口）；未命中才由 await-result job 等最多 180s 兜底。catcher 默认 `CATCH_WAIT_SECONDS=260`。
6. `publish_receipt.py` 写 `receipts/<id>.json` + `receipts/latest.json`，回执强制 `schema_version=2`。元宝读 `latest.json`：`status=ok` 且 `exit_code=0`、`output` 非空即闭环。
7. 终态六态：`ok / error / timeout / expired / schema_error / dedup_skipped`。**`timeout` 不判 fail**；`unknown` 一律不重放。

【六、失败诊断顺序（只读，别乱改）】
先把 failure 分成三类，**不要混成「MI9 断 GitHub」**：
- `Append command to Gitee queue` 步骤 failure → **runner→Gitee PUT 不稳期**（单文件 sha 全局锁），串行重试即恢复；近 40 run 的 6 个 failure 全属此类
- `curl rc=35` / `Client hello 后 RST` → **`raw.githubusercontent.com` 域名级 RST**，改用 api.github.com + base64
- MI9 `18912/18913/1883/8083 全 111`、`adb devices` 空 → **MI9 整体停机/重启**，与 GitHub 无关

诊断文件（都用 GitHub Contents API 读）：
- `diagnostics/catcher.json`：`caught / samples / hit_at_sample / raw_written`
- `diagnostics/gitee-snapshot.json`：runner 只读抓 Gitee 两端、结果写回 GitHub 给元宝读；这是绕开本地策略挡 run 日志的远程排障通道
- `diagnostics/raw/<id>.json`：回执原始字段（归一化会丢 13 个原始字段）
- `dead_letter/<id>.json` + `dead_letter/index.json`：timeout 落死信但不判 fail；`dlq` 可用 `scripts/dlq_retry.py` 预览 / `--confirm` 重投
- `status=timeout` ≠ 没执行。可能是 MI9 慢消费或回执被 10 条裁剪挤掉；绝不当成"没执行"重放命令。

【七、回执加速与回落（新增，别关旧通道）】
`receipt_publisher.py` 是 MI9 侧**机会性**直写：域名白名单只 `api.github.com`，回执先落 `spool/receipts/<id>.json` 再 PUT，`delivered=true` 才标记完成且文件不删；RST/35/timeout 归一化为 `unknown` 保留 pending、409 刷新带抖动。
★ **catcher（260s）与 await-result（180s）两个 job 必须保留作为回落**，不许因为一次 200 就关掉。自检 11/11。

【八、防挂死三条纪律（曾因 `toybox nc --help` 等 stdin 卡死整条 relay）】
- 所有外部命令 `timeout N` 包裹；一律 `</dev/null`；末尾打 `END` 标记
- 拉黑四类挂起命令：`dumpsys media.audio_flinger`、`dumpsys window windows`、`uiautomator dump`、`tinymix`（`dumpsys window` 不带子命令在 LX04 可用）
- 单条命令输出受 4.py **4000 字符**上限截断；长输出先分段或在命令里 `head -c`
- 恢复挂死：精确 `/proc` 扫 pid → TERM（必要时 KILL），**不用 pkill**；再清 `cmd_queue` 滞留条目，最后发 `echo relay-alive` 轻探针确认

【九、红线】
不动 `4.py`、不动 APK、不改 boot、不 `force-stop com.xiaomi.micolauncher`（那是 LX04 桌面）、不写 `mic mute=true`、不用 `workflow_dispatch` 发正式任务、不恢复旧 `mirror-to-gitee.yml` 的 `git push --force gitee HEAD:master`（main 曾为空树，真触发会清空 Gitee）、不把实时切换塞进 Gitee 三字段队列、不引 AGPL/GPL/LGPL 进 capsule、**不用 `raw.githubusercontent.com` 取文件**。

【十、交互约定】
- 我说「执行：\<命令\>」→ bootstrap（若未做）→ send → wait → 一段话回报 `status / exit_code / output / 耗时`，不罗列章节、不汇报检索过程
- 若 wait 超时 → 按第六节只读诊断，先判「MI9 慢消费 / 回执被裁剪 / Gitee PUT 不稳 / 域名 RST」哪一类，再问我要不要 dlq 重投，不擅自重发
- 我说「查状态」→ 只读 `status + latest + catcher.json + gitee-snapshot.json` 汇总
- 我说「批量执行：A / B / C」→ 优先用 §4 的 shell 内并发；只有我说「启用批量链路」才动 workflow 与 relay
- 我说「分析 / 穷举 / 出方案」→ 先给结论与关键数字，再给依据与边界，未实测项标 `[推断]`，不把推断包装成事实

【四·补：批量链路已启用 + 第 5 步状态】
- workflow 已加 concurrency / outputs.ids / CATCH_IDS / RESULT_IDS；
  runner 用 gitee_relay_batch.py + relay_catcher_batch.py + await_result_batch.py；
  另有 batch-sweep.yml（workflow_dispatch 人工补抓）。
- 批量发车：batch_client.py send-batch --command "echo A" --command "echo B"
  批量等回执：batch_client.py wait-batch --ids <diagnostics/catcher.json 的 targets 逗号串>
- 正式单条任务仍优先 send（push 路径）；catcher 260s / await 180s 兜底不许关。
- MI9 已部署 scripts/receipt_publisher.py 与 scripts/receipt_bridge.py（自检 11/11、17/17），
  但**直写未启用**：需人在 ZeroTermux 终端手工放 ~/.config/yuanbao_relay/gh_token，
  绝不能经中继传 PAT（会明文落进 Gitee 队列文件）。见 relay_speed_pack/第5步推进_MI9回执直写落地报告.md。
