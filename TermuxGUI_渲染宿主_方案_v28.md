# 以 ZeroTermux:GUI 的 create_web_view / ImageView 作 Haru 渲染宿主 · 方案 v28

（接 `state/CHECKPOINT.json` = `ckpt_20261224_18xx_v27`，step=10 / offset=30；本轮为**路线分析与落地设计**，未发真机探针、未编译、未装机、未改配置/进程/路由）

> 分层：**[本链盖章]** 真机回执/台账；**[他源公开资料]** 外部资料，未在本项目真机验证；**[设计态]** 本轮方案；**[需人审]** 触碰红线或需「改动+备份+回滚」三件套。

---

## 0 结论先行

**这是比 v27（改 Float 源码）成本低一个数量级的解法，应升为新主线 R10，把 R2 降为备选。**

三句关键判断：
1. **`create_web_view` 直接复用现有 `haru.html` / `haru_core.js`** —— v20/v27 悬而未决的「`haru_core.js` 是自研解析器还是帧序列、P2 该翻译还是重写渲染器」**直接消解**：不用翻译、不用重写、不用 MI9 预渲染帧包。
2. **`evaluateJS` 就是 MI9 实时推送的现成通道** —— 比 manifest 轮询更实时，且不需要把热加载塞进 Gitee 三字段队列（红线）。
3. **不改任何 APK 源码** → 免除 v27 的 S4 patch / `aapt2→javac→d8→zipalign→apksigner` / GPLv3 衍生作品 / versionCode 递增 / 证书一致性整套负担。

**但它没解决两件事**：A1 采音停更（仍不碰 `VoiceService`）；**系统 WebView 版本**（LX04 仍是 Chrome 61 系，官方 Cubism SDK 仍禁入）。它解决的是「宿主」，不是「引擎版本」。

**最大新风险**：`allowjavascript(True)` 会弹**用户确认对话框并阻塞直到响应**，且警告「可能泄露同一插件其他程序的数据」。[citation:22][citation:25][citation:26] 这与真机「`su` 不可见授权框会永久堵死 relay」是同一类坑 —— S1 必须先探明能否预授权，否则 P0 被堵。

---

## 1 名词消歧（先别混）

| 名称 | 实体 | 本链状态 |
|---|---|---|
| `create_web_view` / `create_image_view` | **Termux:GUI** 插件 `termux/termux-gui` 的 `Activity` 方法；官方 Python 绑定 `termuxgui`，包名族 `com.termux.gui` [他源] [citation:20][citation:32] | 真机是否安装**待核** |
| `tg.WebView` / `tg.ImageView` | Python 绑定里的组件类 | 待核 |
| 「Web 数据」「悬浮窗口」 | **ZeroTermux** Zero 功能分类；悬浮窗口入口 `FloatWindowsClickConfig.java` [他源] [citation:33] | 已有目录事实 |
| ZeroTermux:GUI | 用户所指，按「ZeroTermux 环境 + Termux:GUI 插件能力」理解 | 签名兼容待核 |

---

## 2 Termux:GUI 能力面（[他源公开资料]，未在本项目真机验证）

**核心**：插件让命令行程序使用原生 Android GUI；官方语言绑定 Python / C/C++ / Bash，社区 Rust；通过 protobuf IPC 通信，插件侧是 `Activity`/Task 模型。[citation:20][citation:27]

