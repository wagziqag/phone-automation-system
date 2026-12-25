# LX04 端 ZeroTermux 真机探测与分析报告 v29

观测时刻：**2026-12-25 11:10:51 CST**（回执 `received_at=2026-12-25T03:10:51Z`）
唯一权威回执：**`receipts/1ffc108b4eb0.json` `status=ok exit_code=0`**
通道：ENTRY v2 → A 不可用 → 记 `channel_fallback` → 先测 B（`8d13bf48eec7` ok）→ 才发业务探针。
本轮**全只读**，未装插件、未改配置/进程/路由、未编译、未重放。

---

## 0 结论先行（两处翻案）

**★ 翻案一：LX04 上既没有 Termux:GUI，也没有 Termux:Float，也没有 ZeroTermux fork 包名。**
`pm list packages` 结果只有 4 个 Termux 系包：`com.termux` / `com.termux.api` / `com.termux.boot` / `com.termux.tasker`。
→ **v26（Float 复刻）与 v28（R10 GUI 渲染宿主）的"插件已装"前提不成立**；两方案从"零装机直接用"降级为"需先装插件"的需人审项。

**★ 翻案二：所谓 LX04 的 ZeroTermux，实然是原版 `com.termux` v0.118.3.64（debug 构建面）。**
`versionCode=118 / minSdk=23 / targetSdk=28 / DEBUGGABLE`，签名 `PackageSignatures{33019de [8aac902]}`。

**最实用的一句**：**v26 的纯 Python shim（`ztfloat_capsule_shim.py`）反而成了唯一无需装插件就能落地的路线**；v28 的"免编译"仍成立（不改 APK 源码），但"免装机"不再成立。

---

## 1 通道实走记录（可复核）

| 步 | 证据 | 结果 |
|---|---|---|
| A 判定 | 沙盒→gitee.com `403`；`diagnostics/catcher.json` `target_id=106668527ab0`（他人/前批），`caught=true`；`gitee-snapshot.json` 停在 `2026-12-21T12:02:39Z` | A 不可用，记 `channel_fallback` |
| B 通道自检 | `api.github.com` 200；workflows 5 个 active；`python3 yuanbao_client.py status` 正常 | B 可读 |
| ★ 先测 B 通道本身 | `send "timeout 10 echo YB_ZT_CHAN_END </dev/null"` → `receipts/8d13bf48eec7.json` `ok exit=0` at `03:07:46Z` | 通道通，才准发业务命令 |
| 业务探针 | `commands/yuanbao-a4e21010.json`（base64 文件传参，避内嵌双引号吞段）→ `receipts/1ffc108b4eb0.json` `ok exit=0` at `03:10:51Z` | **本报告唯一权威输出** |
| 补充批 2 | `commands/yuanbao-765353a4.json`，run success，扫 receipts 全量无 `YB_ZT2_END` | **已执行、输出待核**（不重放） |
| 补充批 3（新标记） | `commands/yuanbao-b4337d0f.json`，run success，扫 receipts 全量无 `YB_ZT3_END` | **已执行、输出待核**（不重放） |

`latest.json` 被并发回执连续覆盖：`106668527ab0`(PET2/Marvis v27.8) → `8d13bf48eec7` → `e0d39651fa9d` → `b10859771311`(VD1 控件树)。这正是 v23 已定位的 **catcher target 绑定他人 id → 命令执行了但回执没固化到 GitHub 面** 的盲区，按契约标「已执行、输出待核」，不编造、不重放。

---

## 2 真机盖章（逐项，全部来自 `1ffc108b4eb0`）

### 2.1 身份与包
```
uid=0(root) gid=0(root) ... context=u:r:su:s0     ← adb shell 本就 root，与地址铁律一致
package:com.termux
package:com.termux.api
package:com.termux.boot
package:com.termux.tasker
```
- `com.termux`: `versionCode=118 minSdk=23 targetSdk=28`、`versionName=0.118.3.64`、`firstInstallTime=2026-12-01 14:53:18`、`lastUpdateTime=2026-12-11 17:01:12`
- `pkgFlags=[ DEBUGGABLE HAS_CODE ALLOW_CLEAR_USER_DATA ALLOW_BACKUP ]`
- 签名 `signatures=PackageSignatures{33019de [8aac902]}`
- `[3] TERMUX_GUI` **空** → `dumpsys package com.termux.gui` 无该包
- `[7] FLOAT_PROPS` **空** → 无 `~/.termux/termux.float.properties`

**推论边界**：DEBUGGABLE + 0.118.x 与「GitHub Actions debug 构建面」相近（他源：termux-gui README 要求 GitHub Releases 插件 APK + GitHub Actions 的 Termux APK），但**未与各插件证书做逐一对账**，不能断言「可直接装 termux-gui」。共享 `sharedUserId com.termux` 的同源签名约束仍是硬门槛（他源公开资料，未在本项目真机验证）。

### 2.2 Python 与绑定
```
Python 3.14.10
ModuleNotFoundError: No module named 'termuxgui'
/usr/bin/: python3, python3-config, python3.14, python3.14-config   （无 tgui / termux-gui 二进制）
```
→ `ztgui_haru_host.py` 的 `try: import termuxgui` 必然走 **fallback → v26 shim probe** 分支，设计已预料，不崩溃、不装机。

