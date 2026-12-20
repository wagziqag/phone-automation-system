# 连接补全：ack / TTL / 死信 / 签名

承接「详细分析这套连接」的 P0-P2 改造优先级。**目标是补齐可靠性四件套，
且不破坏 2026-12-20 已实测跑通的闭环。**

## 唯一不可破的约束

> Gitee `cmd_queue.json` 的条目只能是 `cmd_id` / `command` / `_ts` 三字段。
> 实测：多写 `cwd`/`env`/`timeout`/`output_format`/`schema_version`/`sig`
> 的条目会被 4.py **静默滞留**，不报错、不回执、永不执行。

所以版本、TTL、签名一律不进队列条目，放在：
- GitHub `commands/*.json`（发车侧，relay 验签）
- Gitee `receipts/<cmd_id>.json`（单文件回执，MI9 补丁写）
- GitHub `receipts/` 与 `dead_letter/`（回程侧）

## 四件套落点

| 缺口 | 补全件 | 效果 |
|---|---|---|
| ack | `mi9/4py_patch.py` 写单文件回执 + `await_result.py` 优先读 | 绕开 `result_queue.json` 只留 10 条被裁剪 |
| TTL | `relay_contract.is_expired` + 补丁 `check_item` | 老命令回 `expired`，不再永久躺着 |
| 死信 | `publish_receipt.py` 写 `dead_letter/<id>.json` + `yuanbao_client.py dlq` | 超时可事后排查/重投；`schema_error`/`dedup_skipped` 有负回执 |
| 签名 | HMAC-SHA256，可选 `RELAY_HMAC_KEY` | 发车与回执双向防篡改；不配则放行，兼容现网 |

附带：`diagnostics/gitee-snapshot.json` 收紧为**只落标识与长度**，
不再把 `stdout`/`command` 内容同步进公开仓库；新增 `contract` 体检段。

## 状态机（从 2 态扩到 6 态）

`ok` / `error` / `timeout` / `expired` / `schema_error` / `dedup_skipped`

`await_result.py` 输出 `status`/`reason`/`schema_version`，
`publish_receipt.py` 不再用「output 是否为空」猜状态。

## 文件清单

```
scripts/relay_contract.py      单一契约真源（版本/TTL/状态/签名/归一化）
scripts/gitee_relay.py         + 发车闸门 + 条目构造自检
scripts/await_result.py        + 单文件优先 + 验签 + 状态细分
scripts/publish_receipt.py     + 状态细分 + 死信留档
scripts/yuanbao_client.py      + schema/签名 + dlq 子命令
scripts/diag_gitee.py          + 脱敏收紧 + contract 体检
scripts/probe_mi9_github.py    P1「砍一跳」可行性探测（可选，未实测）
mi9/4py_patch.py              MI9 侧独立补丁（不改 4.py 本体）
mi9/INSTALL.md                三处粘贴点与验收步骤
```

## 渐进启用顺序

1. **本包已推**：GitHub 侧全部生效，且保留 `result_queue.json` 回落路径
2. **装 MI9 补丁**：按 `mi9/INSTALL.md` 贴三处 → `contract.single_file_receipt_present=true`
3. **（可选）启用签名**：配 `RELAY_HMAC_KEY` 到 Actions secrets + MI9 环境
4. **（可选）砍一跳**：MI9 上跑 `probe_mi9_github.py`，可达则评估直写 GitHub receipts

## 仍未解决（诚实边界）

- **4.py 领走后崩溃 = 命令人间蒸发**：没有 visibility timeout / 重投队列
- **严格 exactly-once 仍做不到**：双去重（cmd_id + cmd_hash）只能尽力
- **单文件队列仍靠 sha 抢锁**：并发发车会 409 互刷
- **命令通道无来源鉴权**：签名只保护发车与回执，队列条目本身仍「认格式不认人」

要彻底解决这四条，需要 4.py 支持 ack 后再删条目、队列改一命令一文件，
属于下一轮重构，不是本次补全范围。
