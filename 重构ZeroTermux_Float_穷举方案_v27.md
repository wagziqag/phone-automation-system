# 重构 ZeroTermux:Float 以解决 capsule 复刻 · 穷举方案 v27

（接 `state/CHECKPOINT.json` = `ckpt_20261224_17xx_v26`，step=10 / offset=29；本轮为**源码级重构穷举与落地设计**，未发真机探针、未编译、未装机、未改配置/进程/路由）

> 分层：**[本链盖章]** 真机回执/台账；**[他源公开资料]** 外部资料，未在本项目真机验证；**[设计态]** 本轮方案；**[需人审]** 触碰红线或需「改动+备份+回滚」三件套。

---

## 0 结论先行

v26 的结论是「纯脚本 shim 不能复刻 capsule 的四类能力」。**重构 `com.termux.window`（Termux:Float）源码，可以把其中三类变成真能力，第四类必须明确不做：**

| 四类 | 重构后 |
|---|---|
| A 采音/HAL/VoiceService | ❌ **仍不做**。Float 不抢 AudioRecord/数字麦路由；只做只读订阅 + 诊断辅助 |
| B 透明窗口/点击穿透 | ✅ **可解**：`LayoutParams.flags` + bounds 收缩 + HitArea 逆变换 |
| C 真模型渲染 | ✅ **可解**：新增 `HaruStageView`（Canvas/TextureView）消费 MI9 预渲染帧包 |
| D 签名/插件生命周期 | ✅ **可解**：同源签名 + versionCode 递增 + A1 灰度 + 源码级回滚 |

**推荐路线 = R2 双 View 分层**：保留 TerminalView 作调试台，新增 HaruStageView 作人物舞台，两个 WindowManager 窗口、三套 flags、共用 `haru_scale.json`。不是把 Float 改成 capsule，而是让 Float 成为**「capsule 之外的第二个 Haru 载体 + 控制台」**，capsule 原链不废、P0 不挤占。

**最重的一句**：A1 采音停更复发仍是最优先项。重构 Float 不会、也不允许去"修好"采音——那是 `VoiceService` 写线程的事（v19 B3.1 九探针，需点头）。

---

## 1 基线（三栏，不互相覆盖）

**[本链盖章]**
- A1 复发：17:17:23 `seq=603181` 间隔 7s 不变，`hb.json mtime=16:14:56`，`hb.ts=1798100096`；`/dev seq=7→20` 同期在动 → 事件流活、整机未死，局部写线程问题。
- 进程瞬时值：同刻 3 种 ps 口径一致 = 4 个 python3（`haru_ctl.py`、`lxwatch2.py`、zombie、`sayd.py`）；P0 自建 5 链当前不完整。v23=12 / v24=1 / v25=4 都是瞬时值。
- 目录双轨：`/sdcard/Android/data/com.lx04.capsule/files/` 有 `haru.html`、`haru_core.js`、`l2d.on`、`l2d.mouth`、`desktop_v3.html` + 10 个 `.bak_*`、`evo.json`、`interact.json`、`hud.*`；`www/` 仅 5 个 js/txt。`haru_core.js` 头部含 `HIPY=86 SHY=126 NECKY=130 HEADCY=166` 几何常量与紧凑编码块，非标准 JS 源码形态。
- `lx04-overlay-gate` v1.0：压制 systemui `ty=2006` 全屏 `SYSTEM_ALERT_WINDOW` 层、解除 Fennec 扩展安装/授权点击拦截；**只管系统层覆盖拦截，不管 haru 命中/穿透**。
- 端口：`18915 /tts?text=zi`=200/42318B/12ms（`/health=404` 是路径坑）；`18917/health`=`{"ok":true,"vol":11,"max":20,"hud":".../hud.state"}`；`/dev seq` 每进程计数器，重启归零。
- 内存：MemAvailable 317372K、HighFree 9312K、swappiness=100、LMK minfree 全 0、zram 压缩率 57.2%（工作负载变化，非参数修好）。
- 构建：`capsule/build_vosk.sh` 编译成功 7574400B，但 `versionCode=40` 等于 installed 40，被 A1 灰度规则拦下装机；`build8.sh` 缺 org.vosk 依赖失败。
- 通道/同步：ENTRY v2，A（Gitee→MI9 4.py）优先、B（元宝 send）兜底且先测通道；`state/CHECKPOINT.json` 唯一续跑点、`state/EVENTS.jsonl` 唯一账本；`latest.json` 非权威；`timeout ≠ 没执行`、unknown 不重放；明文 PAT 不入库（secret scanning 409）。

