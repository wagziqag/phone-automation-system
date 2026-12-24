# ZeroTermux / 扩展插件功能与可行性分析 + capsule 功能复刻到 ZeroTermux:Float 方案 v26

（接 `state/CHECKPOINT.json` = `ckpt_20261224_171x_v25`，step=10 / offset=28；本轮为详细分析与落地设计，未改真机、未发车执行、未编译、未装机）

> 「功能和行」按**功能、运行链路、可行性**处理。  
> 分层约定：**[本链盖章]** = 真机回执/台账事实；**[他源公开资料]** = 外部资料，未在本项目真机验证；**[设计态]** = 本轮给出的复刻方案，不等同已实现；**[需人审]** = 触碰红线/需改动与回滚三件套。

---

## 0 结论先行

**完全把 capsule 塞进 ZeroTermux:Float 的纯脚本会话里不可行；但可以做「行为兼容层 + TUI 控制台 + 影子 HTTP 服务」，把 capsule 的控制面、状态面、热加载面、事件面复刻到 Float。**

不能纯脚本复刻的四类：
1. **AudioRecord / VoiceService / HAL 采音**：Float 是悬浮终端，不拥有 Android 音频服务与数字麦路由。
2. **WindowManager 透明命中 / 分区点击穿透**：shell 改不了 `LayoutParams.flags`。
3. **WebView / Chrome 61 / Live2D / Cubism 渲染**：Float 是终端 emulator，不是 `com.lx04.capsule` 的 WebView/TextureView 容器。
4. **签名/插件生命周期**：官方 Termux:Float 与 Termux/Addons 不能混装签名源，ZeroTermux fork 与插件签名兼容性本链未盖章。[citation:35][citation:38]

能复刻的是：
- 用 Float 作为**前台载体与交互终端**；
- 纯 Python 标准库写 `ztfloat_capsule_shim.py`；
- 读 `hb.json / seq / haru.html / haru_core.js / l2d.on / l2d.mouth / www/ / world.json / evo.json`；
- 调现有 `18917 /dev /health /world /evo /tap /launch /reload`、`18911 /play`、`18912 /stat`、MI9 `18918 /health` 等；
- 本地 spool 到 `$HOME/ztfloat/events.jsonl`，再由单一写者按既有契约折叠到 `state/EVENTS.jsonl`；
- Float 里以 ANSI/ASCII 显示 Haru TUI + 状态条；真模型帧包/原生透明窗口留给后续 APK/插件源码灰度。

**一句话**：Float 可以成为「capsule 的终端控制台 + 兼容 shim」，不能凭空变成 capsule 本身；要变成真正桌面人物载体，必须改/编 `Termux:Float` 插件源码或继续走原生 capsule 载体化路线。

---

## 1 ZeroTermux 与扩展插件：功能面

### 1.1 ZeroTermux 本体

[他源公开资料] ZeroTermux 是 Termux 进化版，官网称 **Arm64 / Android 7.0+**，强调图形化交互、备份迁移、PRoot/Chroot 容器、X11/QEMU、下载站资源生态。[citation:25] 这与本链事实冲突点必须记：**LX04 是 armeabi-v7a / Android 8.1 / 1GB**，[本链盖章] 不能跑完整 ARM64 Environments；**MI9 是 aarch64 / 骁龙855**，更适合承载 ZeroTermux 重能力。

[他源公开资料] Zero 功能入口分布在 `ClickConfig`、`CodeString`、assets 脚本和 Activity 之间；「美化和 UI」的悬浮窗口入口是 `FloatWindowsClickConfig.java`，X11 还有显示/隐藏终端、VNC 等入口。[citation:22][citation:23]

[他源公开资料·待核] 新版 ZeroTermux 官网还描述 MCP、局域网 HTTPS 远程管理、插件是「运行在环境里的脚本，app 不加载插件代码」、安装前列 entries/boot scripts/settings/dependencies、文件被改后自动禁用插件、权限模板与确认机制。[citation:37] 这些**未必等于 LX04 当前安装的 ZeroTermux 版本**，必须现场读包名/版本/签名/目录才能用。

### 1.2 官方插件生态

[他源公开资料] 常见 6 个 Addon：API、Boot、Float、Styling、Task、Widget；Termux:API 提供电量、传感器、短信、剪贴板、TTS、震动等 Android/Chrome 硬件/API 能力；Termux:Boot 开机运行脚本；Termux:Float 悬浮终端；Termux:Styling 配色字体；Termux:Task 被 Tasker 调用；Termux:Widget 桌面小组件启动脚本。[citation:31][citation:34]

