# capsule 载体化重构 v1 · 去业务 Java、只热加载、MI9 实时推送、LX04 实时更新
（接 ENTRY v2 / CHECKPOINT `ckpt_20261224_134x_v15`，step=10 / offset=17｜2026-12-24 纸面设计）

> 本轮**纯设计**：未发探针、未连真机、未编译 APK、未装包、未改任何配置/进程。
> 真机事实沿用 V7A/V7B/V7C + 2026-12-24 01:2x / 13:1x / 13:3x 回执 + v9/v12 台账；新增项一律标 [设计态] / [待定标] / [待核]。
> 所有落地动作按 ENTRY v2 §5 等点头，改 APK 走 `build8.sh` A1 灰度三件套。

---

## 0 结论先行：把"去除 Java 代码"说准

**不能删光 Java。** Android 上承载 WebView、`VoiceService`（写 12 段 pcm）、`CtlServer`（18911/18916/18917 HTTP）、`CapsuleAccessibilityService` 都必须有 ART/Java 骨架；而 capsule 的 PSS 大头是 **Dalvik `Size 131072K` 预留（Alloc 仅 3123K）+ Native Heap ≈40MB + WebView/纹理**，本来就不在业务 Java 里（前轮已盖章：Rust 只能写 JNI `.so`，省不到大头）。

所以本重构的准确含义是三句话：

1. **冻结载体骨架**：5 个薄组件退化为"无业务分支"的死骨架，之后**业务变更不再触发改 APK**。
2. **去除业务 Java**：`CtlServer` 各端点里的世界规则、意图判定、行为状态机、TTS 编排、字幕/口型决策全部**退化为「文件中转 + 事件转发」**；判定与生成一律回 MI9。
3. **三类内容全部变成热加载资源**：模型人物 / 虚拟世界 / 自定义桌面由 **MI9 唯一发布** → `capsule_manifest.json` 驱动 → LX04 拉差异、校验、原子切、回读 sha、渲染；`capsule` 只剩"载体"。

⚠️ 口径纠偏：真机上"业务逻辑"多在 **JS/Python**（`www/world_core.js`、`parse_intent.js`、`world_bridge.js`、`outbox.js`、`haru_core.js`、MI9 `worldgen.py`），不在 Java。**别把 JS 当 Java 删掉**——它们正是热加载要保留的载荷。

---

## 1 真机基线（带时刻/性质）

### 1.1 目录（13:1x `096fa8eff7b4`）
| 侧 | 内容 |
|---|---|
| 页面侧 `/sdcard/Android/data/com.lx04.capsule/files/` | `desktop_v3.html` + **11 个 `.bak_*`**、`haru.html`、`haru_core.js`、`l2d.on`、`l2d.mouth`、`interact.json`、`intent.txt`、`hud.state`、`hud.dbg`、`evo.json`、`bg/`、`capsule.log`、`desk.log` |
| 注入侧 `www/` | 仅 5 项：`lx04_verify.js / parse_intent.js / selftest_matrix.txt / world_bridge.js / world_core.js` |

`$D/haru/` 不存在；`/data/local/tmp/lx04.src` 不存在。双目录**内容需同步**，现成 11 个 `.bak_*` 就是 A1 灰度备份习惯，新增改沿用 `.bak_HOT_<时刻>`。

### 1.2 载体现状
- 包名 `com.lx04.capsule`；`18916/health busy=false`；**18917 CtlServer** 路由 `/health /dev /desk /face /world /evo /avpos /ear /tap /launch /dump /reload`；`/params` 空壳 `{"ok":true,"v":{}}` 且丢弃入参；`/gate` 是动作确认；`18911 /play` 返回字符串 `ok`、只吃 16k 单声道 wav
- `/dev` **已复活**（`seq=22→5→45→56→80→5`），但**是每进程计数器，重启会重置，不能当绝对值**
- `StageReceiver` **未编入 APK**（`unzip -l grep -ci=0`），`am broadcast` 会 BCAST_FAIL；`deploy_inject.sh`/`inject_one.sh` 因「LX04 无 node」已退役
- `LXVoice` 只有调用点无定义；`outbox.js` 用 `try/catch` 静默吞；`AUTO_MUTE=true` + `audible()` 门控 → 不先查这个，所有验收都是假阴性
- `l2d.on=0 / l2d.mouth=0.0`；已有 `DEGRADE 0..2`、`fallback()`、`MODEL_FALLBACK`、`speakStart|speakEnd|mouth` API
- model3.json：`Version`/`FileReferences` 顶层；**HitAreas 只有 Id/Name 无 index**；`cdi3.json` 不存在；`Groups.LipSync=ParamMouthOpenY`；7 个 Expressions 指向 F01..F08 与真机文件名大小写不符