**[他源公开资料，未在本项目真机验证]**
- `Termux:Float` 包名 `com.termux.window`，提供悬浮终端窗口，长按移动/缩放、通知隐藏；0.17 支持 `~/.termux/termux.float.properties`（`enforce-char-based-input`、`ctrl-space-workaround`、`bell-character`、`terminal-cursor-style`、`terminal-transcript-rows`、`back-key`、`default-working-directory`、`volume-keys`）；License **GPLv3**，min Android 7.0(API24)，target API28，支持 `armeabi-v7a`。[citation:29][citation:30][citation:35]
- F-Droid / Google Play 的 Termux 与 Addons **签名不同，不能混装**。[citation:35][citation:38]
- `FLAG_NOT_FOCUSABLE` 会同时启用 `FLAG_NOT_TOUCH_MODAL`；后者让窗口外事件下穿、窗口内事件自己处理。`FLAG_NOT_TOUCHABLE` 会让窗口完全收不到触摸。[citation:27][citation:36]
- ZeroTermux 官网称 Arm64 / Android 7.0+，功能入口分散在 `ClickConfig`、`CodeString`、assets 脚本、Activity；「美化和 UI」悬浮窗口入口为 `FloatWindowsClickConfig.java`。[citation:22][citation:23][citation:25]
- 新版 ZeroTermux 描述 MCP、局域网 HTTPS 远程管理、插件是环境内脚本（app 不加载插件代码）、安装前列 entries/boot/settings/dependencies、权限模板与确认机制。[citation:37]

**[待核，不许臆造]**
`com.termux.window` 在 LX04 是否安装 / 版本 / 签名 / 与 ZeroTermux 签名兼容；`termux.float.properties` 现存内容；Float 插件源码实际类名/包结构/dex 类清单；Termux:API 是否装；`CapsuleView.java` 内部；overlay 现有 `LayoutParams.flags`；`haru_core.js` 是自研解析器还是帧序列；双目录 `diff -rq`；`cfg_hash` 现值。

---

## 2 重构目标拆解（四类逐项判定）

### 2.A 采音 —— 穷举 8 案，7 案排除

| 案 | 判定 |
|---|---|
| A1 Float 内起 `AudioRecord` 抢 HAL | ❌ 与 `VoiceService` 抢 ALSA/数字麦路由，重演 `tinycap` 打回 Mux 的老坑 |
| A2 新增 ForegroundService 常驻采音 | ❌ 1GB + 新增常驻 + 第二份 pcm 写入者，P0 直接被挤占 |
| A3 反射调 capsule 的 VoiceService | ❌ 跨进程私有服务，签名/权限不可控 |
| A4 让 Float 接管 `seg_*.pcm` 写入 | ❌ 双写者竞态，`seq` 会错乱 |
| A5 把 asrd 搬进 Float 进程 | ❌ 模型在 MI9，违反「算力全在 MI9」 |
| A6 用 Termux:API 的语音/麦克风 | ❌ API 插件不提供连续 16k s16le 段流；且是否安装待核 |
| A7 从 `/dev` 事件"推断"采音 | ⚠️ 只能推断状态，不能产生 pcm |
| **A8 只读订阅 `hb.json/seq/pcm mtime` + 把 A1 诊断树搬进 Float TUI** | ✅ **唯一正解** |

