# capsule 四合一体征 · 真机验证报告 v34

（接 `state/CHECKPOINT.json` = `ckpt_20261225_125x_v33`，step=10 / offset=36）

> **证据分层**：[盖章] 本轮真机回执；[v33 用户盖章] 用户采样证据；[台账] 既有；[已翻案]/[限定]；[并发/他源]；[待核]。
> **通道**：A 不可用（gitee 403、catcher target `29a64a16e5a3` 绑并发 id）→ 记 `channel_fallback` → B 通道本会话已由 `3cee2a47c4aa` 测通 → 发 **4 批全新标记只读探针**（C1 `yuanbao-8ae0a802`、C2 `yuanbao-4accb4f3`、C3 `yuanbao-ba8c04f5`、C4 `yuanbao-e63de875`）。
> **回执落地**：`receipts/a49ddbd51557.json`（C2，`ok exit=0` at `04:58:25Z`）、`receipts/3952c1c3f54f.json`（C4，`ok exit=0` at `05:03:51Z`）；C1/C3 run success 但按标记扫 receipts 全量无回执 → v23 catcher-target 盲区 → 标 **已执行、输出待核**，**未重放、未编造新数字**。
> **本轮全只读**：未改配置/源码/APK/进程/自启/路由/端口，未编译装机，未触发任何 `/play` 出声。

---

## 0 结论先行

**四合一定性成立，但「MI9 不装插件、不改 APK 就能让 haru 活起来」要加一句关键限定：控制总线只绑 LX04 本机 `127.0.0.1`，MI9 直连 18917 全部 ConnectionRefused；真正的数据方向是「LX04 主动拉 MI9 产物 + 主动上报事件」，不是 MI9 推 18917。**

第二个硬发现：**四层 HTTP 面当前塌了两层**（18911 / 18916 = 111），18912 / 18917 在。这正是 v33 更正 3「进程被终止后不自愈」在 HTTP 面的投影 → **v33【4】GuardService 的 pcm 停更检测应扩展成「四层 HTTP/JSON 面存活检测」**，否则修了 VoiceService 仍可能没播放面。

---

## 1 四层逐一体征（本轮盖章）

### ① 身体（渲染 / 上屏）
| 项 | 实测 | 判定 |
|---|---|---|
| `haru.html` 8335B / `haru_core.js` 43316B | [台账 v29 盖章]，本轮 C1 输出待核 | ✅ 资产在 `/sdcard/.../files/` |
| `18911` `/play` 入口 | **C4: PORT 18911 = 111（closed）** | 🔴 **当前塌了**，播放面上屏不可用 |
| `18916` 胶囊 `/health` | **C4: PORT 18916 = 111** | 🔴 当前塌了 |
| `l2d.on` / `l2d.mouth` | C1 输出待核，台账记 `0 / 0.0` | [待核] |
| `www/` vs `/sdcard/.../files/` | **C2: `diff -rq` = 48 行差异**；`BAK=0` | 🔴 双目录不同步实证；v24 曾见 10 个 `.bak_*`，现为 0 → 已被清理，属瞬时值 |

→ 「把渲染/上屏做成 HTTP/JSON 面」架构成立（端点齐备），但**当前实然态只剩半副身体**。

### ② 采集器
| 项 | 实测 | 判定 |
|---|---|---|
| `18912` sayd `/stat` | **C4: PORT 18912 = 0（open）** | ✅ 在 |
| `18990` kwsd2 | **C4: 111** | ✅ 与「kwsd2 停用、别复活」一致 |
| `hb.json` / `seg_*.pcm` / `quiet` | C1/C3 输出待核 | [待核]；v33 用户盖章 `quiet=2666` 一直在采样 |
| Mux 路由 | C1 输出待核；台账 `OPEN/OPEN/Digital MIC` + 两 Data Gen Switch=Off | [待核] 本轮未刷新 |
| 声道 | [v33 用户盖章] 播 ack.wav `even 814 / odd 3788` → **奇位主麦，`asrd.py` 取奇位正确，禁止修改** | ✅ 不属修复项 |

→ 采集器**功能面正常**（v33 已钉死），问题不在采集而在保活。

### ③ 本地控制总线（HTTP/JSON 面）★ 本轮最大增量
| 探测方 | 结果 |
|---|---|
| **LX04 本机** `127.0.0.1:18917` | **C4: PORT 18917 = 0（open）** → CtlServer 活着 |
| **MI9 跨机** `192.168.43.103:18917` `/health` `/dev` `/params` `/world` | **C2: 四个全 `ConnectionRefusedError`** |

