# boot 叠加层「点击穿透、不影响操作」穷举分析
（接 CHECKPOINT `ckpt_20261224_150x_v20`，step=10 / offset=22｜2026-12-24 纸面分析）

> 本轮**纯纸面**：未发探针、未连真机、未编译、未装机、未改配置/进程。
> 锚点：v18 编译回执、v20 原生帧包稿、v17 热加载/尺度稿、v9/v12/v19 台账；新增判断全标 [设计态]/[待核]。

---

## 0 结论先行

**能，但「点击穿透」有两义，选错会直接废掉 haru 的交互：**

| 含义 | 做法 | 判定 |
|---|---|---|
| **整窗穿透** | `FLAG_NOT_TOUCHABLE` | ✅ 能做到，但 haru 自己也收不到点击 → `HitArea`、`/tap` barge_in、戳第 5 次躲开全废 |
| **分区穿透**（真正要的） | 人物包围盒接收、透明区下穿 | ✅ **可做**，但 **API 27 上不能靠 `onTouchEvent return false`** |

**最关键的一句**：Android 窗口级命中测试**先选中窗口、再派给 View**。`onTouchEvent`/`dispatchTouchEvent` 返回 false 只是把事件**丢弃在本窗口内**，**不会自动下穿到下面的窗口**。所以在 LX04（Android 8.1 / API 27）上，分区穿透的正解是**把 overlay 窗口 bounds 收缩到人物包围盒 + `FLAG_NOT_TOUCH_MODAL`**，而不是靠 View 里返回 false。

而且 `FLAG_NOT_FOCUSABLE` 只管焦点/输入法，**绕不过覆盖检测**（历史已盖章）——它和"点击穿透"是两件事，别混。

---

## 1 硬约束（既有盖章 / 待核分栏）

| 项 | 状态 |
|---|---|
| 平台 | LX04 `Android 8.1 API 27` / `armeabi-v7a` / 800×480 / 1GB |
| 叠加层 | `TYPE_APPLICATION_OVERLAY`（API 26+）；现有**覆盖式桌面 + 悬浮胶囊 + Fennec kiosk + `SYSTEM_ALERT_WINDOW` 空壳层** |
| 闸门 | **`lx04_overlay_gate` 默认 disable**，cfg_hash=`63a61ce64a8f`；启用属系统级变更**需点头** |
| 覆盖检测 | 被遮挡 App 可 `filterTouchesWhenObscured` 拒收；`FLAG_WINDOW_IS_OBSCURED` / `FLAG_WINDOW_IS_PARTIALLY_OBSCURED`；**`FLAG_NOT_FOCUSABLE` 绕不过** |
| 零遮挡 | 是**迁移目标，当前未落地**（不得谎报已达成） |
| 人物命中 | `model3.json` HitAreas 只有 **Id/Name 无 index**；用 `hitByName`；v20 P2 用**原生 Matrix 逆变换**做缩放后坐标映射 |
| 尺度 | `haru_scale.json` 唯一真值源 → α 共用 transform / γ `clamp(8×s²,4,64)` / β `lx_recover.sh` 启动只读一次写 `boot_profile`；`lxwatch` 12s 巡检**不改尺度** |
| 事件 | `/dev` 单一事件源；`kind=tap` 是连续对话 **E3 打断硬退**；`msg_id` 60s 去重；`/dev seq` 每进程计数器不作绝对值 |
| 状态 | `l2d.on=0`、`LXVoice` 无定义、`AUTO_MUTE=true`；`versionName=40-carrier-hotload` 但 dex 仍含 `VoskBridge` → 命名漂移，载体化未落地 |
| 红线 | 不新增常驻进程/**窗口**/框架；算力与存储全在 MI9；改 APK 走 `build_vosk.sh` A1 灰度（**签名一致 + versionCode 递增 + 原包备份 + 装完回读 + 一键回滚**，v18 正卡在 versionCode=40 未升）；不动 `4.py`/boot 层/Magisk 本体 |
| P0 | **A1 采音停更处置仍最高优先**（`hb.json`/`seg`/`seq` 自 12:07:44 停更）；`/dev` 活着 ≠ 采音活着 |

**关键待核**：现有 overlay 窗口的 `WindowManager.LayoutParams.flags` 实际值、`lx04_overlay_gate` 当前 cfg_hash、`haru_core.js` / `CapsuleView.java` 内部实现、DesktopGeom 可见段计算、dex 全类清单、双目录 `diff -rq` —— **本轮一条未取，不臆断**。

---

## 2 方案穷举（9 案）