### 1.3 热更通道（已有，正是本方案的地基）
- **H1** `world.json`/`evo.json` → `18917/world` → `desktop_v3.html worldPoll(2000ms)`，`gen` 持续递增、以实时为准
- **H2** `res/out.json` → `window.__OB`（`outbox.js` 消费，中文须 `ensure_ascii=False` + UTF-8）
- **H3** `world_*.js`/`ctl.js` 文件替换（`<script src=?v=N>` 版本号，需 reload）
- **H4** `.lxp` **零实体**；`capsule_state.sqlite` 全盘 find **零命中** → 靠 H1/H2/H3 三个文件通道代跑
- ★ `worldPoll 2000ms` 是**已落地真机值**，不是规划值；`MI9 权威 → LX04 只消费、不反写`

### 1.4 约束
- **WebView Chrome 61**：ES5、XHR；Cubism 4/5 官方 SDK、可选链、顶层 await 一律不可用 → 热加载只能用 XHR + `transform:scale()` / 版本号 reload，**不引框架**
- 内存：`HighFree 7512K`（32 位 highmem 顶格）、`MemAvailable` 虚高靠 Cached、`swappiness=100`、`LMK minfree 全 0`、zram 压缩率瞬时值 58.6%；capsule PSS `151812K→136934K` **波动非泄漏**
- 算力/存储红线：LX04 不跑大模型、不生成素材、不跑完整世界模拟；资源/存档/备份**永久在 MI9**，LX04 只留 LRU 缓存（8MB 首帧 / 150MB 强清）
- 三件套 `landed_repo_only`（**未接运行链**）：能力目录 14 条 × 8 字段 / 仲裁器 6 维 / registry 7 schema
- 自启：唯一 `lxwatch.py`(12s) + `lx_recover.sh v3` + 双轨 `99-lxvoice.sh`/`60-lx-voice.sh`；正常态 5 个 python；`haru_ctl.py`(95行, PPid=1) 是并发注入第 6 常驻，**待裁决**
- **P0 现状**：`hb.json`/`seg`/`seq` 自 **12:07:44 停更**（13:13:25 实测 seq=587461 未变）；Mux 应然态 `OPEN/OPEN/Digital MIC` 满足；`/dev` 活着 ≠ 采音活着。**A1 采音停更处置仍是最高优先**

---

## 2 「去 Java」四层边界（穷举）

| 层 | 处置 | 理由 |
|---|---|---|
| **载体骨架 Java**（Application / Activity-WebView 容器 / `VoiceService` / `CtlServer` HTTP / `CapsuleAccessibilityService`） | **保留但冻结**，去掉全部业务分支 | 无 ART 就无 WebView/采音/HTTP/无障碍；且它们不是 PSS 大头 |
| **业务 Java**（`CtlServer` 端点里的 world/intent/behavior/tts/字幕判定） | **去除 → 退化为文件中转 + `/dev` 转发** | 判定与生成按红线必须回 MI9 |
| **JS/Python 载荷**（`world_core.js` 等） | **保留并升为热加载载荷**，不是删除对象 | 业务逻辑本来在这层；删了等于把热更新内容删了 |
| **JNI / Rust `.so` / 新框架** | **不新增** | 省不到 ART 预留大头，且违「不引框架」 |
| **WebView 61 升级** | **不做**（红线外备选） | 唯一破解路径要导出 `boot/nvram/proinfo/seccfg` + Magisk 补丁 + 解锁启动锁，与「不动 boot/Magisk 本体」冲突 |

