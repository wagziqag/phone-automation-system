# MI9「时不时连不上 GitHub」— 真机诊断与回落设计

## 结论（一句话）

**不是 MI9 连不上 GitHub，是按域名分流 + 间歇性整体停机叠加的错觉。**
`api.github.com` 与 `github.com` 全绿；只有 `raw.githubusercontent.com` 在 TLS
Client hello 后被 `Connection reset by peer`（SNI 级 RST，稳定不通，非抖动）。

## 真机证据（2026-12-21 03:46–03:48 UTC，两条只读探针）

| 目标 | 结果 | 耗时 |
|---|---|---|
| `api.github.com` ×3 | **200 / 200 / 200** | 0.32–0.78s |
| `github.com` ×3 | **200 / 200 / 200** | 0.86–1.62s |
| `gitee.com` | 200 | 0.32s |
| `raw.githubusercontent.com` ×2 | **rc=35** | 0.13–0.16s（快速失败）|

`curl -sv` 拿到决定性一行：
```
* TLSv1.3 (OUT), TLS handshake, Client hello (1):
* SSL Trust Anchors: CAfile .../termux/.../cert.pem
* Recv failure: Connection reset by peer
* OpenSSL SSL_connect: Connection reset by peer in connection to
  raw.githubusercontent.com:443
```
CA 正常、系统时间 `2026-12-21 03:46:49` 与 GitHub 一致（排除证书/时间漂移），
0.15s 内 RST（排除超时与网络抖动）→ **域名级出口策略重置**。
`getprop net.dns1/net.dns2` 全空、`mdnsd` 在跑、无代理；`getent`/`ip` 在 Termux 不存在。

## 「时不时」来自三件事被混在一起

1. **域名混淆**：历史所有 `curl rc=35` 都指向 raw.githubusercontent.com；
   装 Magisk 模块改用 `api.github.com` + base64 后全程 200。
2. **MI9 整体停机期**：历史 `18912/18913/1883/8083 全 111`、`adb devices` 空、
   服务停机，与「GitHub 连不上」被归成一类。
3. **Actions run failure ≠ MI9→GitHub**：近 40 个 run 有 6 个 failure，
   集中在 03:00–03:04 的 `Append command to Gitee queue`，那是 **runner→Gitee PUT 不稳**，
   与 MI9 到 GitHub 无关。

## 对上一轮方案 D1 的修正

上一轮把「MI9 直写 api.github.com」列为最大增量，**方向保留，但升级为机会性路径**：
- 该域名恰好是三个里最稳的（0.3s、3/3 200）→ 地基成立
- 但绝不能因一次 200 就关掉 catcher / await-result 两个 job
- 新增 `receipt_publisher.py`：域名白名单 + spool 落盘 + 失败保留 pending + 回落

## 落地规则

1. **域名白名单**：MI9 侧只允许 `api.github.com`；`raw.githubusercontent.com` 拉黑，
   取文件一律用 contents API 的 `content` 字段 base64 解码（已实证可用）
2. **先落盘再联网**：回执先写 `spool/receipts/<id>.json`，`delivered=true` 才标记完成，
   文件保留作审计（不删）
3. **失败不重放**：RST / rc=35 / timeout 归一化为 `unknown`，保留 pending 交给
   runner catcher 从 Gitee `result_queue.json` 回落；409 刷新 sha 最多 3 次带抖动
4. **双通道并存**：catcher（260s）+ await-result（180s）两 job 必须保留
5. **观测分流**：MI9 记录 `dns_ok / tls_rst / http_timeout / service_down` 四类，
   不再把「run failure」记成「MI9 断 GitHub」
6. 不改 4.py、不动 APK/boot、不写死密钥（token 从 env 读）

## 验收

`receipt_publisher.py --selftest` 11/11（含 RST 归一化为 unknown、409 刷新、
同 id 不重放、spool 保留）。上线判据：人为断网一次 → spool 有 pending、
catcher 仍能拿到同一条回执、元宝 `latest` 不丢。

## 边界

- 探针只覆盖 03:46–03:48 一个时间窗，不能证明 24h 稳定性；「间歇停机」是历史
  多轮观测的归纳，非本轮直读
- SNI 级 RST 的施加方（运营商 / 出口策略 / 设备防火墙）未定位，只能规避
- `receipt_publisher.py` 未部署到 MI9，只做离线自检