| 能力 | 对 Haru 的价值 |
|---|---|
| `create_web_view` → `setData(html)` / `loadURI` / `setData` base64 | 直接载入 `haru.html`；`setData` 可**不落盘**注入 HTML |
| `allowJavascript` / `evaluateJS` / `goBack` / `goForward` / `allowNavigation` / `allowContentURI` | **MI9 实时推送**入口；导航默认锁死是安全加分 |
| `create_image_view`（ImageView 显示图片） | 帧包/位图路线宿主；可替 WebView 作轻量舞台 |
| `shared image buffers` + `GLES2 acceleration` | 帧序列不必每帧走 IPC 拷贝；对应 v27 `HaruStageView` 的 Canvas 工作 |
| `FrameLayout`（可叠 View）/ 布局层级移动 | ≤3 图层、装饰层叠加、置顶控制 [citation:23] |
| `click` / `longclick` / `touch` / `focus_change` / `text` / **overlay_touch** 事件开关 | HitArea 命中、触屏 barge-in、v22 输入全谱 [citation:34] |
| `custom widgets` / `custom notifications` / `Dialogs` / `Wake-lock` / `Lockscreen Activities` | 确认页、进展通知、保活 |
| **overlay windows**：需在插件 App 设置「高级 → Display over other apps」启用；可从后台开窗口 [citation:20][citation:27] | 悬浮舞台 / 分区穿透的宿主基础 |
| 抓取 back button 作为事件（0.1.5） | v22 C1「HOME/BACK 不吞」的现成实现 [citation:23] |
| **GPL-3.0** 许可证 | 只是**调用**插件不产生衍生作品，比改 Float 源码轻 |

**默认安全设置**（很贴合本项目）：JS 默认禁用、用户与 JS 都不能导航、首次 `allowJavascript` 弹安全对话框并由用户 Allow/Deny，明确警告「允许不可信 JS 可能泄露同一插件其他程序的数据」。[citation:22][citation:25][citation:26]

**对比原生 App 的代价**（原文）：`Lower performance caused by IPC`；访问 Termux 外文件需 SAF。[citation:20] 1GB 机上要按预算仲裁器限流。

---

## 3 签名硬约束（v27 已提，此处更严）

Termux 主应用与全部插件共用 **sharedUserId `com.termux`**，所有已装 APK **必须同一签名密钥、同一安装来源**；混装会触发 `INSTALL_FAILED_UPDATE_INCOMPATIBLE` / `INSTALL_FAILED_SHARED_USER_INCOMPATIBLE` / `signatures do not match` [他源]。[citation:24][citation:29][citation:30]

且 Termux:GUI README 明确：**目前没有 F-Droid release，只能用 GitHub Releases 的 APK + GitHub Actions 的 Termux APK**，来源面比 Float 更窄。[citation:27]

→ **S1 必探**：`dumpsys package com.termux.gui` 的 signatures、`pm list packages | grep termux`、ZeroTermux 主端包名与证书。**不猜、不硬装**。LX04 已 root，理论上可绕过签名限制，但那是系统级改动，需人审，不并入主线。

---

## 4 相对 v27 的净收益（为什么改主线）

| v27 R2（改 Float 源码） | v28 R10（Termux:GUI 宿主） |
|---|---|
| 新增 `HaruStageView.java` | **不需要**，插件已有 WebView/ImageView |
| 三套 `LayoutParams` 手写 | 插件 overlay + `overlay_touch` 事件，flags 由插件管 |
| MI9 预渲染帧包 + `size_gate` + sha 分片 | `create_web_view` 直接吃 `haru.html`；帧包仅作 ImageView 备选 |
| `aapt2→javac→d8→zipalign→apksigner` | **无编译** |
| versionCode 递增 / 证书一致 / class 回读 | 无装机（插件已存在时） |
| GPLv3 **衍生作品**、源码随包可得 | 仅调用，无衍生负担 |
| `haru_core.js` 翻译 vs 重写 未定案 | **直接复用，问题消解** |
| v24「haru 页面没发布到 www」缺口需修 | `setData` 注入 HTML 或 `loadURI` 指向本地文件，**绕过 www 发布** |
| v27 8 个组件的 patch 风险 | 收敛成 1 个 `termuxgui` 客户端脚本 |

**v27 仍保留的价值**：三套 flags 的语义、输入全谱 11×4、14 竞态、24 失败模式、`haru_scale` 三处同值、`size_gate` 面积律、DEGRADE 五阶、事件级验收 —— 这些是**设计资产**，平移到 R10 即可，不重做。

---

## 5 目标架构

