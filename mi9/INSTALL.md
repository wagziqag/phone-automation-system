# MI9 / ZeroTermux 侧补全补丁安装（4.py v38 不动本体）

## 0. 为什么这样贴

4.py v38 是单文件自包含，文档末尾被截断，**内部函数名未知**。
所以补丁做成独立模块 `4py_patch.py`，只在三处调用，不改 4.py 的解析、
去重、执行、菜单逻辑。装完不影响已经跑通的主链。

## 1. 放文件与环境变量

```bash
cd ~/phone-automation-system
# 把 4py_patch.py 放到与 4.py 同目录
export GITEE_TOKEN=<与 GitHub Actions secret 同一把>
export RELAY_TTL_SECONDS=1800          # 可选，默认 1800
export RELAY_HMAC_KEY=<可选，配了才启用签名；留空 = 兼容现网>
python3 4py_patch.py                   # 本地自测，不联网
```

`RELAY_HMAC_KEY` 若启用，**必须同时**加到 GitHub 仓库的 Actions secrets，
否则 runner 侧验签关闭而 MI9 侧签名开启，仍能通（验签是单向可选的），
但反过来会拒绝。建议先空跑一周再启用。

## 2. 三处粘贴点

### 粘贴点 1 · 消费前检查
在 4.py 「取到队列条目 `item`、准备执行命令之前」插入：

```python
from 4py_patch import check_item, emit_negative
ok_go, st, why = check_item(item)
if not ok_go:
    emit_negative(item.get("cmd_id", ""), st, why)
    # 然后走你原来"从队列移除该条 / 跳过"的分支，不要执行
    ...
```

> 这一步把「多余字段静默滞留」变成 `schema_error` 回执，
> 把「老命令永远躺着」变成 `expired` 回执。

### 粘贴点 2 · 执行完成后
在写 `result_queue.json` 的那段**旁边**追加（原有写入保留，向后兼容）：

```python
from 4py_patch import emit
emit(cmd_id, rc=rc, stdout=stdout, stderr=stderr)
```

变量名按你 4.py 里的实际返回名替换；`rc` 允许是 int/str。

### 粘贴点 3 · 去重跳过时（可选但推荐）
在 `DedupConfig` 判定为重复、准备跳过的分支里：

```python
emit_negative(cmd_id, "dedup_skipped", "cmd_hash hit")
```

这样元宝侧能看到"被去重吞了"，而不是等 300s 超时。

## 3. 验收

```bash
# 手机侧
tail -30 ~/poller.log | grep -i 'mi9 receipt'

# 元宝侧（或任意能访问 api.github.com 的地方）
python3 scripts/diag_gitee.py   # 由 Diagnose Gitee Queues workflow 跑
cat diagnostics/gitee-snapshot.json | jq '.contract'
```

`contract.single_file_receipt_present = true` 即 ack 通道打通。
之后 `await_result.py` 会优先读 `receipts/<cmd_id>.json`，
**10 条裁剪不再导致 timeout**。

## 4. 回滚

删掉三处调用即可，4.py 与 Gitee 队列格式完全不变；
`receipts/` 单文件是纯增量，删了也只是退回旧列表回执路径。