| 插件 | 对复刻 capsule 的用途 | 本链状态 |
|---|---|---|
| Boot | `.termux/boot/` 已有 4 项：`00-rootboot.sh`、`60-lx-voice.sh`、`70-lx-mqtt.sh`、`70-lx-mqtt.sh.bak_broker_20261220`【本链盖章】 | 不新增开机项；Float 自启需人审 |
| Float | 悬浮终端、拖动/缩放、通知隐藏；`~/.termux/termux.float.properties` 支持 `default-working-directory` 等属性；0.17 新增 floating chat head bubble。[citation:24][citation:29][citation:30] | **本轮目标承载体**；安装/签名/属性待核 |
| API | 可补设备状态/电量/TTS 等，但不能抢 `VoiceService` 采音 | 包是否装待核 |
| Styling | TUI 配色/字体 | 可选 |
| Task / Widget | 快捷触发 `probe/tui/http/reload` | 可选，不作为主链路 |

### 1.3 Termux:Float 的真实能力边界

[他源公开资料] `com.termux.window` 提供 floating terminal window above other apps，长按移动/缩放，点击通知临时隐藏；0.17 支持 `~/.termux/termux.float.properties`：`enforce-char-based-input`、`ctrl-space-workaround`、`bell-character`、`terminal-cursor-style`、`terminal-transcript-rows`、`back-key`、`default-working-directory`、`volume-keys`；许可证 GPLv3，min Android 7.0，支持 `armeabi-v7a`。[citation:29][citation:30]

**对 LX04 有利**：API27 / armeabi-v7a 在版本与 ABI 范围内。  
**风险**：F-Droid 与 Google Play 的 Termux/Addons 签名不同，不能混装；ZeroTermux 与 `com.termux.window` 的签名兼容未盖章。[citation:35][citation:38]

### 1.4 WindowManager 命中/穿透

[他源公开资料] `FLAG_NOT_FOCUSABLE` 会同时启用 `FLAG_NOT_TOUCH_MODAL`；`FLAG_NOT_TOUCH_MODAL` 让窗口外事件传给下层、窗口内事件自己处理。[citation:27][citation:36]

这正好对应 v22 点击穿透方案：**分区穿透 = `FLAG_NOT_TOUCH_MODAL` + overlay bounds 收缩到人物包围盒**，装饰层用 `FLAG_NOT_TOUCHABLE`。但这是 **Java/WindowManager 层**，不是 Float shell 层能改的；要改，必须读/改 Float 插件源码并 A1 灰度。

---

## 2 本链真机基线（必须遵守）

### 2.1 P0 当前不稳
[本链盖章 v25] A1 采音停更**复发**：17:17:23 观测 `seq=603181` 间隔 7s 不变，`hb.json mtime=16:14:56`，`seg_603181.pcm` 停在 16:14；`hb.ts=1798100096` 与 v24 相同。`/dev` 同期 `seq=7→20` 仍动，说明事件流活着、整机未死，是 VoiceService 写线程/采集管道局部问题。

→ 所以任何「复刻 capsule 到 Float」都不能宣称 P0 已恢复；Float shim 第一职责是**观察与兼容**，不是抢 P0 音频链。

### 2.2 进程与守护
[本链盖章 v25] 同刻 3 种 `ps` 口径一致为 4 个 python3：`haru_ctl.py`、`lxwatch2.py`、一个 zombie、`sayd.py`；台账中的 P0 自建 5 链 `lxwatch.py / lx04/agent_server.py / sayd.py / wake_daemon.py / wake_asr.py` 当前不完整。v23 的 12、v24 的 1、v25 的 4 都是**瞬时值**，不可写死成稳态常量。

### 2.3 目录与页面
[本链盖章 v24/v25] `/sdcard/Android/data/com.lx04.capsule/files/` 有 `haru.html`、`haru_core.js`、`l2d.on`、`l2d.mouth`、`desktop_v3.html` + 10 个 `.bak_*`、`evo.json`、`interact.json`、`intent.txt`、`hud.*`、日志、`bg`；`www/` 仅 5 个：`lx04_verify.js`、`parse_intent.js`、`world_bridge.js`、`world_core.js`、`selftest_matrix.txt`。`haru.html/haru_core.js` 未发布到 `www`。

[本链盖章 v25] `haru_core.js` 头部含 `HIPY=86 SHY=126 NECKY=130 HEADCY=166` 几何常量与紧凑编码块，非标准 JS 源码形态；是否自研解析器/帧序列未定案。