### 2.3 目录
```
~/.termux/          : boot, termux.properties
~/.termux/boot/     : 00-rootboot.sh, 60-lx-voice.sh, 70-lx-mqtt.sh,
                      70-lx-mqtt.sh.bak_broker_20261220        ← 与台账 4 项完全一致
/sdcard/.../files/  : haru.html 8335B (12-24 11:31), haru_core.js 43316B (12-24 11:25)
.../files/www/      : lx04_verify.js, parse_intent.js, selftest_matrix.txt,
                      world_bridge.js, world_core.js            ← 5 个，双目录不同步再证
```
`$HOME/ztfloat/` 是否存在属**补充批待核**（v26 shim 尚未部署）。

### 2.4 进程（瞬时值，不写死）
```
 1641 haru_ctl.py            2564 busybox sh service.d/99-lx-sayd.sh.off
 3005 sshd (root)           12350 sayd.py
12599 com.termux            13967 lxwatch2.py
18803/18804 agent_server.py (+ 父 sh -c setsid nohup)
18908 [python3] 僵尸         22616 wake_daemon.py
22636 wake_asr.py
```
**与 v25 的 4 个又不同**：本次 P0 自建链 `lxwatch2 / agent_server / sayd / wake_daemon / wake_asr` **相对完整**（v25 曾全部不在）。v23=12 / v24=1 / v25=4 / 本次=10 一律瞬时值，**不写进硬事实速查表**。

### 2.5 权限与系统
```
cmd appops get com.termux SYSTEM_ALERT_WINDOW → SYSTEM_ALERT_WINDOW: allow
MemAvailable: 341160 kB      HighFree: 59568 kB
```
- 主端**已有悬浮窗权限** → 若装同签名 GUI/Float 插件，overlay 门槛可能已过（但插件自身 appops 需单独核，未装则无输出）
- `HighFree 59568K` 是 v24 `9312K` / v25 `7512K` 的约 6–8 倍 → **32 位 highmem 顶格不再是当前瓶颈**；但属瞬时值，swappiness/LMK 本轮未探，**不判"已修"**

---

## 3 对既有方案的影响（重点）

| 方案 | 前提 | 实测后 |
|---|---|---|
| **v28 R10**（Termux:GUI `create_web_view`） | 插件 + `termuxgui` 绑定已装 | ❌ 两项皆缺。优势「不改 APK 源码」仍成立，**「零装机」作废**；需先装 `com.termux.gui`（同签名）+ `pip install termuxgui` + 解 JS 授权框 → **需人审** |
| **v27 R2**（改 Float 源码） | `com.termux.window` 已装 | ❌ 包不存在 → 实际等于「新装 Float + patch 它」，成本更高，降为备选 |
| **v26 shim**（纯 Python TUI/HTTP） | 只需 python3 | ✅ **唯一无条件可落地**：python3 3.14.10 在、目录可写（待核）、`http.client` 标准库、不依赖任何插件 |
| v18 capsule 重编译 | capsule 原包 | 不受影响；`versionCode=40` 未递增的 A1 拦下结论仍有效 |
| A1 采音停更 | `VoiceService` | 本轮**未探 pcm/seq/hb**，复发状态未知，仍是最优先项 |

**净收敛**：宿主路线的瓶颈不在"选 WebView 还是 ImageView"，而在**插件供应链**——同源签名 + 单一安装来源 + 插件未装 + JS 授权框。这三件都属"改动 + 备份 + 回滚，等点头"。

---

## 4 可立即推进（零风险 / 需人审分栏）

**零编译零装机（可马上做）**
1. 部署 v26 三件套到 `$HOME/ztfloat/`（`ztfloat_capsule_shim.py` / `ztfloat_boot.sh` / 属性样例），本地已过 `py_compile` + probe 自检；不写 boot、不新增常驻。
2. 在现有 Termux 会话跑 `probe`，把 `hb/seq/pcm mtime`、`18917/dev`、`18912/stat`、MI9 健康做成 TUI 观察台 → 直接服务 A1 诊断。

**需人审（不擅自做）**
3. 装 `com.termux.gui` + `termuxgui` 绑定（先做签名对账 + 备份 + 一键卸载回滚；JS 授权框必须先探预授权，类比 `su` 不可见框堵死 relay）。
4. 装 `com.termux.window`（Float）并 patch 源码 → 排在 GUI 之后。
5. v19 B3.1 九探针定位 A1 采音写线程停更 + 四级可逆梯度。
6. LMK / swappiness / zram 三件套（本轮未取参数，不判好坏）。

---

## 5 红线复核与如实说明

- 本轮**全只读**：未装插件、未 `pip install`、未改配置/APK/进程/路由、未重启服务、未重放。
- 两批补充探针 run success 但无标记回执，标「已执行、输出待核」；不编造输出。
- `user_doc` 全批「资源解析服务请求失败」仍是整条解析通道不可用，不作证据。
- 外部 Termux:GUI / sharedUserId / WindowManager 资料均 [他源公开资料]，**未在本项目真机验证**；签名同源仅由「主端单包签名」盖章，插件逐一证书对账**待核**。
- 并发会话在密集推流（PET2 / VD1 控件树等），落地前先协调停手。
- 两枚令牌仍明文在会话/ENTRY v2，闭环稳定后建议轮换。

**收口**：这轮真正的价值是**把"宿主之争"降维成"插件供应链"** —— 不需要再比较 WebView 与 ImageView 谁更好，先回答「`com.termux.gui` 能不能以同源签名装进来、JS 授权框能不能预授权」。在这之前，v26 的纯 Python shim 是唯一能立刻落地的一层。