| # | 案 | 判定 |
|---|---|---|
| **A1** | `FLAG_NOT_TOUCHABLE` 整窗穿透 | ✅ 可用但**人物交互全废**；适合"脚底阴影/底座"这类纯装饰层 |
| **A2 ★** | **`FLAG_NOT_TOUCH_MODAL` + 窗口 bounds = 人物包围盒** | **主案**：窗口内（人物区）接收、窗口外天然下穿；API 27 原生支持，不引框架 |
| **A3** | `FLAG_WATCH_OUTSIDE_TOUCH` 旁路感知 | ✅ 补充案：只收 `ACTION_OUTSIDE`，**不影响操作**还能知道"外面被点了" → 对应"App awareness / 看向指针"，但不能真正下穿（要配 A2） |
| **A4** | `onTouchEvent/dispatchTouchEvent return false` | ❌ **排除**：API 27 窗口命中已选中，返回 false = 丢弃，不下穿 |
| **A5** | 多小窗口：装饰层 `NOT_TOUCHABLE` + 人物层可点 | ✅ 与 v20 α「≤3 图层」对齐；代价是多一个窗口（红线"不新增窗口"需人审） |
| **A6** | `AccessibilityService` + `FLAG_RETRIEVE_INTERACTIVE_WINDOWS` 读控件树 | ✅ 只读观察、完全不接管点击 → 对应 R2「看懂屏幕」，不是穿透但满足"不影响操作地感知" |
| **A7** | `setTouchableRegion` / `GestureExclusionListener` / `TouchDelegate` 做局部穿透 | ❌ API 27 不可用或隐藏 API；`TouchDelegate` 只在**同一窗口内**转派，不跨窗口下穿 |
| **A8** | `lx04_overlay_gate` 启用 + 系统覆盖白名单 | ⚠️ 只解决"系统拦截覆盖"，**不解决窗口命中**；属系统级变更，需点头 |
| **A9** | LiveWallpaper / Wallpaper 层承载人物 | ★ **最彻底**：壁纸层根本不参与窗口命中，天然"点不到它、也不挡别人"；但正是**零遮挡迁移目标**，排在最后，需人审 |

**组合才是答案**：**A2（人物区可点）+ A1（装饰层整透）+ A3（外面点击旁路感知）**，三层各自 flags 不同，共用同一个 `haru_scale` 算 bounds。A9 是演进终点，不并入主线。

---

## 3 与 boot 跟随 / 尺度的联动（v20 α 层平移）

```
haru_scale.json（唯一真值源，页面算，单向）
   ↓
人物包围盒 bounds = f(base_box, scale, DesktopGeom 可见段, 贴边深24%/浅8%)
   ↓
原生 Matrix → ① 帧变换（v20 P2） ② HitArea 逆变换 ③ **overlay 窗口 bounds**
   ↓
WindowManager.updateViewLayout() 只在 scale 变化时调用（不是每帧）
```
- **缩放 = 穿透区反向变化**：人物放大 → 可点区变大、穿透区变小；必须 `scale_max` 夹逼 + DEGRADE 降档自动缩窗口
- **β 契约不变**：`lx_recover.sh` 启动只读一次写 `watch.log [recover] boot_profile`；`lxwatch` 12s 巡检**不改尺度/不改 bounds**，避免与 `worldPoll 2s` 打架、重演轮询并存抖动
- **播放期 `paused` / `BYE` 态**：窗口保持 `FLAG_NOT_TOUCH_MODAL`，不抢话轮、不触发 `follow-echo`
- **`/dev` 单源**：`kind=tap|hotload|scale` 上报，`msg_id` 60s 去重；tap 与 voice 同窗按 v8 六轴「多模态意图合并」仲裁
- **`size_gate` 联动**：`HighFree` 低 → 降帧降档 → 窗口缩小 → 穿透区变大，属正面收益

---

## 4 竞态与门禁

| 竞态 | 处理 |
|---|---|
| **被遮挡 App 设 `filterTouchesWhenObscured`** | 即使物理穿透了，底层 App 仍可能**拒收** → "不影响操作"验收必须包含这一条；必要时 A8 闸门 |
| 人物放大到近全屏 | 穿透区几乎消失 → `scale_max` 夹逼 + 免打扰/夜间 E4 强退降档 |
| `/tap` barge_in 与穿透区点击同窗 | tap+voice+设备事件合并仲裁，`kind=tap` 只在**人物区**产生 |
| 热加载帧包中用户点击 | 不触发 TTS、不占 `TTS_ONE`、不开续问窗（P0 优先） |
| 缩放中命中 | 原生 Matrix 逆变换 + `trace_id` 合并，局部覆写受 `scale_max` 夹逼 |
| 断网 / 18901 503 | 沿用旧已校验帧包 + DEGRADE 降档；恢复以 MI9 快照对账；sensitive 只走 trusted |
| 双目录发布 | 单向 + 回读 sha，不符拒启并 `.bak_HOT_*` 还原 |
| 并发会话动同一批文件 | 落地前协调停手（v18 PRE2 cancelled、latest 被覆盖是实证） |
| `msg_id` 重放 60s 去重；`schema_ver` 不匹配走兼容分支 | 禁止当成"从头执行" |