**结论**：重构 Float **不解决采音**，但让 Float 成为 A1 复发的最佳观察台（TUI 直显 `hb_age_s`、`seq` 双采样、pcm mtime）。A1 处置仍走 v19 B3.1/B3.2，需点头。

### 2.B 窗口与输入 —— 可解，但要三层窗口

见 §4 flags 全表与 §6 输入全谱。核心：**终端窗口 / 人物舞台窗口 / 装饰层窗口** 三套 `LayoutParams`，不是给单个窗口叠 flag。

### 2.C 渲染 —— 可解，走帧包不走 Cubism

Chrome 61 跑不了 Cubism 4/5 Web SDK，Cubism Native Core 仅 arm64 而 LX04 是 armeabi-v7a → **不引 SDK**。正解是 MI9 预渲染帧包 + Float 侧 `Canvas/TextureView` 播帧（v20 P2 形态），见 §7。

### 2.D 签名与生命周期 —— 可解，但 GPLv3 是硬约束

改 Float 源码 = 分发 GPLv3 衍生作品，须保留许可证、源码可得、同许可证；不能只丢二进制。[citation:29][citation:30] 签名必须与设备上 ZeroTermux/Termux 主端同源，否则插件调用被拒；versionCode 必须递增（v18 正是卡在这里），见 §8。

---

## 3 路线穷举 R1–R9

| 路线 | 描述 | 采音 | 穿透 | 真模型 | 代价 | 判定 |
|---|---|---|---|---|---|---|
| R1 最小 patch | 只给现有窗口加 `NOT_TOUCH_MODAL` + 一个小 ImageView | ❌ | ✅ | ⚠️ 静态图 | 小 | 可作 S3 影子跑 |
| **R2 双 View 分层** | TerminalView 调试台 + 新增 `HaruStageView` 舞台窗口 | ❌ | ✅ | ✅ 帧包 | 中 | ★ **推荐** |
| R3 完全替换 TerminalView | Float 变纯 Haru Stage，丢终端 | ❌ | ✅ | ✅ | 中 | 失去调试面，回滚难 |
| R4 独立 Haru APK + Float 仅调试 | 新包承载舞台 | ❌ | ✅ | ✅ | 大（新签名/新常驻） | 违「不新增常驻」 |
| R5 改造 ZeroTermux `FloatWindowsClickConfig` | 从本体入口注入舞台 | ❌ | ⚠️ | ⚠️ | 大（改 ZeroTermux 本体） | 红线外，不并入主线 |
| R6 X11/VNC 承载 | ZeroTermux X11 画 Haru | ❌ | ❌ | ✅ | 极大（1GB 跑不动） | 排除 |
| R7 WebView 108 替换 | 升级系统 WebView 跑官方 SDK | ❌ | ⚠️ | ✅ | 要动 boot 分区 | 红线外备选，单独人审 |
| R8 LiveWallpaper | 壁纸层画 Haru | ❌ | ✅ 天然 | ✅ | 大 | **演进终点**，排最后 |
| R9 只留 shim（v26 现状） | 纯脚本 TUI | ❌ | ❌ | ❌ | 零 | 保底，不解决本题 |

**R2 胜出理由**：TerminalView 保留 → 随时可 `probe/tui/http` 排查、可回滚、不新增独立进程；`HaruStageView` 作为**第二个窗口**由同一 `TermuxFloatService` 管理，进程数不变、Zygote 共享页不重复；两窗口共用 `haru_scale.json`，与 v17/v21 的尺度设计无缝衔接。

---

## 4 模块级穷举（8 组件 × 改/不改/风险）