```
MI9（唯一大脑/发布者/永久存储）
  18901 网关 / worldgen→world.json / 能力目录 / 预算仲裁器 / state 同步
    ↓ 局域网 trusted（http.client；sensitive 只走 trusted，全灭 503 不降匿名）
    ↓ 不走 Gitee 三字段队列传实时内容（红线）
LX04 ZeroTermux 会话
  └─ ztgui_haru_host.py（纯 Python，官方 termuxgui 绑定）
       ├─ tg.Connection → tg.Activity(dialog=False 或 overlay 模式)
       ├─ WebView：setData(haru.html) 或 loadURI(file:///sdcard/.../haru.html)
       │     allowJavascript(True)【S1 须先解决授权框】
       │     ← evaluateJS(...) 接收 MI9 推送：表情/口型/world/sceneBias/字幕
       ├─ ImageView【备选】：shared image buffer 推帧（MI9 预渲染）
       ├─ FrameLayout 叠装饰层（≤3 图层），共用 haru_scale
       ├─ c.events()：click/touch/overlay_touch/back/destroy
       │     → HitArea(Id/Name) → 转发 18917/dev 的 kind=touch|barge_in|bye
       └─ $HOME/ztfloat/events.jsonl（本地 spool，非权威）
              ↓ 单一写者按 ENTRY v2 契约折叠
          state/EVENTS.jsonl → state/CHECKPOINT.json
```

**三条单向铁律不变**：Float/GUI 不抢 P0；结果只从 `/dev` 进人物；MI9 思考生成、LX04 只演出执行上报。

---

## 6 两个宿主穷举（10 案收敛）

| 案 | 判定 |
|---|---|
| H1 `WebView.setData(haru.html)` | ★ **推荐主路**。不落盘、不依赖 www 发布、复用 `haru_core.js` |
| H2 `WebView.loadURI(file:///sdcard/.../haru.html)` | 次选；需 `allowContentURI` 若为 content://；直接复用双目录实况 |
| H3 `WebView.loadURI(http://192.168.43.166/...)` | ⚠️ 需 MI9 起静态服务；私网地址不得用资源解析服务验 |
| H4 `ImageView` + shared image buffer 推帧 | ★ **备选舞台**，对应 v20 P2 / v27 `HaruStageView` 的轻量版 |
| H5 WebView 主 + ImageView 装饰层（FrameLayout） | 可用，≤3 图层，共用 `haru_scale` |
| H6 纯 ImageView 帧序列 | 丢掉 `haru.html` 现成资产，不推荐 |
| H7 `FrameLayout` 叠两个 WebView | 1GB 上双 WebView 进程，排除 |
| H8 `GLES2` 自绘 | 要写渲染器，退回 v27 C 类成本，排除 |
| H9 `custom widgets` 自绘人物 | 同 H8，排除 |
| H10 继续 v27 `HaruStageView` 改 Float 源码 | 降为**备选**（Termux:GUI 签名不兼容时启用） |

**推荐 = H1 主 + H5 装饰层 + H4 作为 `size_gate` 否决/降档时的退路**。

---

## 7 MI9 实时推送（本轮最实的新能力）

| 通道 | 做法 | 判定 |
|---|---|---|
| **P1 `evaluateJS`** | MI9 决策 → relay 下发到 LX04 `termuxgui` 客户端 → `wv.evaluatejs("haruSet({...})")` | ★ 主路，毫秒级、无需落盘 |
| P2 `setData` 整页替换 | 热加载新 HTML | 切版本时用，配 sha 回读 |
| P3 shared image buffer | ImageView 帧更新 | H4 备选路 |
| P4 manifest 轮询 | v27 的 `capsule_manifest_v2` | 降为离线/断网补偿，不是主路 |
| P5 写文件再 reload | 双目录发布 | 断网兜底；**不解决 www 不同步**就别当主路 |
| P6 MQTT 1883 通知 | 复用现有 agent | 只发「有新内容」信号，不传内容 |
| P7 Gitee 三字段队列 | — | ❌ **红线明确禁止**塞实时切换 |

**P1 的关键纪律**：`evaluateJS` 的 payload 必须来自 trusted 层；含匹配码 / 内网 IP / 凭据 → `is_sensitive()` 命中即只走 trusted，全灭 503，绝不降 anonymous。输出格式锁定为**短枚举/label**（承接并链路 termux-agent 的 0.6B label 路由结论），不让模型吐自由文本进 JS。

