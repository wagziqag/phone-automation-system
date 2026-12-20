# MI9 / ZeroTermux 侧补全安装（真实 4.py v48.1 内联版）

> **旧方案作废**：`4py_patch.py`（独立模块 + 三处粘贴）是没看到真实源码时的兜底。
> 真实 4.py 末尾 `_arb_hook_install()` 会在 import 时把 `dispatch_command` /
> `append_result` / `api_put_file` / `heartbeat_report` 猴子替换成 `_arb_*` 包装版，
> 并起 `_arb_compact_loop`（120s 清一次队列）。外挂模块不在 globals 里，会被绕过。
> **本版直接内联进 4.py 函数体，arb 包装照样调用到补丁逻辑。**

## 1. 一键替换

```bash
cd ~/phone-automation-system
cp 4.py 4.py.v48.1.bak                 # 可回滚
cp 4_patched.py 4.py
python3 -m py_compile 4.py             # 语法自检
# 用你原来的方式重启（不要 pkill，用 manage_restart.py / 进程组管理）
```

`4_patched.py` = 原 3442 行 + 127 行补全，共 3569 行。
逐行差异见 `4_v48.1_completion.diff`（190 行 unified diff），**先 review 再替换**。

## 2. 八处改了什么

| # | 位置 | 改动 |
|---|---|---|
| 1 | `RESULT_PATH` 后 | 新增 `RECEIPT_DIR`/`RECEIPT_TTL_SECONDS`/`RELAY_HMAC_KEY`/`_receipt_queue`/`_relay_acked` |
| 2 | `append_result` 前 | 新增 `_relay_sign` + `build_receipt`（与 GitHub `relay_contract.py` 同构） |
| 3 | `append_result` 内 | 本地写成功后投递 `_receipt_queue`，并重置该 cid 重试计数 |
| 4 | `_backup_worker_loop` 前 | 新增 `_receipt_worker_loop`：写单文件回执、成功后 `_relay_acked.add(cid)`、失败限 3 次重试 |
| 5 | `run_poller` | 启动 receipt worker，日志打印 TTL / HMAC / schema |
| 6 | `main_poll_loop` pending 过滤 | TTL 判定（`_ts` 超 1800s → `expired` 负回执）、未 ack 条目可见化、**无 `_ts` 旧条目放行** |
| 7 | `process_command` 删队列 | **ack-before-delete**：未 ack 不删队列 |
| 8 | `_arb_compact` | 同样以 `_relay_acked` 为前置，`processed` 不再单独触发清理 |

## 3. 可选环境变量

```bash
export RELAY_TTL_SECONDS=1800        # 默认 1800，命令过期阈值
export RELAY_HMAC_KEY='<与 GitHub Actions secret 同名同值>'
export GITEE_TOKEN=<原值>            # 不变
```

`RELAY_HMAC_KEY` 留空 = 签名关闭，与 GitHub 侧 `relay_contract.verify` 的"无密钥放行"对齐，
**可以先替换、后启用签名**，不需要两边同时改。

## 4. 验收

```bash
# 手机侧
tail -50 ~/phone-automation-system/poller.log | grep -E '单文件回执|未 ack|过期跳过|relay completion'

# 元宝侧
python3 scripts/yuanbao_client.py send --command "echo INLINE_OK"
python3 scripts/yuanbao_client.py latest
python3 scripts/yuanbao_client.py dlq
```

Gitee 仓库出现 `receipts/<cmd_id>.json` 即 ack 通道打通。
`diagnostics/gitee-snapshot.json` 的 `contract.single_file_receipt_present` 应为 true。

## 5. 回滚

```bash
cp 4.py.v48.1.bak 4.py
```
单文件回执是纯增量，删掉 `receipts/` 目录也只是退回旧 `result_queue.json` 路径；
GitHub 侧 `await_result.py v2` 保留列表回落，不会回归。

## 6. 补丁可复现

```bash
python3 patch_4py.py --check                        # 只校验 8 处锚点
python3 patch_4py.py --src 4.py.v48.1.bak --out 4_patched.py --diff 4_v48.1_completion.diff
python3 test_inline_patch.py                        # 29 项，真 arb hook + 真 subprocess
```