### 2.4 事件、端口、overlay gate
[本链盖章] `/dev seq` 是每进程计数器，重启会归零；`18915 /tts?text=zi` = 200/42318B/12ms，`/health=404` 是探针路径坑；`18917/health` = `{"ok":true,"vol":11,"max":20,"hud":".../hud.state"}`。

[本链盖章 v25] `lx04-overlay-gate` v1.0：`压制 systemui 的 ty=2006 全屏 SYSTEM_ALERT_WINDOW 层，解除 Fennec 扩展安装/授权点击拦截`。它只管系统层覆盖拦截，不管 haru overlay 命中/穿透。

### 2.5 内存与构建
[本链盖章 v24] MemAvailable 317372K、HighFree 9312K、swappiness=100、LMK minfree 全 0、zram 压缩率 57.2%（工作负载变化，非参数修好）。[本链盖章 v18] `build_vosk.sh` 可编译 capsule.apk 7574400B，`versionCode=40` 等于 installed 40，A1 灰度拦下装机；`build8.sh` 缺 org.vosk 依赖失败。

### 2.6 通道与同步
[本链盖章 ENTRY v2] A 通道（Marvis/Gitee→MI9 4.py）优先；A 不行才降级 B（元宝 send push 路径），且 B 先只读探针。唯一详情读取是 GitHub Contents API；`state/CHECKPOINT.json` 唯一权威续跑点，`state/EVENTS.jsonl` 唯一回写账本；`latest.json` 非权威；`timeout ≠ 没执行`、unknown 不重放；明文 PAT 不入库（GitHub secret scanning 409）。

---

## 3 capsule 功能清单 → Float 复刻判定

| capsule 功能 | 真机落点 | Float 纯脚本能复刻吗 | 方案 |
|---|---|---|---|
| 采音/hb/seq | `VoiceService` 写 `seg_*.pcm`、`hb.json`、`seq` | ❌ 不能产生；✅ 能只读监控 | shim `probe/tui` 读 `hb.json/seq/pcm mtime` |
| Mux 数字麦路由 | `tinymix` / ALSA / HAL | ❌ 不拥有 HAL；只读探针可调 | shim 不碰 `tinymix`；诊断命令行单独发 |
| 唤醒/追问窗 | `wake_asr.py`、`wake_daemon.py`、`wake.req` | ✅ 可触发/观察，不建议重写 | `--allow-write` 才写 `wake.req`；BYE/ECHO/lease 仍用原链 |
| ASR | MI9 `18914` | ✅ 通过 http.client 状态观察 | shim 只读健康/耗时，不替 asrd |
| TTS | 18918/18915/讯飞、`18911 /play`、`18912 /stat` | ✅ 转发/观察；❌ 不重造合成 | shim `/stat` 读 18912；`/play` 转发 18911 |
| CtlServer 18917 | `/health /dev /desk /face /world /evo /avpos /ear /tap /launch /dump /reload` | ✅ 影子兼容层/转发 | `http` 模式提供只读 `/health /dev /state /dump /probe`，写类需 `--allow-write` |
| 事件总线 `/dev` | 单一事件源、`kind=`、seq 每进程 | ✅ 消费 + spool | Float 本地 spool，权威仍 `state/EVENTS.jsonl` |
| Haru 页面/模型 | `haru.html`、`haru_core.js`、`l2d.*`、Chrome61 | ⚠️ 仅 TUI/ANSI 复刻 | 显示 ASCII Haru + 几何常量 + mouth/mood；真模型要改插件源码/Canvas |
| 自定义桌面 | `desktop_v3.html`、`hud.state`、`__OB` | ⚠️ TUI 面板可复刻状态，桌面渲染不能 | 显示 `vol/hud/world/evo/desk` 摘要 |
| 虚拟世界 | `world_core.js`、`world.json`、`worldPoll` | ✅ 消费/摘要 | shim 读 `evo.json`、`interact.json`、`18917/world` |
| 点击穿透 | WindowManager flags / bounds | ❌ shell 改不了；✅ 后续源码灰度 | `FLAG_NOT_TOUCH_MODAL + FLAG_NOT_FOCUSABLE` + 包围盒 bounds；装饰层 `NOT_TOUCHABLE` |
| 自启/看护 | `.termux/boot`、`lxwatch`、`lx_recover.sh` | ⚠️ 可借 Boot，但需人审 | 本轮 `ztfloat_boot.sh` 只做 Float 前台 `exec`，不写 boot |
| 资源热加载 | MI9 发布、LX04 LRU、`capsule_manifest` | ✅ 可读清单/回读 sha | shim 只读取并展示，不替换页面 |

