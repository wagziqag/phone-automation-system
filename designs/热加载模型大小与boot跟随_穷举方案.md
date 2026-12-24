# 热加载自定义模型大小 + boot 跟随 · 穷举方案 v1
（接 ENTRY v2 / CHECKPOINT `ckpt_20261224_135x_v16`，step=10 / offset=18｜2026-12-24 纸面穷举）

> 本轮**纯纸面穷举**：未发探针、未连真机、未编译 APK、未装包、未改配置/进程。
> 承接两份 [设计态] 稿：`designs/capsule_carrier_v1.md`（载体化/热加载）+ `boot与haru尺度联动_详细分析.md`（haru_scale 单一真值源）。
> 真机事实沿用 V7A/V7B/V7C + 2026-12-24 01:2x/13:1x/13:3x 回执 + v9/v12 台账；新增项全标 [设计态]/[待定标]/[待核]。
> 落地按 ENTRY v2 §5 等点头；改 APK 走 `build8.sh` A1 灰度三件套。

---

## 0 结论先行

「大小」在这套系统里是**四个不同的量**，先拆开才不会设计错：

| 记号 | 含义 | 单位 | 谁该定 |
|---|---|---|---|
| **S₁ 资源体积** | moc3/textures/expressions 包多大 | byte | **MI9 生成侧**（永久存储），LX04 只 LRU |
| **S₂ 渲染尺度** | 人物画多大 | 无量纲 `haru_scale` | 页面由 `sceneBias` + 仲裁器推，**manifest 只给上限** |
| **S₃ 视口占空** | 贴边/遮挡/落脚后可见几何 | px @800×480 | `DesktopGeom` 可见段计算 |
| **S₄ 预算档** | 首帧缓存/帧率/并发 | MB / fps | 统一预算仲裁器，`HighFree` 一票否决 |

**boot 跟随**本质不是"给 boot 加 size 参数"，而是 **S₂ 一个权威标量 → α/β/γ 三个只读消费者**（见 §4）。`capsule_manifest_v1.json` 现有 8 entries 只管「哪份资源」，**没有 size/scale/boot 键**（P2 实测）→ 本轮补 `capsule_manifest_v2_size.json` 作为格式演进样例 [设计态]，**不改 v1**。

---

## 1 L0 语义与约束基线（全部既有盖章事实）

### 1.1 硬约束
- **Chrome 61 / WebView**：ES5、XHR；Cubism 4/5 官方 SDK、可选链、顶层 await、CSS 自定义属性/容器查询**一律不可用** → 缩放只能 `transform:scale()` / canvas `drawImage(dw*s,dh*s)`，热加载只能 XHR + `<script src=?v=N>` + reload，**不引框架**
- **model3.json**：`Version`/`FileReferences` 顶层；**HitAreas 只有 Id/Name 无 index**；`cdi3.json` 不存在；`Groups.LipSync=ParamMouthOpenY`；7 Expressions 指向 F01..F08 与真机文件名**大小写不符**（须在 MI9 生成侧对齐）
- **目录**：页面侧 `/sdcard/Android/data/com.lx04.capsule/files/` 有 `haru.html`/`haru_core.js`/`l2d.on`/`l2d.mouth`/`interact.json`/`intent.txt`/`hud.state`/`hud.dbg`/`evo.json`/`bg/`/`desktop_v3.html` + **11 个 `.bak_*`**；注入侧 `www/` 仅 5 项；`$D/haru/` 不存在 → **双目录单向发布 + 回读 sha**
- **热更通道**：H1 `world.json/evo.json → 18917/world → worldPoll(2000ms 已落地值)`；H2 `res/out.json → __OB`（中文 `ensure_ascii=False`+UTF-8）；H3 `world_*.js`/`ctl.js` 版本号 reload；H4 `.lxp` **零实体**
- **内存**：`HighFree 7512K`（32 位 highmem 顶格）、`MemAvailable` 虚高靠 Cached、`swappiness=100`、`LMK minfree 全 0`、zram 压缩率瞬时 58.6%；capsule PSS `151812K→136934K` **波动非泄漏**；ART `Size 131072K/Alloc 3123K`、Native Heap ≈40MB
- **红线**：资源/存档永久 MI9，LX04 只留 LRU（8MB 首帧 / 150MB 强清）；不新增常驻进程/窗口/框架；`B1` 三距离基线前不动增益/阈值/模型/`LX_VAD_TAIL`；零遮挡是迁移目标不得谎报
- **当前 P0**：`hb.json`/`seg`/`seq` 自 **12:07:44 停更**；Mux 应然 `OPEN/OPEN/Digital MIC` 已满足；`/dev` 活着但**是每进程计数器**（重启重置）；**`/dev` 活着 ≠ 采音活着**；`haru_ctl.py`(95行, PPid=1) 并发注入第 6 常驻待裁决