**这不是 18917 挂了，是绑定面不同**：C2 与 C4 同一时刻窗口内，本机 open、跨机 refused → **18917 只监听 `127.0.0.1`**（与地址铁律「服务端 bind 才用 `0.0.0.0`；本机调用写 `127.0.0.1`」完全一致）。

**★ 限定登记**：「MI9 不装插件、不改 APK 就能让 haru 活起来」成立的是**架构前提**（不需要 Termux:GUI / `com.termux.window`，v29 已盖章两个插件都不存在；不需要改 APK），**不是"MI9 直推 18917"**。真实链路是：
```
MI9 产出 world.json / evo.json / ReactionPlan / 模型资源（永久存储）
   ↑ LX04 侧 http.client 主动拉（禁 urllib，v4 盖章挂死）
LX04 worldPoll 2000ms 消费 → 18917/world → 页面只渲染
LX04 通过 /dev 单源上报事件（kind=cam|motion|tap|bye|hotload|scale）
```
即 **pull 消费 + LX04 发起的上报**，MI9 侧若要"实时推送"必须落在**已有的中间面**（`world.json` 文件 / Gitee 三字段队列之外的 `res/out.json` / MQTT 1883），**不能**往 18917 直发。这与 v20/v21「单向发布 + 回读 sha」、v28「不把实时切换塞 Gitee 三字段队列」红线同向。

### ④ 世界状态消费端
| 项 | 实测 | 判定 |
|---|---|---|
| `18917/world` `/dev` 路由 | 台账盖章；C2 跨机 refused（绑定面），本机可达 | ✅ 路由在 |
| `world.json` / `evo.json` / `learn.json` / `interact.json` | C1 输出待核；台账 `learn on=false / n=235 / byZone{body:141,hand:32,head:62}` | [待核] 本轮未刷新大小 |
| `sceneBias` / `evo gen` | 台账「持续递增、活计数器不写死」 | ✅ 口径保留 |
| MI9 侧 `18901` / `18914` / `18200` | **C2: 全 OPEN** | ✅ 大脑/ASR/本地模型在 |
| MI9 侧 `18915` ttsd2 edge | **C2: OPEN** | ✅ **第一批【1】的 18915 现已可用**（谁起的 [待核]，可能是并发会话或自启恢复） |
| MI9 侧 `18918` sherpa VITS | **C2: CLOSED** | ✅ 与 v33「兜底换系统 TTS 而非 sherpa、18918 保持不启用」一致 |

---

## 2 与 v33 第一批五项的对账

| 项 | v33 计划 | 本轮实然 | 影响 |
|---|---|---|---|
| 【1】起 `ttsd2.py` 复用 18915 | 等点头执行 | **C2: 18915 已 OPEN** | 该端口已可用，**不要重复起第二个实例**（防 sayd 双实例老坑）；若自启未登记仍需补幂等项 |
| 【4】GuardService 加 pcm 停更检测 | 只判 `quiet`+`seq`+`hb.ts` | **18911/18916 = 111** | ⚠️ **应扩展成「四层 HTTP/JSON 面存活检测」**：端口 18911/18912/18916/18917 + `hb.ts` + `seq` + `quiet` 组合，否则 VoiceService 回来了仍没播放面 |
| 【2】`auto` 800ms 硬预算 | 等点头 | 未动 | 保留 |
| 【3】播放期静音 `wake_asr` | 等点头 | 未动 | 18911 closed 时静音门无播放可触发，仍属必要预防 |
| 【5】修 `lxwatch2` `/sdcard` 日志路径 | 等点头 | `lxwatch2.py` 3054B / 12-24 14:07 在；`lx04_guard.py` 4505B / 12-19 在 | 文件在，路径 bug 未复核（C1/C3 输出待核） |

**boot 轨盖章**（C2）：`00-rootboot.sh` / `60-lx-voice.sh` / `70-lx-mqtt.sh` / `70-lx-mqtt.sh.bak_broker_20261220` —— 与台账 4 项完全一致。这恰好说明**自启文件齐备但进程面仍塌**，再次印证 v33 更正 3：问题在「进程被终止后不自愈」，不在「没写开机脚本」。

---

## 3 端口矩阵（零新端口，响应既定纪律）