**退化后的 CtlServer 契约**（[设计态]）：
```
/health       → 只回 busy/版本/cfg_hash
/world /evo   → 只做「读 MI9 推来的文件并回内容」，不生成、不改写
/dev          → 唯一事件源，只 append + 回 seq，带 msg_id 60s 去重 / ttl_ms / schema_ver
/desk /face   → 只回当前已校验资源清单，不做布局决策
/play         → 保持字符串 ok、16k 单声道 wav
/params       → 维持空壳（不接门控，门控无外部接口是已知事实）
/reload /dump → 只触发「重读 manifest + 回读 sha」，不重新计算状态
```

---

## 3 统一热加载运行时（核心）

### 3.1 单一 manifest 驱动三类资源
```
MI9（唯一发布者 / 永久存储）
  ├ 虚拟世界  worldgen.py → world.json / evo.json（已有 H1）
  ├ 模型人物  haru 工厂 → model3.json / moc3 / textures / expressions
  │            + haru.html / haru_core.js（已有 H3 版本号）
  └ 自定义桌面 desk 工厂 → desk/*.html|js|css + bg/ + cfg（已有 H2 res/out.json→__OB）
        ↓ 生成
  capsule_manifest.json
    { version, cfg_hash, published_at, ttl_ms,
      entries:[{kind,path,sha256,size,schema_ver,ver}],
      channel, fallback, rollback }
        ↓ 通道 §4
LX04 capsule（载体）
  CarrierRuntime（薄骨架内一个 ES5 XHR 轮询器，**优先页面侧实现，不改 APK**）
   → 拉 manifest → 比对 sha → 只下差异 → 校验 → 原子切(.bak_HOT_*) → 回读 sha → 渲染
   → /dev kind=hotload 上报 {seq,trace_id,msg_id,ver,entries_changed}
```
配 `designs/capsule_manifest_v1.json` 为**格式样例 [设计态]**（sha 用占位、不写死）。

### 3.2 三类资源的实时语义（各自不另起轮子）
| 类 | 复用通道 | 实时更新规则 |
|---|---|---|
| **虚拟世界** | **H1 / `worldPoll 2000ms`** | 不另起轮询；`/world` 只消费不反写；`gen`/`evo.n`/`sceneBias`/`greet` 是活计数器**标观测时刻**；断网以 MI9 快照对账 |
| **自定义桌面** | **H2 + H3** | `res/out.json` 中文 `ensure_ascii=False`+UTF-8 → `__OB`；`world_*.js`/`ctl.js` 用 `<script src=?v=N>` 版本号 reload；双目录单向发布 + 回读 sha；**零遮挡是迁移目标不得谎报** |
| **模型人物** | **H3 + 新 manifest** | moc3/textures 大文件走 LRU（8MB 首帧 / 150MB 强清），**不落完整历史**；Expression 与 F01..F08 大小写不符**在 MI9 生成侧对齐**；`HitAreas` 只用 Id/Name 不编 index；口型 `ParamMouthOpenY` 与 `haru_scale` 正交 |

### 3.3 与上一轮 `haru_scale` 对齐
`haru_scale.json` 是**演出标量**，manifest 是**资源清单**，二者不互相覆盖：scale 由 `worldPoll → sceneBias` 推导并写 `/dev kind=scale`；manifest 的 `ver` 只管"哪份资源"。仲裁器第 7 维 `haru_scale` 与第 8 维 `hotload_bandwidth` 并列共用同一令牌桶。

