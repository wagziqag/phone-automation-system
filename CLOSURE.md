# 元宝 ⇄ GitHub 中转 ⇄ Gitee 中转 ⇄ MI9 完整闭环

```
元宝 ──PUT commands/*.json──▶ GitHub ──relay workflow──▶ Gitee cmd_queue.json
                                                              │ 5s 轮询
                                                              ▼
                                                       MI9 4.py v38 执行
                                                              │ PUT
元宝 ◀──GET receipts/latest.json── GitHub ◀──publish_receipt── Gitee result_queue.json
```

## 六个环节各自的实现

| # | 环节 | 实现 | 状态 |
|---|---|---|---|
| 1 | 元宝 → GitHub | `scripts/yuanbao_client.py send`（Contents API 写 `commands/*.json`） | ✅ 已落地 |
| 2 | GitHub → Gitee | `scripts/gitee_relay.py`（带 sha、409 刷新、uuid 幂等） | ✅ 已落地 |
| 3 | Gitee → MI9 | 4.py v38 `API_BASE` + `POLL_INTERVAL=5.0` | ✅ 你已跑通 |
| 4 | MI9 → Gitee | 4.py 写 `result_queue.json`（云端留 10 条 / 本地 80 条） | ✅ 你已跑通 |
| 5 | Gitee → GitHub | `await_result.py` 命中 id → `publish_receipt.py` 写 `receipts/` | ✅ 已落地 |
| 6 | GitHub → 元宝 | `yuanbao_client.py latest` / `wait --id` | ✅ 已落地 |

## 唯一剩余动作
GitHub 网页配两个 Actions secrets：`GITEE_USER` / `GITEE_TOKEN`。
缺它们时所有 workflow 都是 `skip + exit 0`，链路空转 success 但不写 Gitee。

## 元宝侧命令
```bash
export GITHUB_TOKEN=<LX04 或同等 Contents 写权限 token>
python3 scripts/yuanbao_client.py send --command "echo closed-loop-ok"
python3 scripts/yuanbao_client.py status
python3 scripts/yuanbao_client.py latest
python3 scripts/yuanbao_client.py wait --id <relay id> --timeout 180
```

## 安全边界
- 全程无 `git push --force`；只改 `cmd_queue.json` 与 `receipts/` 两类文件
- 缺 secret / 缺回执一律 exit 0 + 日志说明，不误报失败
- 写 GitHub 用 `permissions: contents: write` 的 `github.token`，不复用 PAT
- relay 的 push 只监听 `commands/*.json`，publish 写 `receipts/` 不会回环触发