| 组件 | 改动 | 风险 |
|---|---|---|
| `TermuxFloatService` | 增 `haruStageView` 字段、`addView/removeView` 生命周期、`onCreate/onDestroy` 对称 | 忘 `removeView` → 窗口泄漏；必须 try/finally |
| `TermuxFloatView` | **基本不动**（保留终端拖动/缩放/通知隐藏） | 改它会丢调试面 |
| **新增 `HaruStageView`** | `SurfaceView`/`TextureView` + Canvas 播帧 + `onTouchEvent` 命中 + Matrix | 新增 Native Heap；`HighFree 9312K` 一票否决放大档 |
| `WindowManager.LayoutParams` | 三套参数构建（§5） | `TYPE_APPLICATION_OVERLAY` 在 API27 需 `SYSTEM_ALERT_WINDOW` 授权 |
| `TermuxSession` / shell 环境 | **不动** | shim 仍在 Float 会话内 `exec`，不引框架 |
| 通知/最小化 | 增「隐藏舞台」项，与终端隐藏分离 | 状态不同步会留孤儿窗口 |
| `~/.termux/termux.float.properties` | 增 `haru.*` 扩展键（不改已有键） | 合并而非覆盖；`.bak_ZTFLOAT_*` 备份 |
| AndroidManifest / 权限 | 增 `SYSTEM_ALERT_WINDOW` 声明（若原包已有则只回读） | 签名一致 + versionCode 递增才允许安装 |

⚠️ 上述类名基于公开资料的通用结构推断，**未经真机 dex 反编译核实**；S1 必须先 `dumpsys package` / `unzip -l` / `dexdump` 类清单对账，patch 才能落地。

---

## 5 三套 `LayoutParams` 全表（API 27）

```
【W1 终端窗口】保留原 flags；不改，避免破坏拖动/缩放/键盘
【W2 人物舞台窗口】
  type   = TYPE_APPLICATION_OVERLAY            (API26+，API27 可用)
  flags  = FLAG_NOT_FOCUSABLE                 (不抢焦点/按键，隐含 NOT_TOUCH_MODAL)
         | FLAG_NOT_TOUCH_MODAL               (窗口外下穿)
         | FLAG_WATCH_OUTSIDE_TOUCH           (旁路感知"外面被点了"，只记不接管)
         | FLAG_LAYOUT_NO_LIMITS              (可选，贴边需要)
         | FLAG_HARDWARE_ACCELERATED          (可选，Canvas 帧)
  ✗ 禁止 FLAG_NOT_TOUCHABLE                  (否则 Haru 收不到点击)
  ✗ 禁止 FLAG_NOT_TOUCH_MODAL 缺失            (否则下层窗口收不到事件)
  width/height = WRAP_CONTENT，且 bounds 收缩到「人物包围盒 × haru_scale」
  x/y = DesktopGeom 可见段计算后的落脚点
【W3 装饰层（靴子/阴影/浮层）】
  flags = FLAG_NOT_FOCUSABLE | FLAG_NOT_TOUCHABLE | FLAG_NOT_TOUCH_MODAL
  → 完全不接收触摸，纯绘制；共用同一 transform:scale(haru_scale)
```

**三条铁律**（承 v22 C1/C3/C4）：
1. `onTouchEvent` 返回 false **不会下穿**（Android 先选窗口再派 View），下穿靠 `NOT_TOUCH_MODAL` + bounds 收缩。
2. `HOME/BACK/电源长按` 绝不进舞台窗口；`ACTION_OUTSIDE` 只旁路记事件。
3. 支付/密码/权限对话框命中 `OBSCURED`/`PARTIALLY_OBSCURED` → 自动把 W2 临时降成 `NOT_TOUCHABLE`，**播完当前 TTS 再降**，与黑名单跳过同源。

**HitArea 逆变换**：`haru_scale` 同时驱动 ① 帧 Matrix ② HitArea 坐标逆变换 ③ W2 bounds 三处同值；`updateViewLayout` 只在 scale **跨滞回带**时调，不是每次变化。单帧跳变 ≤0.3。