### 3.4 单向 / 互斥 / 不新增（守红线）
- **单向**：`MI9 生成 → manifest → LX04 拉差异 → 渲染 + /dev 上报`；LX04 **不反写、不生成素材、不跑世界模拟**
- **不重算**：`/dev` 单一事件源，页面只推导不复算；`CHECKPOINT` 仍是唯一续跑点
- **不双发**：`cmd_id`/`req_id`/`msg_id` 不可混；manifest 带 `sha256` + `cfg_hash`，不符拒启
- **不抢 P0**：热加载不触发 TTS、不占 `TTS_ONE` 锁、不开续问窗；与连续对话三段正交
- **不新增**：挂现有 `worldPoll` / `lxwatch` / `/dev`；**不新建 MQTT client、不加常驻订阅者、不加第 6 进程**
- **不越界**：`HighFree 7512K` 顶格 → 放大档与大体积资源由仲裁器一票否决

---

## 4 MI9 → LX04 实时推送通道穷举（选一为主，其余作通知）

| 通道 | 真机依据 | 判定 |
|---|---|---|
| **A. manifest 轮询（H1/H2/H3 统一）** | `worldPoll 2s` 已落地；Chrome 61 支持 ES5 XHR；`urllib` 挂死但 `http.client`/裸 socket 正常 | ★ **主通道**：零新增常驻、最稳；周期复用 2s，不另起 |
| B. `/dev` 长连接 / SSE 通知 | `/dev` 已复活、是单一事件源 | 作「有新版本」通知优化；1GB 上要挂 DEGRADE 滞回，**不替代拉** |
| C. MQTT 1883 通知 | broker 唯一在 MI9、`clients/connected=3`；LX04 **无独立 client_id** 并入 agent | 只能**复用现有 agent** 发通知；红线禁止新增常驻 |
| D. adb push / 8022 | 应急降级通道 | 仅灰度与回滚用，**不是实时通道** |
| E. 18901 模型网关 | `/v1/chat/completions` | 不是文件通道，**别塞资源** |
| F. Gitee 三字段队列 | `cmd_id/command/_ts` | **禁止**把实时切换塞进去（红线） |

**定案**：A 主 + B/C 作通知 + D 仅回滚；三条都汇到**同一个 manifest**，不各建各的推送。

---

## 5 与三件统一件 / 台账对齐（[设计态] 登记项）

| 件 | 新增 |
|---|---|
| `CAPABILITY_CATALOG.json` | 第 15 条 `haru_scale_sync`（上轮）+ **第 16 条 `hotload_runtime`**，按 8 字段填：触发=manifest ver+1 或 `/dev kind=hotload` / 输入=entries+sha+MemAvailable / 输出=原子切+回读 sha+渲染 / 延迟预算=`null（待 B1 定标）` / 失败态=沿用旧资源+DEGRADE 降档+`/dev` 上报 / 权限档=A0 只读载体 / 可撤销性=可（`.bak_HOT_*`） / 观测点=`/dev kind=hotload + capsule.log` |
| `BUDGET_ARBITER.json` | 第 7 维 `haru_scale` + **第 8 维 `hotload_bandwidth`**；`HighFree`/`MemAvailable` 一票否决；参数全 `null` 进 `parameters_to_calibrate` |
| `SCHEMA_REGISTRY.json` | 第 8 `HARU_SCALE` + **第 9 `CAPSULE_MANIFEST`**；`version_quad` 不变，`schema_ver` 走兼容分支 |
| `EVENTS.jsonl` / `CHECKPOINT.json` | 每次推送/切流追加 `kind=result`，折叠 `verify` 与 `ledger_offset` |
| 双状态机 | 芝麻域 `state.json`(v27.6/step24，Gitee 根) 与本域 `CHECKPOINT`(GitHub `state/`) 独立编号，禁混 |

---

## 6 落地顺序 S0→S7（改动 + 备份 + 回滚，等点头）