### 1.2 三件套现状（`landed_repo_only` 未接运行链）
catalog **14 条** × 8 字段 / arbiter **6 维** / registry **7 schema**；上两轮纸面提到的第 8/9 schema、第 15/16 能力、第 7/8 仲裁维**均未落三件套文件**，仅在设计稿里。

---

## 2 L1 穷举：S₂ 渲染尺度「真值源」放哪（7 案）

| # | 方案 | 触发 | 冲突裁决 | 代价/判定 |
|---|---|---|---|---|
| **P1** | **独立 `haru_scale.json`（上轮定案）** | `worldPoll` tick 或 `/dev kind=scale` | 与 manifest 的 `ver` **正交**：manifest 管"哪份资源"，scale 管"演出多大" | ★ 推荐主案；单向 MI9→页面→boot 只读；`/dev kind=scale` 带 `msg_id` 60s 去重 |
| P2 | **manifest 内嵌 `render_scale` 字段** | manifest `ver+1` | 与资源版本绑死，换资源=换尺度 | 可用作**默认值/上限**，不作运行时值；本轮 v2 样例采用「manifest 给 `scale_max`，运行时值在 haru_scale.json」 |
| P3 | **`sceneBias` 直接派生** | `world.json` 更新 | 与 `evo/gen` 活计数器同层，易被误当常量 | 仅作 P1 的**输入之一**，不直接当尺度 |
| P4 | **用户交互局部覆写**（戳/拖/双指） | `/tap`、`/dev kind=tap` | 不得反写 MI9 权威 | 会话内临时偏置，随 `BYE`/lease 清空；受 P1 的 `scale_max` 夹逼 |
| P5 | **`MemAvailable`/`HighFree` 自适应** | 仲裁器降档 | 与 P1 冲突时**一票否决放大** | 不是真值源，是 P1 的**门禁**；防止 1GB 上放大档 OOM |
| P6 | **`DesktopGeom` 可见段反推** | 窗口/贴边/遮挡变化 | 与 P1 相乘得到 S₃ | 贴边深24%/浅8%、落脚权重、四角安全区；产出 S₃ 不产出 S₂ |
| P7 | **APK 内硬编码 / 容器查询 / CSS 变量** | — | — | ❌ **排除**：Chrome 61 不支持，且违背"业务变更不改 APK"的载体化目标 |

**仲裁规则（[设计态]）**：
```
haru_scale_req = f(sceneBias, P4 局部覆写, P6 几何)          // 页面算
haru_scale     = clamp(haru_scale_req, scale_min, scale_max)  // manifest 给上下限
               → 再经 BUDGET_ARBITER 第7维 haru_scale 门禁    // HighFree/MemAvailable 否决
               → 写 haru_scale.json + /dev kind=scale
```
**绝不双写**：manifest 不写运行时 scale，`haru_scale.json` 不写资源版本；二者靠 `trace_id` 关联，不互相覆盖。

---

## 3 L2 穷举：S₁ 热加载包体积治理（12 案）

