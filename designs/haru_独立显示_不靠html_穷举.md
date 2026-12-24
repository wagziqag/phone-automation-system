# haru 人物模型「独立显示、不靠 html」穷举分析
（接 CHECKPOINT `ckpt_20261224_145x_v19`，step=10 / offset=21｜2026-12-24 纸面分析）

> 本轮**纯纸面**：未发探针、未连真机、未编译、未装机、未改配置/进程。
> 真机锚点：v18 编译回执、v17 热加载/尺度稿、v9/v12/v19 台账；新增判断全标 [设计态]/[待核]。

---

## 0 结论先行

**能，但"独立显示"有三种含义，代价差一个数量级：**

| 维度 | 能否做到 | 判定 |
|---|---|---|
| **渲染独立**（不靠 WebView/Chrome 61） | ✅ **可做到** | 走 P2 原生 View + MI9 预渲染帧包 |
| **载体独立**（不靠 capsule 进程/APK） | ❌ **不建议** | 断 P0、违红线、PSS 重复共享页 |
| **资源独立**（不靠热加载清单） | ❌ **反而更依赖** | 帧包比 moc3 更需 `size_gate`/manifest v2 |

**最反直觉的一句**：「不靠 html」**不等于更独立**，只是把依赖从 `Chrome 61 + haru.html` 换成 `build_vosk.sh A1 灰度 + MI9 帧工厂 + manifest v2`。而且当前所有已设计的热加载/尺度/boot 跟随都建在 HTML 侧（v17 的 `haru_scale.json`、α transform、H1~H3 通道），换底座要整体迁移一遍。

---

## 1 硬约束（全部既有盖章）

| 约束 | 事实 |
|---|---|
| 模型格式 | `model3.json` + `moc3` + `textures`；**Cubism 4 系二进制**；`cdi3.json` 不存在；HitAreas 只有 Id/Name **无 index**；7 Expressions 与 F01..F08 大小写不符；`Groups.LipSync=ParamMouthOpenY` |
| SDK | **离线数字人 SDK 仅 arm64 禁入**；LX04 = `armeabi-v7a` 32 位 → **官方 Cubism Native Core 不可用** |
| WebView | Chrome 61：Cubism 4/5 官方 Web SDK、可选链、顶层 await 一律不可用；现用 ES5 + XHR |
| 页面资产 | `/sdcard/.../files/` 有 `haru.html` + `haru_core.js` + `l2d.on`/`l2d.mouth` + `interact.json`/`intent.txt`/`hud.state`/`bg/` + 11 个 `.bak_*`；`www/` 仅 5 项 |
| Java 侧 | `capsule/src/com/lx04/capsule/` 已有 **`CapsuleView.java`**、`AtomicJson.java`、`VersionStore.java`、`EarGate.java`、`LauncherCmd.java`、`Bridge.j…`；`build_vosk.sh` 编译 214 classes，验 5 类（RecServer/RecProbe/DesktopActivity/FaceActivity/CapsuleAccessibilityService） |
| 内存 | capsule PSS ≈130MB；**Dalvik Size 131072K / Alloc 3123K**（ART 预留省不掉）、Native Heap ≈40MB、WebView/纹理；`HighFree 7512K` 32 位 highmem 顶格 |
| 状态 | `l2d.on=0`、`LXVoice` 无定义、`AUTO_MUTE=true`；`versionName=40-carrier-hotload` 但 dex 仍含 `VoskBridge` → **命名漂移，载体化未落地** |
| 红线 | 算力/存储全在 MI9，LX04 只采集/渲染/执行/上报；不新增常驻进程/窗口/框架；改 APK 走 `build_vosk.sh` A1 灰度（签名一致 + versionCode 递增 + 原包备份 + 装完回读 + 一键回滚）；**沙盒不编译 APK**；不动 `4.py`/boot 层/Magisk 本体 |
| P0 | **A1 采音停更处置仍最高优先**；`/dev` 活着 ≠ 采音活着 |

