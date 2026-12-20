# 不修改 4.py 的 GitHub 侧兼容方案

## 定性

MI9 保持 **4.py v48.1 原版**（不装内联补丁、不装外挂模块、不重启替换）。
裁剪问题全部在 GitHub runner 侧消化：把「等回执」从
`relay 完成 → 另起 await-result job` 前移为 **投递瞬间同 job 高频捕获**。

## 原版 4.py 的真实行为（实测）

```
append_result → 本地 result_queue_local.json (留 20 条)
    → _backup_queue → _backup_worker_loop
    → Gitee result_queue.json 合并后裁到 10 条
```
没有单文件回执、没有 ack-before-delete、没有 TTL。
云端 10 条 + 本地 20 条 ≈ 20 条命令的窗口（实测 15-25s/条 ≈ 5-8 分钟）。

旧架构两个叠加缺陷：
1. `await-result` 是**另一个 job**，relay 完成后才启动（实测差 34s）
2. 轮询间隔 5s，且只认 Gitee 当前快照

窗口边界上目标回执已被后续命令挤掉 → `timeout` 死信。
实证：`dead_letter/2bfb0735103f.json`，run `50596412099` 全绿但回执丢失。

## 兼容层做了什么

| 项 | 旧 | 新 |
|---|---|---|
| 起捕时机 | relay job 结束后 + 34s | **同 job，投递后 0s** |
| 轮询间隔 | 5s | **2s** |
| 命中后落点 | GITHUB_OUTPUT → publish step | **直接写 GitHub `receipts/`** |
| 裁剪影响 | 命中不了就永久丢 | **固化后与 Gitee 解耦** |
| 兜底 | 无 | `await-result` 仅在 catcher 未命中时跑 |

`scripts/relay_catcher.py`：
- 只读 GET Gitee `result_queue.json`（**全程不写 Gitee**）
- 按 `cmd_id`/`id`/`attempt_id` 匹配 `RELAY_ID`
- `relay_contract.normalize_receipt` 把 4.py 方言 `rc`/`stdout` 翻成元宝侧收据
- 命中即写 `receipts/<id>.json` + `receipts/latest.json`（`github.token`，已有 `contents: write`）
- 落 `diagnostics/catcher.json` 记录采样数/命中序号/耗时，便于调窗口
- 超时 `caught=false`，**不写 receipts、不判 fail**，交 `await-result` 兜底

## 没碰的东西

- 4.py / MI9 / ZeroTermux / 重启流程
- Gitee `cmd_queue.json` 条目（三字段铁律）
- Gitee `result_queue.json`（只读）
- 现有 secrets 与权限，无新增配置
- `relay_contract.py` / `gitee_relay.py` / `diag_gitee.py` 逻辑

顺带修掉两处**过时文案**（不是功能缺陷）：
- 死信 hint 原写「装 `mi9/4py_patch.py` 写单文件回执后重投」——那是被真实源码推翻的外挂方案
- await 超时提示补上 catcher 已先行捕获的说明

## 编排

```
relay job:
  probe → append → catch(260s / 2s) ──命中──▶ GitHub receipts/  ✅ 结束
                          └──未命中──▶ await-result job (180s 兜底) → publish
```

`relay.outputs.caught` 控制 `await-result` 的 `if`，避免重复 publish 抢 `latest.json`。

## 验收

`tests/test_compat.py` **34/34 通过**，模拟原版 4.py 的 10 条裁剪窗口：
- 目标回执 0.30s 出现、0.90s 被 10 条新回执挤掉
- catcher 第 13 次采样命中，固化到 GitHub
- 推进时钟后 Gitee 已无目标 id，GitHub `latest.json` 仍完整
- 负例：4.py 离线 → `caught=false`、不写 receipts、交兜底
- 4.py 方言归一化、无 sig 验签放行、workflow 编排正确性

## 仍存在的边界（诚实说明）

- **4.py 领走后崩溃 = 命令人间蒸发**：原版没有 ack-before-delete，
  GitHub 侧只能"看到回执就固化"，看不到就是看不到，救不回
- **严格 exactly-once**：仍靠 `cmd_id` + `cmd_hash` 双去重尽力
- **单文件队列 sha 抢锁**：并发发车会 409 互刷
- **队列条目认格式不认人**：签名只保护发车与回执两跳

前一条要彻底解决必须动 4.py（内联补丁已备好但本方案不启用）；
本兼容层的价值是**在不碰手机的前提下，把"回执被裁剪"这个最高频故障消掉**。