| # | 方案 | 落点 | 判定 |
|---|---|---|---|
| 1 | **MI9 侧降采样/纹理压缩后发布** | MI9 工厂 | ★ 首推；把体积问题消灭在生成侧，LX04 不参与 |
| 2 | **`sha256` 差异比对，只下变化 entry** | CarrierRuntime | 已有契约；避免整包重下 |
| 3 | **大资源分片 + base64（H3 版本号）** | manifest `shards[]` | 对齐 relay「每片各写各文件再 cat」血泪；防 3 worker 并行截断 |
| 4 | **LRU 首帧缓存 `clamp(8×s²,4,64)`** | γ 层 | 面积律，对齐 8MB(4–64) 既有档；**参数待 B1 定标** |
| 5 | **150MB 强清阈值 + `ttl_ms` 过期** | 页面侧 | 守「LX04 只留 LRU」红线；`tts/cache 8.2M` 与首帧缓存**分开记账** |
| 6 | **预测式预热 350ms 解码下一段首帧** | γ 层 | 与 `PREWARM_TIME` 同构；不随 scale 变（沿用 350） |
| 7 | **原子切 `.bak_HOT_<时刻>` + 回读 sha** | 双目录 | 沿用现成 11 个 `.bak_*` 习惯；`cfg_hash` 不符拒启 |
| 8 | **`schema_ver` 兼容分支 + 不崩溃** | registry 第9 schema | 不匹配走兼容分支并上报，**禁止当成「从头执行」** |
| 9 | **`msg_id` 60s 去重 / `cmd_id`≠`req_id`≠`msg_id`** | `/dev` | 防同一次推送被两个消费者各切一次 |
| 10 | **DEGRADE 五阶 + 上下行双向滞回** | 仲裁器 | 防"体积一大就降、一降又升"振荡 |
| 11 | **只发 `size_bytes` 元数据先决策再下体** | manifest v2 | 页面先读 S₁ 决定"要不要拉"，避免拉进来才被 HighFree 否决 |
| 12 | **URL 内容 / 整包常驻 / 缓存落到 `/sdcard` 历史** | — | ❌ **排除**：违存储红线与"不持久化原始资源" |

**关键新案（11）**：manifest v2 里每个 haru_model entry 带 `size_bytes`，CarrierRuntime **先做预算门禁再下载**——这是把「热加载自定义模型大小」从"事后 OOM"变成"事前拒拉"的最小改动。

---

## 4 L3 穷举：boot 跟随的三消费者（α/β/γ 全展开）

### 4.1 α 渲染层（靴子/脚底阴影/底座/启动浮层）
| 案 | 做法 | 判定 |
|---|---|---|
| α1 | **共用同一 `transform:scale(haru_scale)` 节点** | ★ 主案；`boot_layer_px = BASE_px × haru_scale`；ES5 老写法 |
| α2 | **HitArea 命中坐标乘逆变换** | ★ 必带（最易漏）；`hitByName` 仍只用 Id/Name，**不编 index** |
| α3 | 口型 `ParamMouthOpenY` 与 scale **正交解耦** | 参数值 ≠ 几何变换，禁相乘 |
| α4 | 弹簧/落地压缩用时间积分 | 2–3 段、无物理引擎无额外计时器 |
| α5 | ≤3 图层 + 单帧跳变 ≤0.3 | 已有验收判据；`AUTO_MUTE`/`LXVoice` 未补齐前视觉验收是假阴性 |
| α6 | 每图层各自硬编码 px | ❌ 排除（正是错位来源） |

### 4.2 γ 启动预算层
| 案 | 做法 | 判定 |
|---|---|---|
| γ1 | `first_frame_cache_mb = clamp(8×s²,4,64)` | 面积律；参数 `null` 进 `parameters_to_calibrate` |
| γ2 | `render_fps` idle12/active30 → 按 `MemAvailable` 降档 | 与 DEGRADE 五阶共用 |
| γ3 | 预热 350ms 固定、不随 scale | 沿用既有 |
| γ4 | 第 8 维 `hotload_bandwidth` 与第 7 维 `haru_scale` **共用同一令牌桶** | 不许每链私有预算 |
| γ5 | `HighFree`/`MemAvailable` 一票否决放大档 + 滞回 | 1GB/32 位硬约束 |
| γ6 | 把 `tts/cache` 当首帧缓存一起算 | ❌ 排除（口径混） |