**关键待核**：`haru_core.js` 内部实现**未取**。它能在 Chrome 61 上显示 `model3.json` 模型，说明不是官方 Cubism 4 SDK —— 可能是自研轻量变形/部件变换渲染器，也可能已经是帧序列/贴图。这一条决定 P2 是"重写渲染器"还是"把现成 JS 逻辑翻译成 Java"，**不臆断**。

---

## 2 路线穷举（按独立度递增，7 案）

### P0 保持现状（HTML 容器）
`haru.html` + `haru_core.js` + `worldPoll 2000ms` + `__OB` + H1~H3 热加载。
✅ 最稳，v17 全部设计直接可用。❌ 不是"不靠 html"。

### P1 「无页面 UI，但仍 WebView」
前面《重设计 html 只留 haru 模型交互联动》即此案：删桌面/启动器/状态栏，只留透明 WebView 画人物。
✅ 零编译、Chrome 61 兼容、ES5/XHR。❌ **仍是 html**，只是瘦身，不算独立。

### P2 ★ 原生 View + MI9 预渲染帧包（唯一真正可行的"不靠 html"）
```
MI9（唯一生成者/永久存储）
  moc3 参数 × 表情 × 口型三档 × 动作 → 预渲染 spritesheet / WebP 帧序列
  → capsule_manifest_v2_size.json（size_bytes / scale_max / shards / sha256）
  → 局域网 A 通道（worldPoll 轮询 / /dev kind=hotload 通知）
       ↓
LX04 capsule 进程内：CapsuleView.java 改 TextureView/SurfaceView + Canvas 播帧
  → 原生 Matrix 做 scale（boot 跟随 α 层）
  → Java 侧坐标映射做 HitArea 逆变换
  → /dev kind=hotload|scale 上报
```
**为什么成立**：
- 绕开 Chrome 61 与 Cubism Native SDK 双禁区；**不引新框架**（Canvas 是 Android 原生）
- 完全符合「LX04 不生成素材、只渲染执行上报」与「资源永久在 MI9」
- `CapsuleView.java` 已存在 → 不是从零加组件
- 直接接 v17 的 **`size_gate`（先读 `size_bytes` 再下载）**、8MB 首帧/`clamp(8×s²,4,64)`/350ms 预热/150MB 强清
- `ParamMouthOpenY` 变成"帧索引选择"，与 scale 仍正交（v17 α3）
- boot 跟随从 CSS transform 变成**原生 Matrix**，`watch.log [recover] boot_profile` 契约不变

**代价（必须认）**：
1. **要改 APK** → `build_vosk.sh` A1 灰度，且 **versionCode 必须先递增**（v18 正是卡在这里）
2. 丢掉 JS 侧 `worldPoll`/`__OB`/H1~H3 现成链路，要在 Java 侧重建等价消费
3. **帧包体积 >> moc3** → `size_gate`/分片/DEGRADE 滞回从"优化项"变成"生存前提"；`HighFree 7512K` 一票否决更常触发
4. 新增 Native Heap 占用（SurfaceView/GLES 上下文），capsule 已 40MB；**省不掉 ART 128MB 预留**
5. 失去"业务变更不改 APK"的载体化目标一半收益（渲染逻辑进 Java 了）

### P3 原生 GLES + 自研 moc3 解析
❌ **基本不可行**：Cubism 4 `moc3` 是未公开二进制格式，必须靠官方 Core；官方 Native Core arm64 禁入；1GB 上自研网格变形/蒙皮无收益。

### P4 独立 overlay 窗口 / LiveWallpaper
需 P2 做底座。与**零遮挡迁移目标**方向相反；`lx04-overlay-gate` 模块已在；新 Surface = `HighFree` 更紧；LiveWallpaper 前面就排在"最后做"。
⚠️ 可作 P2 之后的演进，**不并入主线**。

### P5 独立进程 / 独立 APK
❌ **排除**：Zygote 共享页重复 → PSS 短期上涨（`PSS 130643 vs Uss 118192` 差 12451K 是共享页证据）；前台栈、`VoiceService`(写 12 段 pcm)、`CtlServer`(18911/18916/18917)、`CapsuleAccessibilityService` 全在 capsule 里 → 拆出去**直接断 P0**；且违「不新增常驻进程」。