---

## 6 输入全谱与竞态（承 v22 C1/C4，落到 Float）

11 类事件 × 四态（接收/穿透/旁路/拒识）：`ACTION_DOWN/UP/MOVE/OUTSIDE`、长按拖动、双指缩放、HOME/BACK、电源长按、IME、旋转/分屏、锁屏/来电、触屏 barge-in、`/tap` 语义事件、设备 MQTT 事件。未登记事件默认**拒识并上报**。

14 类竞态里对重构最关键的 6 类：
- `updateViewLayout` 与 `ACTION_DOWN` 同帧 → bounds 与 Matrix **事务化**（先算完再一次性提交）
- 缩放动画中冻结人物区接收
- 播放期 `paused=true` → 触摸只排队不提交 `/dev`
- `BYE` 态清 scale 覆写，退出动作与续问窗不同时活
- 热加载切帧包时旧帧未释放 → 原子切 `.bak_HOT_*` + 回读 sha
- 并发会话写同一批文件 → 落地前先协调停手（micguard 被删、scenewatch 注入都是前例）

---

## 7 真模型渲染链路（v20 P2 形态平移到 Java）

```
MI9（唯一发布者/永久存储）
  moc3 参数 × 表情 × 口型三档 → 预渲染 spritesheet / WebP 帧序列
  → capsule_manifest_v2（8 entries 全带 size_bytes / shards / sha256 / scale_max / boot_follow）
  →【size_gate】先读 size_bytes → HighFree/MemAvailable 否决 → 才允许下差异
  → 分片 + 校验 + 原子切 + 回读 sha
LX04 Float/HaruStageView
  Canvas/TextureView 播帧；Matrix = haru_scale
  → /dev kind=hotload|scale|touch 上报（由 shim 转发，不新建事件源）
```

- `haru_scale.json` 唯一真值源；`first_frame_cache_mb = clamp(8×scale², 4, 64)`（面积律）、350ms 预测式预热、150MB 强清、LRU
- 口型三档 `ParamMouthOpenY` 与 scale **正交**，不相乘
- DEGRADE 五阶：空闲 12fps / 动作 30fps / 窗口隐藏停渲染；判据用「匿名页 + zram writes 速率 + HighFree」三判据带滞回
- `Expression` 与 F01..F08 大小写**在 MI9 生成侧对齐**；HitAreas 只用 Id/Name 不编 index
- `haru_core.js` 的 `HIPY/SHY/NECKY/HEADCY` 可作帧包围盒先验，但它是紧凑编码块 → **P2 是"翻译"还是"重写渲染器"仍未定案**，S1 必须读全文

---

## 8 签名、构建、灰度、回滚（承 v18 教训）

**GPLv3 硬约束**：改 Float 源码 = 衍生作品；保留 LICENSE、源码可得、同许可证，**不能只丢二进制**。[citation:29][citation:30]

**签名兼容**：F-Droid / Play 源不能混装；ZeroTermux 与 `com.termux.window` 签名兼容未盖章 → S1 `dumpsys package` 取 signatures 回读，不猜。[citation:35][citation:38]

**构建链**（与 `capsule/build_vosk.sh` 同构，MI9 侧执行，沙盒不编译）：
```
取源码（GitHub Contents API base64，禁 raw 域名）
→ 备份原包 com.termux.window.apk → .bak_FLOAT_<时刻>
→ aapt2 → javac(android.jar + 依赖 jar 显式 classpath) → d8 → zipalign → apksigner
→ 回读：证书 SHA-256 与旧包一致？versionCode > installed ？class 清单含 HaruStageView ？
→ 任一不满足 → 不装机（v18 正是 versionCode=40 被拦）
```