### 4.3 β 自启轨
| 案 | 做法 | 判定 |
|---|---|---|
| β1 | `lx_recover.sh` 启动**只读一次** `haru_scale.json` → 写 `boot_profile` 到 `watch.log [recover]` 行 | ★ 主案 |
| β2 | `lxwatch` 12s 巡检**只读消费、不改尺度** | 防与 `worldPoll 2s` / `/dev` 打架、重演轮询并存抖动 |
| β3 | 双轨 `99-lxvoice.sh`(v10) + `60-lx-voice.sh`(sleep25) 幂等不变 | Magisk service.d 偶发不执行，②必须有 |
| β4 | `lx_boot.sh` 人工兜底同规只读 | 不加新入口 |
| β5 | `haru_ctl.py` 纳入跟随 | ❌ 排除（第6常驻、归属未裁决，先协调停手） |
| β6 | 巡检周期里改 scale / 新增常驻 sh | ❌ 排除 |

### 4.4 三处一致性判据
`haru_scale.json` 值、`watch.log [recover] boot_profile`、页面 transform/缓存预算 **同一时刻同值**；靠 `trace_id` 关联，不靠"各读各的文件自己算"。

---

## 5 L4 穷举：切换时序与竞态（14 类）

| 竞态 | 处置 |
|---|---|
| 热加载中用户说话 | 热加载不触发 TTS、不占 `TTS_ONE`、不开续问窗；P0 优先 |
| 播放期 `paused=true` 收到 manifest | 只排队不切流；播完按 `ttl_ms` 判是否过期 |
| 缩放中 `/tap` | P4 局部覆写受 `scale_max` 夹逼；`/dev` 事件带 `trace_id` 合并 |
| `BYE`/lease 退出态收到 scale | 局部覆写随退出清空；`boot_profile` 不重写 |
| 断网 / 18901 503 | 沿用旧已校验资源 + DEGRADE 降档；恢复以 MI9 快照对账；sensitive 只走 trusted |
| manifest `ver` 回退 | 比对 `published_at` + `cfg_hash`，拒旧 ver 覆盖；走兼容分支 |
| `schema_ver` 不匹配 | 兼容分支上报，**禁止当成从头执行** |
| `msg_id` 重放两次 | 60s 去重只切一次 |
| 双目录漂移 | 单向发布 + 回读 sha；不符拒启并 `.bak_HOT_*` 还原 |
| `cfg_hash` 不符 | 拒启；`build8.sh` A1 灰度一键回滚 |
| `/dev` 重启计数器归零 | 不拿 `seq` 当绝对值；用 `trace_id`/`msg_id` 判重 |
| 并发会话动同一批文件 | 落地前协调停手（micguard 被删、scenewatch/haru_ctl 注入都是前例） |
| `HighFree` 突然掉 | 仲裁器否决放大 + 强清 LRU，带滞回 |
| 大资源拉一半失败 | 原子切不生效，旧资源继续渲染；`/dev kind=hotload` 记失败不上报成功 |

---

## 6 L5 穷举：通道、门禁与登记

### 6.1 推送通道（选一为主）
| 通道 | 判定 |
|---|---|
| **A manifest 轮询**（复用 `worldPoll 2000ms`/H1-H3） | ★ 主；零新增常驻 |
| B `/dev kind=hotload` 通知 | 优化通知，不替代拉 |
| C MQTT 1883 复用现有 agent | **LX04 无独立 client_id**，禁新建常驻 |
| D adb push / 8022 | **仅回滚/灰度** |
| E 18901 网关 / F Gitee 三字段队列 | ❌ 禁止塞资源/实时切换 |