### P6 升级 WebView 到 108 版
前面已标**红线外备选**：要导出 `boot/nvram/proinfo/seccfg`、打 Magisk 补丁、解锁启动锁，与「不动 boot 层/Magisk 本体」冲突；且**仍是 html**，不回答本问。
→ 记录为「若未来必须上官方 Cubism Web SDK，单独人审 + 完整分区备份 + 关 OTA」。

### P7 投屏到外部显示（MI9 虚拟屏 → LX04）
`18911/play` 只吃 16k 单声道 wav、`18917/dump` 非显示通道 → ❌ 不可行；仅作"世界联动"另一形态记录。

---

## 3 三个"独立"维度的交叉表

| | P1 瘦 html | **P2 原生帧** | P4 overlay | P5 独立进程 |
|---|---|---|---|---|
| 不靠 Chrome 61 | ❌ | ✅ | ✅ | ✅ |
| 不靠 capsule | ❌ | ❌ | ❌ | ✅(但断P0) |
| 不靠热加载清单 | ❌ | ❌(更依赖) | ❌ | ❌ |
| 需改 APK / 递增 versionCode | 否 | **是** | 是 | 是 |
| 新增常驻 | 0 | 0 | 可能 | ❌ |
| 符合「MI9 生成、LX04 渲染」 | ✅ | ✅✅ | ✅ | ⚠️ |

**结论**：只有 P2 同时满足「渲染独立 + 不违红线 + 不新增常驻」；它是把 v17 热加载体系**从 JS 侧平移到 Java 侧**，不是推翻。

---

## 4 与既有设计的映射（不重新发明）

| 既有件 | P2 后落点 |
|---|---|
| `capsule_manifest_v2_size.json` | 帧包 entry 带 `size_bytes`/`shards`/`scale_max` |
| `size_gate`（第 17 能力） | 帧包**先判后拉**，`HighFree`/`MemAvailable` 否决 |
| `haru_scale.json`（P1 真值源） | 页面算 → 原生 `Matrix`，`watch.log [recover]` 契约不变 |
| α 共用 transform + HitArea 逆变换 | Java `Matrix.mapPoints()` 逆变换，`hitByName` 仍只用 Id/Name |
| γ `clamp(8×s²,4,64)` / 350ms 预热 | 帧缓存预算，参数仍 `null` 待 B1 定标 |
| β `lx_recover.sh` 只读一次 | 不变；`lxwatch` 12s 巡检仍不改尺度 |
| `/dev` 单一事件源 | `kind=hotload/scale` 上报，从 Java 侧发 |
| 能力目录 / 预算仲裁器 / schema registry | 登记第 18 能力 `native_frame_render`、第 11 schema `FRAME_PACK`（[设计态]） |
| A1 灰度硬规则 | 签名一致（`CN=lx04` `184d34ec…596`）+ **versionCode 递增** + 备份 + 回读 + 回滚 |

---

## 5 竞态与门禁（P2 特有）

- 帧包热加载中用户说话 → 不触发 TTS、不占 `TTS_ONE`、不开续问窗（P0 优先）
- 播放期 `paused=true` 收到 manifest → 只排队不切帧，播完按 `ttl_ms` 判过期
- 缩放中 `/tap` → Java 侧坐标映射与 `trace_id` 合并，局部覆写受 `scale_max` 夹逼
- `BYE`/lease 退出 → 清局部覆写，`boot_profile` 不重写
- 断网 / 18901 503 → 沿用旧已校验帧包 + DEGRADE 降档；恢复以 MI9 快照对账；sensitive 只走 trusted
- `msg_id` 重放 60s 去重；`/dev seq` 是每进程计数器**不作绝对值**
- 双目录单向发布 + 回读 sha，不符拒启并 `.bak_HOT_*` 还原
- 并发会话在动同一批文件 → 落地前协调停手（v18 已实证 PRE2 cancelled、latest 被覆盖）

---

## 6 落地顺序 S0→S7（改动+备份+回滚，等点头）