| 步 | 动作 | 判据 |
|---|---|---|
| **S0** | 按 ENTRY v2 §2.3 判 A 通道；**A1 采音停更处置**最优先 | `seq` 重新递增、`hb.json` mtime 更新 |
| **S1** | 只读探测：`unzip -l` 取 dex/Java 类清单、`CtlServer` 端点业务分支、`haru.html` 硬编码点、双目录 `diff -rq`、`cfg_hash` 现值、`lx_recover.sh` 前台口径 | 拿到真实可删点，**不臆造** |
| **S2** | 纯文本落仓：`CAPSULE_MANIFEST` schema / catalog 第16 / arbiter 第8维 / MI9 侧 manifest 生成器 | registry/catalog/arbiter 回读一致 |
| **S3** | MI9 **影子跑**发布 manifest（LX04 不动） | manifest 三处一致、`published_at` 标时刻 |
| **S4** | LX04 载体侧热加载运行时（**优先页面 ES5 实现，不改 APK**） | manifest ver+1 后 ≤4s 回读 sha 一致 |
| **S5** | 三类资源按风险切流：**先世界 → 再桌面 → 后人物** | 各类热更新不重载进程、不新增第 6 常驻 |
| **S6** | **去业务 Java**：`CtlServer` 退化为文件中转（改 APK 走 `build8.sh` A1 灰度） | 签名一致 + versionCode 递增 + 原包备份 + 装完回读 + 一键回滚 + `cfg_hash` 不符拒启 |
| **S7** | 事件级验收 + `skill.md` 固化 + 台账折叠 | 见 §7 |

**备份**：沿用 11 个 `.bak_*` 习惯，新增 `.bak_HOT_<时刻>`；双目录单向发布后**回读 sha**。
**回滚**：逐层还原 `.bak_HOT_*` → manifest `ver` 回退 → `/dev kind=hotload` 走 `schema_ver` 兼容分支平滑降级 → APK 走 `build8.sh` 灰度一键回滚；**不重放**已执行命令（`timeout ≠ 没执行`）。

---

## 7 验收判据（事件级，非清单绿灯）
1. MI9 推一次 → manifest `ver+1` → LX04 在 **≤2×worldPoll(4s)** 内回读 sha 一致 → `/dev kind=hotload` 的 `seq` 递增、`msg_id` 去重生效
2. 三类资源各自热更新**不重载进程**、不新增第 6 常驻；`cfg_hash` 不符拒启
3. 录屏 5min：单帧跳变 ≤0.3、DEGRADE 无振荡、HitArea 命中仍准、PSS 斜率收敛
4. 连续对话不受影响：无新增 `say-dead`、无 `follow-echo` 误判、无告别语自激
5. 场景矩阵 + 尾延迟 median/P95/P99 + 只读 replay 标 `replayed` 而非 `live`；UNKNOWN 区间永不排除
6. **清单层绿灯 ≠ 画面绿灯**；B1 真人三距离基线出来前不动增益/阈值/模型/`LX_VAD_TAIL`

---

## 8 明确排除 / 低价值
删光 Java（ART 骨架必需、省不到 PSS 大头）；把 JS 载荷当 Java 删；引 Rust/JNI/新框架；升级 WebView 61（红线外备选需单独人审）；把实时切换塞 Gitee 三字段队列；新建 MQTT client / 常驻订阅者；把 `.lxp` 当已实体（现零实体，本方案正好用 manifest 把它实体化）；不动 `4.py` / boot 层 / Magisk 本体 / `com.xiaomi.micolauncher`；不用 `workflow_dispatch`；不用 raw 域名。

---

## 9 如实说明 / 待核（不臆造）
- **口径冲突待核**：v4 §10 记「前台栈 `SettingsActivity + DesktopActivity`，`FaceActivity` 是误写」，v6 §6 记 `lx_recover.sh`「拉起 `FaceActivity` 前台」；本稿不替任何一方盖章。
- `l2d.on=0`、`LXVoice` 无定义、`AUTO_MUTE=true`、`$D/haru/` 不存在、三件套 `landed_repo_only` → §3/§5 全部 **[设计态]，未落真机未接运行链**。
- `haru_ctl.py` 归属未裁决；`ctl.log`/`wawake.log` 正文、`cfg_hash` 现值、dex 类清单、双目录 diff **本轮未取，标待核**；并发会话仍在动同一批文件，落地前先协调停手。
- 本轮**未发探针、未连真机、未改配置/APK/进程**；资源解析服务整条通道不可用，任何 URL 解析结果不作证据。
- 两枚令牌仍明文在会话提示词里，闭环稳定后建议轮换。