### 6.2 三件套登记（[设计态]，本轮仍只落设计稿）
- `SCHEMA_REGISTRY`：第 8 `HARU_SCALE`、第 9 `CAPSULE_MANIFEST`、**第 10 `HOTLOAD_SIZE_POLICY`**（`size_bytes`/`scale_max`/`size_min`/`boot_profile`/`ttl_ms`）
- `CAPABILITY_CATALOG`：第 15 `haru_scale_sync`、第 16 `hotload_runtime`、**第 17 `size_gate`**（8 字段：触发=manifest entry 带 `size_bytes` / 输入=S₁+HighFree+MemAvailable / 输出=allow|deny+降档 / 延迟预算=`null` 待 B1 / 失败态=沿用旧资源+`/dev` 上报 / 权限档=A0 / 可撤销性=可 / 观测点=`/dev kind=hotload`）
- `BUDGET_ARBITER`：第 7 `haru_scale`、第 8 `hotload_bandwidth`；`parameters_to_calibrate` 全 `null`
- `CHECKPOINT.contract.design_index`、`EVENTS.jsonl` 追加 `kind=result`，折叠 `verify`/`ledger_offset`

### 6.3 门禁顺序（不可换序）
```
读 manifest(size_bytes, scale_max)
 → size_gate 先判（HighFree/MemAvailable 否决）
 → 才下差异 → sha 校验 → 原子切 → 回读
 → 算 haru_scale → /dev kind=scale
 → α/β/γ 三处只读消费
```

---

## 7 L6 推荐组合与互斥关系

**最小可行组合（[设计态]）**：
`P1(独立 haru_scale.json)` + `P2(manifest 给 scale_max/size_bytes)` + `P5 门禁` + `L2-11 先判后拉` + `α1/α2/α3` + `γ1/γ4/γ5` + `β1/β2` + `A 主通道`。

**互斥**：
- P7(APK 硬编码) 与载体化目标互斥
- manifest `ver` 与 `haru_scale` 运行时值**不互相写**
- β2(巡检不改) 与 β6(巡检改) 互斥
- `hotload` 与 `TTS_ONE`/续问窗**正交不抢**
- 第 7/8 仲裁维必须**共用同一令牌桶**，不许私有预算

**交叉才成立的新能力**：
1. `size_gate × γ1 面积律` → 事前拒拉，不再"拉进来才 OOM"
2. `P1 × α2 逆变换` → 缩放后 HitArea 命中仍准
3. `P6 DesktopGeom × γ5` → 贴边/遮挡时自动降档
4. `β1 [recover] 行 × CHECKPOINT` → 启动档位可跨会话对账
5. `manifest v2 × .lxp 实体化` → 把零实体的增量包用清单正式收编

---

## 8 L7 落地顺序 S0→S8（改动+备份+回滚，等点头）

| 步 | 动作 | 判据 |
|---|---|---|
| **S0** | 按 ENTRY v2 §2.3 判 A 通道；**A1 采音停更处置**最优先 | `seq` 重新递增、`hb.json` mtime 更新 |
| **S1** | 只读探测：`haru.html`/`haru_core.js` 尺寸硬编码点、HitArea 用法、`bg/` 图层数、`l2d.on` 回读、双目录 `diff -rq`、`cfg_hash`、dex 类清单 | 拿到真实点，不臆造 |
| **S2** | 纯文本落仓：第 8/9/10 schema、第 15/16/17 能力、第 7/8 仲裁维、`capsule_manifest_v2_size.json` 样例 | 三件套回读一致 |
| **S3** | MI9 **影子跑**发布 v2 manifest（LX04 不动） | `size_bytes`/`scale_max` 三处一致、`published_at` 标时刻 |
| **S4** | 页面侧 `size_gate`（先判后拉）+ `haru_scale.json` 运行时 | 大资源被 HighFree 否决时**零下载** |
| **S5** | α 共用 transform + HitArea 逆变换（ES5，不改 APK 优先） | 录屏单帧跳变 ≤0.3、≤3 图层 |
| **S6** | γ 面积律 + 滞回；β `[recover]` 写 `boot_profile` | 三处**同一时刻同值** |
| **S7** | 确需去业务 Java 才 `build8.sh` A1 灰度 | 签名一致+versionCode 递增+原包备份+装完回读+一键回滚 |
| **S8** | 事件级验收 + `skill.md` 固化 + 台账折叠 | 见 §9 |