| 步 | 动作 | 判据 |
|---|---|---|
| **S0** | **A1 采音停更处置**（v19 B3.1 九探针 → B3.2 梯度） | `seq` 重新递增、`hb.json` mtime 更新 |
| **S1** | 只读探：`haru_core.js` 内部实现、`CapsuleView.java` 内容、moc3/textures 落盘子目录、dex 全类清单、双目录 `diff -rq`、`cfg_hash` | 判 P2 是"翻译 JS"还是"重写渲染器" |
| **S2** | 零编译：第 18 能力 / 第 11 schema 登记；v2 manifest 加 `FRAME_PACK` entry；`WRITERS.json`/`index_by_mark.json`（v19 B2/B6） | 三件套回读一致 |
| **S3** | **MI9 影子跑**：生成一小段帧包推 manifest，LX04 不动 | `size_bytes`/sha/scale_max 三处一致、`published_at` 标时刻 |
| **S4** | `CapsuleView.java` 原生帧消费（先影子 View，不替换现渲染） | 帧序与口型三档对齐、单帧跳变 ≤0.3 |
| **S5** | 递增 `VERSION` → `build_vosk.sh` 重编 → A1 灰度装 | **签名一致 + versionCode 递增 + 原包备份 + 装完回读 + 一键回滚** |
| **S6** | α/β/γ 平移：原生 Matrix、HitArea 逆变换、`boot_profile`、面积律缓存 | 三处**同一时刻同值** |
| **S7** | 事件级验收 + `skill.md` 固化 + 台账折叠 | 见 §7 |

**回滚**：`.bak_HOT_*`/`.bak_SCALE_*`/`capsule_v23_prebuild_1798093872.apk`/`capsule_v23_orig.apk` 四级；`build/` 可 `rm -rf`；参数置 `null` 回退既有档；**不重放**已执行命令（`timeout ≠ 没执行`）。

---

## 7 验收判据（事件级，非清单绿灯）
1. 无 WebView 依赖：卸载/停用 `haru.html` 后人物仍显示，`/dev kind=hotload` `seq` 递增
2. 帧包 `size_gate` 生效：`HighFree` 低时**零下载**、`/dev` 上报拒绝原因
3. 原生 Matrix + `watch.log [recover] boot_profile` + 首帧缓存预算三处同值
4. HitArea 命中随缩放仍准；口型三档与 scale 正交；≤3 图层；录屏 5min 单帧跳变 ≤0.3
5. 连续对话不受影响：无新增 `say-dead`、无 `follow-echo` 误判、无告别语自激
6. 5 个 python 常驻不变、**不新增第 6 常驻**；PSS 斜率收敛
7. 场景矩阵 + 尾延迟 median/P95/P99 + 只读 replay 标 `replayed` 而非 `live`；UNKNOWN 区间永不排除
8. **清单层绿灯 ≠ 画面绿灯**

---

## 8 明确排除
官方 Cubism 4/5 Web SDK（Chrome 61 不可用）；Cubism Native Core（arm64 禁入）；自研 moc3 解析；独立进程/独立 APK；新增常驻/窗口/框架；`force-stop capsule`/桌面；升级 WebView 108（红线外备选需单独人审）；把帧包缓存落 `/sdcard` 历史；`tts/cache` 与首帧缓存混算；每图层各自硬编码 px；不递增 versionCode 就装包；并发会话归属未裁时落地设备改动；不动 `4.py`/boot 层/Magisk 本体；不用 `workflow_dispatch`/raw 域名。

---

## 9 如实说明 / 待核
- 本轮**纯纸面分析**：未发探针、未连真机、未编译、未装机、未改配置/进程；三件套本体未修改，登记项仅 [设计态]。
- **最关键待核**：`haru_core.js` 内部实现（决定 P2 是翻译还是重写）、`CapsuleView.java` 内容、moc3/textures 落盘子目录、dex 全类清单、`cfg_hash` 现值、双目录 `diff -rq` —— **本轮一条未取，不臆断**。
- `FaceActivity` 前台口径冲突、`haru_ctl.py` 归属、停更根因（v19 B3.1 九探针未跑）、`hb.ts` 与 mtime 口径均待核。
- 资源解析服务整条通道不可用，任何 URL 解析结果不作证据。
- 两枚令牌仍明文，闭环稳定后建议轮换。