**A1 灰度五件**：签名一致 + versionCode 递增 + 原包备份 + 装完回读 + 一键回滚。
**四种影子跑**：① 只装不启 ② 只启 W3 装饰层 `NOT_TOUCHABLE` ③ 启 W2 但 `haru_scale=0.5` 静态帧 ④ 全量但 `kind=` 只上报不动作。
**五级回滚**：属性还原 → 停舞台窗口 → 停 W2 → 还原 `.bak_FLOAT_*` 原包 → `schema_ver` 兼容分支降级。

---

## 9 统一件在 Float 的落点（不另起炉灶）

| 统一件 | 落点 |
|---|---|
| `/dev` 单一事件源 | Float 只**上报** `kind=hotload/scale/touch/float_state`，不新建事件总线 |
| 能力目录 | 登记第 21 能力 `float_haru_stage`（8 字段齐全） |
| 统一预算仲裁器 | 增第 9 维 `float_stage_render`；与帧率/截屏/TTS 并发共用令牌桶 |
| schema registry | 第 14 schema `FLOAT_STAGE_CFG`；`capsule_manifest_v2` 沿用不改 |
| 事件账本 | `$HOME/ztfloat/events.jsonl` 仍是**本地 spool**；权威仍 `state/EVENTS.jsonl` |
| 连续对话 | Float 不接管话轮；`BYE`/lease/ECHO_ACK 仍在原链，TUI 只显示四态 |
| 虚拟世界 | 消费 `evo.json`/`interact.json`/`18917/world`，不反写 |
| 自主学习 | 只上报 `learn_events.jsonl`，不上线改权重 |
| boot 跟随 | `haru_scale` 驱动 α 渲染 / β 启动档 / γ 缓存预算；`lx_recover.sh` 启动只读一次写 `boot_profile`，`lxwatch` 巡检**不改** |

---

## 10 失败模式穷举（24 类，按层）

**窗口层 6**：`SYSTEM_ALERT_WINDOW` 未授权静默拒绝；`TYPE_APPLICATION_OVERLAY` 与 systemui ty=2006 冲突（gate 模块只压 systemui，不压 Float）；bounds 超屏被 clamp；`updateViewLayout` 抛 `IllegalArgumentException`（view 未 attached）；旋转后 x/y 失效；通知隐藏后 W2 未 remove 成孤儿。
**输入层 5**：`NOT_TOUCHABLE` 误加致 Haru 全哑；`NOT_TOUCH_MODAL` 缺失致下层全哑；`ACTION_OUTSIDE` 被误当点击；`filterTouchesWhenObscured` 底层拒收；HOME/BACK 被吞。
**渲染层 5**：帧包 sha 不符仍播；`size_gate` 被绕过拉进大包 OOM；`HighFree` 顶格放大档；纹理未释放 Native Heap 涨；`haru_core.js` 语义误判导致帧参数错。
**构建/签名层 4**：F-Droid/Play 签名混装；versionCode 未递增；依赖 jar 缺 classpath（重演 `build8.sh` 失败）；GPLv3 源码未随包。
**同步/并发层 4**：Float spool 被当权威；A/B 双发同一 `cmd_id`；`latest.json` 覆盖；并发会话抹掉 patch。

**每一类的处置统一为**：只读判据 → 最小可逆改动 → 复验 → 留回滚；`timeout ≠ 没执行`，unknown 不重放。

---

## 11 验收口径（事件级，清单绿灯 ≠ 画面绿灯）

- **窗口**：`dumpsys window` 回读 W1/W2/W3 三套 flags 与 bounds；`getevent` 验证「人物区收到、透明区下穿、HOME/BACK 不吞」；`OBSCURED` 成对+比例计数
- **渲染**：帧包 sha 回读、首字/首帧延迟 median/P95/P99、录屏 5min 无跳变 >0.3、DEGRADE 上下行滞回
- **P0 不挤占**：重构前后 `seq` 双采样、`hb_age_s`、`turn.jsonl` 新增、`say-ms tts=/play=` 无退化；A1 复发期间**不得**把 Float 当采音修复证据
- **同步**：新会话读 `step_index` 与 `ledger_offset` 单调不减；Float spool 行数只增、不写 `CHECKPOINT.json`
- **场景矩阵 ≥20 类**；replay 标 `replayed` 而非 `live`；UNKNOWN 区间永不排除