**备份**：沿用 11 个 `.bak_*`，新增 `.bak_HOT_<时刻>` / `.bak_SCALE_<时刻>`；双目录单向发布后回读 sha。
**回滚**：还原 bak → manifest `ver` 回退 → 参数置 `null` 回退既有 8MB/12·30fps 档 → `/dev` 走 `schema_ver` 兼容分支 → APK 灰度一键回滚；**不重放**已执行命令（`timeout ≠ 没执行`）。

---

## 9 验收判据（事件级，非清单绿灯）
1. MI9 推 v2 manifest（`ver+1` + `size_bytes`）→ `size_gate` 先判 → ≤2×worldPoll(4s) 回读 sha 一致 → `/dev kind=hotload` `seq` 递增、`msg_id` 去重生效
2. 改一次 `haru_scale`：页面 transform、`watch.log [recover] boot_profile`、首帧缓存预算**三处同值**
3. 录屏 5min：单帧跳变 ≤0.3、DEGRADE 无振荡、HitArea 命中随缩放仍准、PSS 斜率收敛、**不新增第 6 常驻**
4. 连续对话不受影响：无新增 `say-dead`、无 `follow-echo` 误判、无告别语自激
5. 场景矩阵 18 类 + 尾延迟 median/P95/P99 + 只读 replay 标 `replayed` 而非 `live`；UNKNOWN 区间永不排除
6. **清单层绿灯 ≠ 画面绿灯**；B1 真人三距离基线前不动增益/阈值/模型/`LX_VAD_TAIL`

---

## 10 明确排除
删光 Java（ART 骨架必需、省不到 PSS 大头）；把 JS 载荷当 Java 删；引 Rust/JNI/新框架；升级 WebView 61（红线外备选需单独人审）；CSS 变量/容器查询/Cubism SDK；把实时切换塞 Gitee 三字段队列；新建 MQTT client/常驻订阅者；巡检周期改 scale；`tts/cache` 与首帧缓存混算；每图层各自硬编码 px；整包常驻/缓存落 `/sdcard` 历史；不动 `4.py`/boot 层/Magisk 本体/`com.xiaomi.micolauncher`；不用 `workflow_dispatch`/raw 域名。

---

## 11 如实说明 / 待核（不臆造）
- **口径冲突待核**：v4 §10「前台栈 `SettingsActivity + DesktopActivity`，`FaceActivity` 是误写」vs v6 §6 `lx_recover.sh`「拉起 `FaceActivity` 前台」；本稿不替任何一方盖章。
- `l2d.on=0`、`LXVoice` 无定义、`AUTO_MUTE=true`、`$D/haru/` 不存在、三件套 `landed_repo_only`、`capsule_manifest_v1.json` 无 size/scale/boot 键（P2 实测）→ §2~§7 全部 **[设计态]，未落真机未接运行链**；三件套本体本轮**未修改**。
- `haru_ctl.py` 归属未裁决；`ctl.log`/`wawake.log` 正文、`cfg_hash` 现值、dex 类清单、双目录 diff、尺寸硬编码点**本轮未取，标待核**；并发会话仍在动同一批文件，落地前先协调停手。
- 本轮**未发探针、未连真机、未改配置/APK/进程**；资源解析服务整条通道不可用，任何 URL 解析结果不作证据。
- 两枚令牌仍明文在会话提示词里，闭环稳定后建议轮换。
