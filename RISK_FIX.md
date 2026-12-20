# 风险与缺口修复（第二轮）

承接 `MI9_capsule项目分析.md` 第五节风险表。原则：**不改 4.py、不动 MI9 运行态、不破坏现有闭环**。

## 已修（GitHub 侧，推线上）

### 1. 回执原始字段全丢 → `diagnostics/raw/<id>.json`
`normalize_receipt` 只输出 10 个字段，MI9 原始回执的 `elapsed_ms` / `fence_seen` /
`cmd_sha256` / `cmd_head` / `via` / `method` / `attempt_id` 过去全部丢弃，排障只能靠猜。
catcher 命中时现在额外**原样固化**一份 raw，路径不在 `commands/` 下，不触发 push 回环；
`diagnostics/catcher.json` 增加 `raw_written` 便于核对。

### 2. 死信没有命令原文 → 可重投
旧 `dead_letter/<id>.json` 只有归一化收据，timeout 之后无法重投。
修复：
- workflow 把 `needs.relay.outputs.command` 注入 publish 的 `RESULT_COMMAND`
- publish 写死信时带 `command` + 可直接复制的 `retry` 命令
- 新增 `dead_letter/index.json` 索引（`last_id` / `updated_at`）

### 3. 死信无法重投 → `scripts/dlq_retry.py`
```bash
python3 scripts/dlq_retry.py --list                    # 列死信 + 命令原文
python3 scripts/dlq_retry.py --id <id>                 # 预览（不写）
python3 scripts/dlq_retry.py --id <id> --confirm       # 真重投
```
生成 `commands/retry-<8>.json` → push 触发 relay → **新 cmd_id**（不复用旧 id，避开 4.py
`cmd_hash` 去重），带 `retry_of` 溯源。默认预览是刻意的人审闸门，避免误重跑危险命令。

### 4. 不改 4.py 的输出上限：诚实边界
4.py 的 `clean_output` 在 **MI9 侧**就把 stdout 截到 4000，`output_b64` 也只是这 4000 的完整版。
GitHub 侧 recover 不回来。规避方式：探测命令单条输出控在 3500 内、分段读文件。
本轮 D2 回执 `len=4000`、末尾 `END D2` 标记被吃掉，就是这条的实证。

## MI9 侧（脚本交付，人审后执行，本轮不落盘不启动）

| 脚本 | 作用 |
|---|---|
| `mi9/voice_health.sh` | 按 `capsule-voice-loop.md` 全量 `/health` 探活 6 端口，只输出判定不启动任何服务 |
| `mi9/voice_srv_start.sh` | 拉起 18912 的**模板**（需按 D3 实测路径填 `SRV`/启动参数后才可用） |
| `mi9/capsule_git_init.sh` | `~/capsule` 建 git，排除 APK/日志/shots 大文件，只纳管源码与 skills |

**不自动执行**的原因：`~/capsule` 当前 no-git 且 12/20 16:55 仍在改，贸然 `git init` +
首次提交会冻结一堆构建碎片；18912 拉起需要先确认 `voice_srv.py` 真实路径与参数。

## 验收

`tests/test_risk_fix.py` **34/34**：原始 13 字段保留、死信补 command+index、
重投默认不写 / `--confirm` 才写 / 旧死信降级返回 2、workflow 注入与 catch 编排不变。

## 仍未解决（不动 4.py 就救不回）

- 领走后崩溃 = 命令人间蒸发（原版无 ack-before-delete）
- 严格 exactly-once、单文件队列 sha 抢锁、队列条目认格式不认人
- 4000 字符输出上限（截断发生在 MI9 侧）