| 侧 | 端口 | C2 / C4 实测 | 角色 |
|---|---|---|---|
| LX04 | `18911` | **111** | 播放/上屏面（塌） |
| LX04 | `18912` | **0** | sayd `/stat·/stop·/say`（在） |
| LX04 | `18916` | **111** | 胶囊 /health（塌） |
| LX04 | `18917` | **本机 0 / 跨机 refused** | CtlServer 本地总线（在，绑 127.0.0.1） |
| LX04 | `18990` | **111** | kwsd2 停用（符合预期） |
| MI9 | `18915` | **OPEN** | ttsd2 edge（第一批【1】目标态） |
| MI9 | `18918` | **CLOSED** | sherpa 不启用（符合 v33 结论） |
| MI9 | `18901` / `18914` / `18200` | **OPEN** | 网关 / ASR / 0.6B |

**本轮零新端口**：未启 18919 影子 HTTP、未启 GUI/Float 新 IPC、未新建看护口。所有探测走既有 `http.client` / `socket.connect_ex` / `adb shell`，纯 ASCII、`timeout` + `END` 标记。

---

## 4 验收口径（四合一是否"活起来"）

只读、可粘贴、新标记、不重放：
```
# 本机四层存活
adb -s 192.168.43.103:5555 shell "echo <b64:connect_ex 18911/18912/18916/18917> | base64 -d | /data/data/com.termux/files/usr/bin/python3"
# 跨机绑定面（应 ConnectionRefused，属设计非故障）
python3 -c "import socket;s=socket.socket();s.settimeout(1);print(s.connect_ex(('192.168.43.103',18917)))"
# 世界消费与保活
adb -s 192.168.43.103:5555 shell "cat /sdcard/Android/data/com.lx04.capsule/files/pcm/hb.json; tail -5 /sdcard/LX04/watch.log; tail -5 /sdcard/LX04/wawake.log"
```
判据：四层端口态逐项可读；`hb.ts` 推进 + `quiet` 累加 + `seq` 递增；`/dev seq` 递增（**每进程计数器，重启归零不作绝对值**）；`worldPoll 2000ms` 消费；`say-ms` 首字达标；**清单绿灯 ≠ 画面绿灯**。

---

## 5 台账登记

1. **四合一定性** [本轮盖章]：身体/采集器/本地控制总线/世界状态消费端四层端点齐备，**架构成立**。
2. **★ 限定**：`18917` 仅绑 `127.0.0.1`，MI9 直连 refused → "MI9 不装插件不改 APK 让 haru 活起来"= **pull 消费 + LX04 主动上报**，非 MI9 直推。
3. **★ 当前实然态**：`18911`/`18916` = 111，四层塌两层 → v33【4】扩展为**四层 HTTP/JSON 面存活检测**，与 `quiet+seq+hb.ts` 组合判据并列。
4. `18915` 已 OPEN（防重复起实例）；`18918` CLOSED 符合 v33；`18901/18914/18200` OPEN。
5. 双目录 `diff -rq` 48 行差异、`BAK=0`（v24 曾 10 个 → 已清理，瞬时值）；boot 4 项一致。
6. `18990=111` 与「kwsd2 停用别复活」一致；不复用 `19050`。

---

## 6 红线与如实说明

不动 `4.py`/boot 层/Magisk 本体；不 force-stop 桌面与系统 App；不用 `workflow_dispatch`/raw 域名；不把实时切换塞 Gitee 三字段队列；不双发 A/B 同一 `cmd_id`；sensitive 只走 trusted、全灭 503 不降匿名；明文 TOKEN 不入库；**B1 前不动增益/阈值/模型/`LX_VAD_TAIL`**；**不改 `asrd.py` 选道**（v33 更正 1）；不新增 LX04 常驻进程/窗口/框架/端口；`timeout ≠ 没执行`、unknown 不重放。

本轮**4 批真机只读探针、2 批完整回执**：`a49ddbd51557`(C2) / `3952c1c3f54f`(C4)，均 `ok exit=0`；C1/C3 run success 无标记回执（catcher-target 盲区）→ 标执行、输出待核，**未重放**。C1/C3 覆盖的 `hb.json`/`seg`/Mux/世界文件大小/`l2d.*`/`lxwatch2` 日志路径**未取到，不臆造**；`18915` 由谁拉起 [待核]。`user_doc` 全批「资源解析服务请求失败」仍是整条解析通道不可用，不作证据。

---

**收口**：这轮把"四合一"从架构描述变成了**可逐端口验的体征表**，并给出两处会改变落地动作的结论——**MI9 不能直推 18917（只绑本机）**，以及**保活检测要覆盖四层 HTTP 面而非只盯 pcm**。v33 第一批【1】的 18915 已 OPEN，别重复起；【4】的范围应扩大后再点头执行。