---

## 8 输入、尺度、世界、学习（平移 v27/v22 资产）

- **输入全谱 11×4**：插件给 `click/touch/longclick/overlay_touch/back/focus/text/destroy` 事件开关；未登记事件默认拒识并上报。`ACTION_OUTSIDE` 语义由 `overlay_touch` 承接，只旁路不接管。
- **`OBSCURED` 降级**：支付/密码/权限框命中 → 临时把 WebView/ImageView 设为不接收触摸（`send_touch_event false`），播完当前 TTS 再降；与黑名单跳过同源。
- **`haru_scale`**：由 `evaluateJS` 推给页面；驱动 ① CSS transform ② HitArea 逆变换 ③ overlay bounds（若用 overlay 模式）三处同值；单帧跳变 ≤0.3；`first_frame_cache_mb = clamp(8×s²,4,64)`、350ms 预热、150MB 强清、`HighFree 9312K` 一票否决放大档。
- **连续对话**：GUI **不接管话轮**；`BYE`/lease/ECHO_ACK 仍在原链；WebView 只显示四态（待机/聆听/思考/说话）与两轮字幕。告别语播完强制 idle，不开续问窗。
- **虚拟世界**：消费 `evo.json`/`interact.json`/`18917/world` → `evaluateJS` 更新 `sceneBias`/ReactionPlan；不反写。
- **自主学习**：只上报 `learn_events.jsonl`，不上线改权重；`learn on=false / n=235` 仍是现成样本。
- **boot 跟随**：`lx_recover.sh` 启动只读一次 scale 写 `boot_profile`；`lxwatch` 巡检不改；GUI 宿主由 Float/会话 `exec` 拉起，关会话即销毁，不留孤儿窗口。

---

## 9 失败模式穷举（18 类，按层）

**签名/权限 5**：`sharedUserId` 签名不一致（GitHub vs F-Droid）；插件未装；`Display over other apps` 未开；`SYSTEM_ALERT_WINDOW` 被 `lx04-overlay-gate` 压制关系待核；root 绕过签名属系统级改动。
**JS 安全 3**：`allowJavascript` 弹**不可见授权框阻塞**（最高危，类比 su 框）；JS 被 Deny 导致空白页；导航被锁导致 `loadURI` 失败。
**渲染 4**：系统 WebView 仍是 Chrome 61 → Cubism 4/5 SDK 不可用；`haru.html` 依赖 `www/` 5 个 js 而双目录不同步；`setData` 注入的 HTML 相对路径失效；`evaluateJS` 在页面未 ready 时执行。
**IPC/内存 3**：protobuf IPC 在 1GB 上抖动；WebView 独立渲染进程推高 PSS；`HighFree` 顶格致放大档 OOM。
**事件/同步 3**：`c.events()` 客户端退出后 Activity 残留；Float spool 被当权威；A/B 双发同一 `cmd_id`。

**统一处置**：只读判据 → 最小可逆改动 → 复验 → 留回滚；`timeout ≠ 没执行`，unknown 不重放。

---

## 10 S0–S8 落地顺序（纸面，不发车）

```
S0 P2 读 CHECKPOINT/EVENTS（本轮已做）
S1 ★只读探针（全部待核，一条未跑）：
   pm list packages | grep -E 'com.termux|gui|window'
   dumpsys package com.termux.gui | grep -E 'versionName|signatures|sharedUserId|targetSdk'
   dumpsys package com.termux | grep signatures        ← 与主端证书比对
   cat ~/.termux/termux.float.properties ; ls ~/.termux/boot/
   head -c 400 haru_core.js ; diff -rq <sdcard files> <www>
   探 allowJavascript 是否可预授权（settings/GUIConfigActivity）
   探 overlay「Display over other apps」当前开关
S2 三件套登记：第 22 能力 gui_haru_host / 第 15 schema GUI_HOST_CFG / 第 10 仲裁维 gui_render
S3 影子跑①：只建 Activity + 空 ImageView，不开 JS、不 overlay，验签名与生命周期
S4 影子跑②：WebView.setData(纯静态 HTML)，不开 JS，验渲染与 PSS/HighFree
S5 解 JS 授权框 → allowJavascript + evaluateJS 单字段推送（需人审）
S6 H1 载入 haru.html + FrameLayout 装饰层 + haru_scale 三处同值
S7 输入全谱 + OBSCURED 降级 + ≥20 类场景矩阵验收
S8 事件级验收、skill.md 固化、账本折叠、断链自跑收尾
```