---

## 12 红线与明确排除

**红线**：不动 `4.py`/boot 层/Magisk 本体；不 `git push --force` 覆盖 Gitee master；不 force-stop 桌面与系统 App；不用 `workflow_dispatch`/raw 域名；不双发 A/B 同一 `cmd_id`；sensitive 只走 trusted、全灭 503 不降 anonymous；明文 TOKEN 不入库；B1 真人三距离基线前不动增益/阈值/模型/`LX_VAD_TAIL`；不新增 LX04 常驻进程；并发会话动同一批文件时先协调停手。

**明确排除**：Float 起 AudioRecord/第二 pcm 写者；Cubism 4/5 官方 SDK、Cubism Native Core(arm64)、离线数字人 SDK；引新框架；把 `haru_core.js` 当 Java 删；`sharedUserId` 强耦合；R5 改 ZeroTermux 本体、R7 动 boot 分区（红线外备选，单独人审）；把 `NOT_TOUCHABLE` 加到 W2；`drop_caches` 当方案；禁用 zram 不给替代；清单层 30/30 当画面绿灯。

---

## 13 S0–S9 依赖顺序（纸面，不发车）

```
S0 P2 读 CHECKPOINT/EVENTS（本轮已做）
S1 只读探针：com.termux.window 版本/签名/权限、dex 类清单、properties 现值、
   haru_core.js 全文、CapsuleView.java、双目录 diff -rq、cfg_hash        ← 全部待核
S2 三件套登记（能力目录/schema/仲裁器，纯文本，repo-only）
S3 影子跑 ①：只改 properties + W3 装饰层 NOT_TOUCHABLE，验零遮挡
S4 源码 patch：HaruStageView + 三套 LayoutParams + Manifest（MI9 编译，不装机）
S5 回读五件（签名/versionCode/class/权限/证书）→ 不过即停
S6 A1 灰度装包 + 影子跑 ②③④
S7 输入全谱 + OBSCURED 降级 + 20 类场景矩阵验收
S8 帧包热加载 + size_gate + haru_scale 三处同值
S9 事件级验收、skill.md 固化、账本折叠、断链自跑收尾
```

**互斥**：S4 源码 patch 与 S6 装机**不能同批**；A1 采音诊断树（需点头）**始终优先于** S3 之后任何动作。

---

## 14 交付文件与同步

| 文件 | 内容 |
|---|---|
| 本报告 | 穷举主体 |
| `TermuxFloatView_Haru_patch.md` | 源码级 diff 设计（类名标待核） |
| `HaruOverlayParams.java` | 三套 LayoutParams / Matrix / HitArea 逆变换参考片段（API27） |
| `build_float_haru.sh` | 构建+灰度+回滚骨架（不执行） |

已按 ENTRY v2 契约追加 `state/EVENTS.jsonl` seq=30、折叠 `state/CHECKPOINT.json` 到 v27，`design_index` 原为字符串 → 用 `design_index_v27_files` 记录，不覆盖旧字段。

---

## 15 如实说明

本轮**纯纸面穷举 + 文件产出**：未发真机探针、未连真机、未编译、未装机、未改配置/进程/路由，没重放。真机事实沿用 v18/v23/v24/v25/v26 台账；外部 ZeroTermux / Termux:Float / WindowManager 资料均 [他源公开资料]，**未在本项目真机验证**。所有类名、flags 组合、构建链、影子跑档位均 [设计态]，S1 探针未跑一条。

`user_doc` 全批「资源解析服务请求失败」仍是整条通道不可用，不作证据。两枚令牌仍明文在会话/ENTRY v2，闭环稳定后建议轮换。