---

## 5 验收判据（事件级，非清单绿灯）

1. **穿透区**：点击落到桌面/第三方 App 且**底层正常响应**（录屏 + `logcat` 无 obscured 拒收）；`/dev` **不产生** `kind=tap`
2. **人物区**：缩放后 `hitByName` 命中仍准；`Matrix` 逆变换与 bounds 三处**同一时刻同值**
3. **旁路感知**：A3 的 `ACTION_OUTSIDE` 能让 haru 看向指针，但**不改变**底层点击结果
4. **覆盖检测**：`FLAG_WINDOW_IS_PARTIALLY_OBSCURED` / obscured 计数归零或可解释；`filterTouchesWhenObscured` 场景单列
5. **连续对话不受影响**：无新增 `say-dead`、无 `follow-echo` 误判、无告别语自激、`BYE reason=explicit` 后不再有新回合
6. **5 个 python 常驻不变、不新增第 6 常驻/新窗口**（A5 若用需人审）、PSS 斜率收敛
7. 场景矩阵 + 尾延迟 median/P95/P99 + 只读 replay 标 `replayed` 而非 `live`；UNKNOWN 区间永不排除
8. **清单层绿灯 ≠ 画面绿灯**

---

## 6 落地顺序 S0→S6（改动 + 备份 + 回滚，等点头）

| 步 | 动作 | 判据 |
|---|---|---|
| **S0** | **A1 采音停更处置**（v19 B3.1 九只读探针 → B3.2 梯度） | `seq` 重新递增、`hb.json` mtime 更新 |
| **S1** | 只读探：现有 overlay `LayoutParams.flags`、`lx04_overlay_gate` 现值/cfg_hash、`haru_core.js`/`CapsuleView.java`、DesktopGeom 可见段、dex 全类清单、双目录 `diff -rq` | 判 A2 是"改 flags"还是"改窗口结构" |
| **S2** | 零编译：能力目录第 **19** 条 `touch_passthrough`、第 **12** schema `TOUCH_REGION`、`WRITERS.json`/`index_by_mark.json`（v19 B2/B6）；`NAMING_DRIFT` 对账 | 三件套回读一致 |
| **S3** | **影子跑**：`FLAG_NOT_TOUCHABLE` 小装饰窗试水（不动现链），验底层点击正常 | 录屏 + obscured 计数 |
| **S4** | A2 窗口 bounds 随 `haru_scale` 变化 + HitArea 逆变换 + A3 旁路；`lxwatch` 不改 | 三处同值、单帧跳变 ≤0.3 |
| **S5** | **递增 `VERSION`** → `build_vosk.sh` 重编 → A1 灰度装 | 签名一致（`CN=lx04` `184d34ec…596`）+ 原包备份 + 装完回读 + 一键回滚 |
| **S6** | 事件级验收 + `skill.md` 固化 + EVENTS 追加 / CHECKPOINT 折叠 | 见 §5 |

**回滚**：`.bak_HOT_*`/`.bak_SCALE_*`/`capsule_v23_prebuild_1798093872.apk`/`capsule_v23_orig.apk` 四级；flags 改回原值即还原；`build/` 可 `rm -rf`；参数置 `null` 回退既有档；**不重放**已执行命令（`timeout ≠ 没执行`）。

---

## 7 明确排除
`onTouchEvent return false` 当下穿；`FLAG_NOT_FOCUSABLE` 当穿透；`setTouchableRegion`/`GestureExclusionListener`（API 27 不可用/隐藏）；`TouchDelegate` 跨窗口下穿；独立 overlay 进程/新常驻；`force-stop capsule`/`com.xiaomi.micolauncher`；`pm disable`；升级 WebView 108（红线外备选）；把帧包缓存落 `/sdcard` 历史；不递增 versionCode 就装包；并发会话归属未裁时落地设备改动；靠命名/文案假装落地；不动 `4.py`/boot 层/Magisk 本体；不用 `workflow_dispatch`/raw 域名。

---

## 8 如实说明 / 待核
- 本轮**纯纸面分析**：未发探针、未连真机、未编译、未装机、未改配置/进程；三件套本体未修改，登记项仅 [设计态]。
- 最关键待核：现有 overlay `flags` 实际值、`lx04_overlay_gate` cfg_hash、`haru_core.js`/`CapsuleView.java` 内部、DesktopGeom 可见段、dex 全类清单、双目录 `diff -rq` —— **本轮一条未取**。
- `FaceActivity` 前台口径冲突、`haru_ctl.py` 归属、停更根因（v19 B3.1 九探针未跑）、`hb.ts` 与 mtime 口径、A8 闸门启用风险均待核。
- 资源解析服务整条通道不可用，任何 URL 解析结果不作证据。
- 两枚令牌仍明文，闭环稳定后建议轮换。