---

## 4 目标架构

```
MI9：唯一大脑/资源工厂/永久存储（18901/18914/18918/18915/worldgen/state仓库同步）
   ↓ 局域网 / 既有 relay 通道
LX04：
  ZeroTermux:Float（悬浮终端窗口，前台会话）
    └─ ztfloat_boot.sh → ztfloat_capsule_shim.py tui --loop
         ├─ 只读：hb/seq/文件/日志/18917/18912/18918/18914
         ├─ 可选：ztfloat_capsule_shim.py http --port 18919（影子服务，默认不启）
         ├─ 写：wake.req / 18917/dev / 18917/tap / 18917/reload（需 --allow-write）
         └─ spool：$HOME/ztfloat/events.jsonl（本地，非权威）
               ↓ 单一写者按 ENTRY v2 契约折叠
          state/EVENTS.jsonl → state/CHECKPOINT.json
```

**三条单向铁律**：
1. Float 不抢 P0：不改 Mux、不改采音、不杀进程、不重启服务。
2. 结果只追加 `state/EVENTS.jsonl`；`$HOME/ztfloat/events.jsonl` 只是本地 spool。
3. MI9 思考与生成，LX04/Float 只采集、显示、执行、上报。

---

## 5 交付文件说明

| 文件 | 用途 |
|---|---|
| `ztfloat_capsule_shim.py` | 纯 Python 标准库；`probe/tui/http` 三模式；只读默认，写需显式 `--allow-write`；不用 `urllib` 访问 LAN，用 `http.client` |
| `ztfloat_boot.sh` | Float 前台入口，`exec` 启动 TUI，不留孤儿进程、不写 boot |
| `termux.float.properties.sample` | Float 0.17 已知属性样例；落地前必须备份现有 `~/.termux/termux.float.properties` |
| 本报告 | 分析、映射、S0–S7 落地、验收命令、回滚 |

---

## 6 落地步骤 S0–S7（每步带备份/回滚）

### S0 续跑点与通道
读 `state/CHECKPOINT.json` / `state/EVENTS.jsonl`；A 优先判定，不行才 B；本轮不发真机命令。

### S1 只读探测 Float 与插件
单条合并探针（[设计态]，等点头后发）：
```bash
echo YB_ZTFLOAT_S1_BEGIN
timeout 12 adb -s 192.168.43.103:5555 shell 'pm list packages | grep -E "com.termux|termux.window|zerotermux"; ls -l /data/data/com.termux/files/home/.termux/termux.float.properties 2>/dev/null; cat /data/data/com.termux/files/home/.termux/termux.float.properties 2>/dev/null'
timeout 12 adb -s 192.168.43.103:5555 shell 'ls -l /data/data/com.termux/files/usr/bin/python3; /data/data/com.termux/files/usr/bin/python3 -V; ls /data/data/com.termux/files/home/.termux/boot/ 2>/dev/null'
timeout 12 adb -s 192.168.43.103:5555 shell 'dumpsys package com.termux.window 2>/dev/null | grep -E "versionName|signatures|targetSdk|firstInstallTime" | head -12'
echo YB_ZTFLOAT_S1_END
```

### S2 部署 3 个本地文件
路径：`/data/data/com.termux/files/home/ztfloat/`。  
备份：`ztfloat_boot.sh`、`ztfloat_capsule_shim.py`、`termux.float.properties` 若存在均先 `cp <file> <file>.bak_ZTFLOAT_<时刻>`。  
长脚本 base64 推，不在命令行塞引号；单行 ≤4000、纯 ASCII、带 `timeout`/`</dev/null`/`END`。

### S3 配置 Float
`termux.float.properties.sample` 合并（不是覆盖）到 `~/.termux/termux.float.properties`；重启 Float 会话生效。  
回滚：还原 `.bak_ZTFLOAT_*`。

### S4 启动 TUI
在 Float 窗口内：
```sh
sh /data/data/com.termux/files/home/ztfloat/ztfloat_boot.sh
```
或由 Float 的 `default-working-directory` 进入 `$HOME/ztfloat`。`ztfloat_boot.sh` 用 `exec`，关闭 Float 即退出，不新增常驻。