**互斥**：S5（JS 授权）与 S6（载入业务页）不能同批；S1 未完成不得装任何插件。A1 采音诊断树（需点头）**始终优先**。

---

## 11 验收口径（事件级，清单绿灯 ≠ 画面绿灯）

- **宿主**：`dumpsys activity` 回读 Activity/Task、`pm` 回读签名一致；`setData` 后 WebView 非空白；`evaluateJS` 单字段回读生效
- **实时性**：MI9 推送 → 页面更新的 median/P95/P99；与 manifest 轮询做 A/B
- **不挤占 P0**：重构前后 `seq` 双采样、`hb_age_s`、`turn.jsonl`、`say-ms tts=/play=` 无退化；A1 复发期间**不得**把 GUI 当采音修复证据
- **输入**：人物区收到、透明区下穿、HOME/BACK 不吞、`OBSCURED` 成对+比例计数
- **同步**：新会话 `step_index` 与 `ledger_offset` 单调不减；spool 只增、不写 `CHECKPOINT.json`
- 录屏 5min 无跳变 >0.3；replay 标 `replayed` 而非 `live`；UNKNOWN 区间永不排除

---

## 12 红线与明确排除

**红线**：不动 `4.py`/boot 层/Magisk 本体；不 `git push --force` 覆盖 Gitee master；不 force-stop 桌面与系统 App；不用 `workflow_dispatch`/raw 域名；不把实时切换塞 Gitee 三字段队列；不双发 A/B 同一 `cmd_id`；sensitive 只走 trusted、全灭 503 不降匿名；明文 TOKEN 不入库；B1 真人三距离基线前不动增益/阈值/模型/`LX_VAD_TAIL`；不新增 LX04 常驻进程；并发会话动同一批文件时先协调停手。

**明确排除**：GUI 起 AudioRecord/第二 pcm 写者；引 Cubism 4/5 官方 SDK（Chrome 61 跑不了）；把 `haru_core.js` 当 Java 删；双 WebView；`loadURI` 指向公网；把 `termuxgui` 事件当新事件总线；`allowJavascript` 未预授权就上线；清单层 30/30 当画面绿灯。

---

## 13 交付文件与同步

| 文件 | 内容 |
|---|---|
| 本报告 | 路线分析、穷举、S0–S8、验收 |
| `ztgui_haru_host.py` | `termuxgui` 宿主客户端原型（纯 Python；缺依赖即降级 v26 shim） |
| `ztgui_host_boot.sh` | Float/会话内前台 `exec` 启动器，不写 boot |

已按 ENTRY v2 契约追加 `state/EVENTS.jsonl` seq=31、折叠 `state/CHECKPOINT.json` 到 v28；`design_index` 仍为非列表字符串 → 用 `design_index_v28_files` 记录，不覆盖旧字段。

---

## 14 如实说明

本轮**纯纸面分析 + 文件产出**：未发真机探针、未连真机、未编译、未装机、未改配置/进程/路由，没重放。真机事实沿用 v18/v23/v24/v25/v26/v27 台账；Termux:GUI / ZeroTermux / sharedUserId / WindowManager 资料均 [他源公开资料]，**未在本项目真机验证**。所有类名、协议方法、flags 组合、影子跑档位均 [设计态]，**S1 一条探针未跑**。

`user_doc` 全批「资源解析服务请求失败」仍是整条通道不可用，不作证据。两枚令牌仍明文在会话/ENTRY v2，闭环稳定后建议轮换。