### S5 影子 HTTP（可选）
```sh
/data/data/com.termux/files/usr/bin/python3 $HOME/ztfloat/ztfloat_capsule_shim.py http --port 18919
```
默认绑定 `127.0.0.1`；不占用 18917；`--allow-write` 才允许 POST `/dev /bye /tap /scale /reload`。  
回滚：Ctrl+C / 关 Float；无 boot 项。

### S6 行为兼容接管
仅当 S4/S5 验收通过后，按「改动 + 备份 + 回滚」把 `18917` 的只读/转发职责逐步映射到 shim；`/play` 仍转发 18911，`/stat` 仍转发 18912，`world/evo` 仍读文件/18917。  
**不得**把 `18917` 直接停掉或换绑。

### S7 真模型/透明窗口（需人审）
若要把 Float 变成真正 Haru 载体，必须改/编 `Termux:Float` 插件源码：
- `TYPE_APPLICATION_OVERLAY`（API27）
- `FLAG_NOT_FOCUSABLE | FLAG_NOT_TOUCH_MODAL | FLAG_WATCH_OUTSIDE_TOUCH`
- bounds 收缩到人物包围盒；装饰层 `FLAG_NOT_TOUCHABLE`
- Canvas/TextureView 消费 MI9 预渲染帧包（manifest v2 `size_bytes` / sha / shards / `scale_max`）
- `haru_scale.json` 同时驱动 frame Matrix / HitArea 逆变换 / overlay bounds
这属于 APK 源码级灰度，不是本轮纯脚本复刻。

---

## 7 验收口径

### 7.1 只读 `probe`
```bash
PY=/data/data/com.termux/files/usr/bin/python3
$PY $HOME/ztfloat/ztfloat_capsule_shim.py probe
```
判据：一行纯 ASCII JSON；含 `seq`、`hb_ts`、`hb_rms`、`hb_state`、`ctl_health`、`ctl_dev`、`files_haru_html`、`files_haru_core_js`、`www_count`、`mi9_18918`，无 traceback。

### 7.2 TUI
判据：Float 窗口每 2s 刷新；显示 `HB / CTL / MI9 / FILES / Haru ASCII`；`q` 退出；不写 `wake.req`、不启动后台进程；`ps -A | grep ztfloat_capsule_shim` 仅在 Float 会话存活时出现。

### 7.3 影子 HTTP
```bash
curl -s --max-time 3 http://127.0.0.1:18919/health
curl -s --max-time 3 http://127.0.0.1:18919/probe
curl -s --max-time 3 http://127.0.0.1:18919/dev
```
判据：`/health` 返回 `ok=true`；`/probe` 与命令行 probe 一致；`/dev` 返回已知 `seq/kind/state` 或 `unknown` 不编造；POST 默认 403。

### 7.4 回执与同步
所有真机命令仍按 `[标记]` 扫 `receipts/` 全量；本轮设计结果按 ENTRY v2 折叠到 `state/EVENTS.jsonl`，本地 spool 不是权威。

### 7.5 清单层绿灯 ≠ 画面绿灯
即使 TUI/HTTP 全绿，也不等于：真人唤醒、采音恢复、模型渲染、点击穿透、断网出声。P0 仍需真人链 + `seq` 双采样 + `turn.jsonl` 新增证明。

---

## 8 红线复核

- 不改 Mux、不改增益/阈值/模型/4.py/boot 层/Magisk 本体；不 force-stop 桌面与系统 App。
- 不新增 LX04 常驻进程；`ztfloat_boot.sh` 只做 Float 前台 `exec`。
- 不新增框架、不引第三方库、不复制 GPL 系二进制；若改 Float 插件源码需遵守 GPLv3 与人审。
- 不用 `workflow_dispatch`、不用 raw 域名、资源解析服务失败不作证据。
- sensitive 只走 trusted，全灭 503 不降 anonymous；明文 TOKEN 不入库/不入文件。
- 不双发 A/B 同一 `cmd_id`；`timeout ≠ 没执行`、unknown 不重放。
- 并发会话在动同一批文件时，落地前先协调停手。

---

## 9 如实说明

本轮**未发真机探针、未连真机、未编译、未装机、未改配置/进程/路由**；只完成分析、方案与 3 个可落地文件。真机事实沿用 v18/v23/v24/v25 台账与 `state/CHECKPOINT.json`。外部 ZeroTermux / Termux:Float / WindowManager 资料均为 [他源公开资料]，**未在本项目真机验证**；凡 `com.termux.window` 是否安装、签名兼容、Float 版本、属性是否生效、Termux:API 是否可用均标待核。两枚令牌仍明文在会话/ENTRY v2，闭环稳定后建议轮换。
