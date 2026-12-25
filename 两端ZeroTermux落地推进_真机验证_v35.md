# 按 v34 建议推进 · 全部用两端 ZeroTermux 完成 · 真机落地与验证 v35

（接 `state/CHECKPOINT.json` = `ckpt_20261225_130x_v34`，step=10 / offset=37）

> **方式约束（用户原话）**：「尽量用两端的 ZeroTermux 去完成所有工作」→ 本轮**不装插件、不编 APK、不动 boot 层/Magisk 本体、不新增端口/常驻进程/框架**，全部落在 MI9 与 LX04 两侧 ZeroTermux 的既有 shell / python / `start-gateways.sh` / `lx_recover.sh` / `lxwatch2.py` / `wake_daemon.py` / 既有端口面上。
> **通道**：A 不可用（gitee 403、catcher target 绑并发 id）→ 记 `channel_fallback` → B 通道本会话已由 `3cee2a47c4aa` 测通 → 发 **15 批全新标记**探针/落地命令（P35A…P35O），**不重放**。其中 **11 批回执 `ok exit=0`**（`42715f3551da` / `c4c470959af6` / `4f257128f93d` / `aeac4e92f69a` / `fc3c01f37796` / `c2aca2715d66` / `de83103775f7` / `d6b71f6dfbf5` / `677811d87bd8` / `a829e89ef4ae` / `cbcf3f966bee`）；F(`44ea11a1`)、L(`e93a139c`)、N(`7b40f977`)、O(`385b7150`) run success 但按标记扫 receipts 全量无回执 → v23 catcher-target 盲区 → 标 **已执行、输出待核**，其中 F 由 P35G 复核盖章、L 由 P35M 覆盖、N/O 待核。
> 本轮**有实际文件改动**（带备份+回滚），与前面纯只读轮不同；改动清单见 §6。

---

## 0 结论先行

**四项落地完成并真机验到效果：四层面守卫、开机幂等挂钩、MI9 `ttsd2` 自启登记、daemon TTS 主路从 18918 切到 18915 + breaker 语义修正。**

最硬的两条实证：
1. **保活自愈成立**：精确 TERM `wake_daemon.py` pid 18520 → `lxwatch2` 拉回新 pid 5320，`[boot +0s] daemon up pid=5320 asr=True say=True agent=True stream=0`。这正是 v33 更正 3 要的"进程被终止后会自愈"。
2. **采音从停更恢复**：13:19 `hb.ts=1798175405 quiet=136 seg_age=547s` → 13:23 `hb.ts=1798176199 quiet=9 seq=624050 seg_age=0s`。

**仍没解决**：`18911 / 18916` 依旧 DOWN，`am startservice -n com.lx04.capsule/.VoiceService` 拉不起播放/健康面 → 根因待核，未擅自 force-stop capsule。

---

## 1 落地前的真机底账（P35A–P35D，全盖章）

| 项 | 实测 |
|---|---|
| LX04 进程 | `lxwatch2.py`(18264, PPid=1) 拉起 `wake_daemon`(18520) / `wake_asr`(18589) / `sayd`(29641)；`99-lx-sayd.sh.off`(2564) 另拉 `sayd`(12350) → **sayd 双实例**；`com.lx04.capsule`(26980) 在；`haru_ctl.py`(1641) 并发注入仍在；`lx04-capsule-guard/service.sh`(2586) 在 |
| `lxwatch2.py` | `LOG="/sdcard/LX04/watch.log"`（**实际可写，15178 行**）、`with open("/sdcard/LX04/%s.out")`、`log()` / `restart` / `[overlay]` / `[trim]` 全在 → v33【5】「写 /sdcard 必然失败」**本轮未复现**，标待核不盲改 |
| `18912 /stat` | `{"api":0,"hit":0,"miss":1,"synth_ms":20286,"play_ms":257,"interrupt":0}` → **20.3s 合成**，与用户 20.7s 一致 |
| `18917` 本机 | `/health 200 vol=11 max=20 hud=...`；`/dev 200 seq=18 kind=cam motion ts=1798175661774`；`/params 200 file=.../capsule_params.json v=...`（v4「空壳」口径需更新）；`/world 200 rev=1798175439 gen=2704 note=" n=707" sceneBias room=-0.06`；`/evo 200 live{room:2.2,...}` |
| 世界/模型文件 | `haru.html 8335` / `haru_core.js 43316` / `desktop_v3.html 7362` / `world.json 202` / `evo.json 649` / `learn.json 326` / `interact.json 164`；**`l2d.on=1`**（台账记 0 → 已翻案）、`l2d.mouth=0.0` |
| 日志 | `watch.log` 尾 `13:14:17 restart agent` / `13:14:20 restart say`；`wawake.log` 尾 `13:08:20 === wake_asr v3 start ===`；`wake.log` 尾 `[tts-retry +364s] p18918 ConnectionRefusedError` |
| MI9 | `ttsd2.py`(13962) 在跑、`4.py`(10251)、`omni_gw_keep_v3.sh`(9693)、`lx04/asrd.py`(9730)；**`start-gateways.sh` 里 grep ttsd/18915 全空** → 18915 活但**无自启登记** |
| `18915` | `/tts?text=zi` = `200 / 42318B / 9ms` 缓存命中；`ttsd2.py` 源码 `ThreadingHTTPServer(("0.0.0.0", 18915))` → **绑全网卡，跨机可达** |
| `start-gateways.sh` | `SERVICES=( "name|probekind|probeval|command|log" ...)`，probe 有 `proc` / `http`；`setsid nohup sh -c "$2" >> "$H/$3" 2>&1 < /dev/null &` |
| `lx_recover.sh v3` | `/system/bin/sh`，`LOG=/sdcard/LX04/watch.log`；等 `sys.boot_completed` → `am start-foreground-service -n com.lx04.capsule/.L2DOverlayService` → 后续 VoiceService/lxwatch |

---

## 2 ★ 代码级根因（P35H / P35M 盖章）

`wake_daemon.py:413` 原：
```python
_ports = [18918] if time.time() < TTS_BREAKER["until"] else [18918, 18915]
```
- **18918 永远排第一**，而 18918 已按 v33 结论不启用（CLOSED）
- `TTS_BREAKER["fail"]` **只在 `_port == 18915` 失败时累加** → 18918 失败**永不熔断**
- 每次先撞 18918 refused 记 2 条，再轮到 18915；`HTTPConnection(..., timeout=8)`、每 port 2 次
- 实测 `tts-retry` **10993 行**，尾 `13:24:39 [tts-retry +980s] p18918 ConnectionRefusedError`

→ 这就是「降级顺序反了 + 没有硬性预算 + 无限重试」的**确切代码位置**，不是玄学。

---

## 3 四项落地（全部 ZeroTermux 侧、零新端口）

### 【L1】四层面存活守卫 `lx_face_guard.py`（1379B，LX04 `$HOME`）
- 纯标准库：`socket.connect_ex` 探 `18911/18912/18916/18917`；组合判据 `hb.ts + quiet + state + paused + seq + seg_age`；DOWN 时幂等 `am startservice -n com.lx04.capsule/.VoiceService`；日志写既有 `/sdcard/LX04/watch.log`（`[face_guard]` 前缀）
- **单次执行、非常驻**；不依赖 `paused`（v33 回声新暴露）；不把"quiet 大"误判成死（v33 更正 3）
- 首次运行（`fc3c01f37796`）：`faces[play=DOWN,sayd=UP,health=DOWN,ctl=UP] hb.ts=1798175405 quiet=136 state=gated paused=False seq=623888 seg_age=547s` → `revive down=[18911,18916]` → `after` 仍 DOWN，**如实报告没拉起来**

### 【L2】`lx_recover.sh` 幂等挂钩（第 53 行）
- 追加 `if [ -f "$T/lx_face_guard.py" ]; then log "face_guard once"; python3 ... --once >> /sdcard/LX04/watch.log 2>&1 </dev/null; fi`
- ⚠️ **一次引号坑已修**：首版 `>> $LOG` 被外层 shell 展开成空（`>>  2>&1`），P35F 用 base64 python 精确替换成绝对路径；P35G 复核盖章

### 【L3】MI9 `start-gateways.sh` 第 71 行登记 `ttsd2-edge`
```
"ttsd2-edge|proc|ttsd2.py|python3 $H/ttsd2.py|ttsd2_edge.out"
```
- P35G 复核：`bash start-gateways.sh --list` → `ttsd2-edge  probe=proc:ttsd2.py`；**`ps ax | grep -c "[t]tsd2.py"` = 1** → **没起第二实例**（v34 建议的"别重复起"已守）
- 解决「18915 活但重启后又没」的 MI9 侧保活缺口

### 【L4】`wake_daemon.py:413` 主路改 18915（P35I `d6b71f6dfbf5`）
```
_ports = [18915]  # v35 edge-tts main; system TTS fallback; sherpa 18918 unused
```
- 备份 `wake_daemon.py.bak_V35_20261225`；`/proc` 精确 TERM 18520（禁 `pkill -f`）→ **lxwatch2 12s 拉回 5320**，`[boot +0s] daemon up ... asr=True say=True agent=True`
- 效果：`p18918` 死等消失；`tts-retry` 从 10993 停到 11015（kill 前遗留），新 daemon 后无 `p18918`

**★ 副作用自查（不隐瞒）**：P35J `677811d87bd8` 显示新 daemon 出现 `p18915 TimeoutError('timed out')` ×2 → `tts-breaker edge-tts off for 300s, local only`。但第一版 `_ports` 恒 `[18915]`，**breaker 期间仍打 18915，日志 "local only" 说谎且每轮 16s 空转**。
→ P35K 排除绑定面：`XCONNECT 0`、`XGET 200 42318 153ms`、`0.0.0.0:18915` → 确认是**全新句子冷合成超 `timeout=8`**，不是网络/绑定。
→ P35M 读全 `_tts_fetch`（失败时 `raise RuntimeError("tts http fail")` → 调用方 `LOCAL_FALLBACK`）→ P35N 发修正：
```
_ports = [] if time.time() < TTS_BREAKER["until"] else [18915]
```
breaker 期直接抛错 → **系统 TTS 兜底**，与日志语义一致、无空转。**P35N / P35O 回执待核**（run success 无标记回执），按契约不重放、不判已完成。

---

## 4 真机验证到的效果（全部盖章）

| 项 | 前 | 后 |
|---|---|---|
| 采音停更 | `hb.ts=1798175405 quiet=136 seg_age=547s` | `hb.ts=1798176199 quiet=9 seq=624050 seg_age=0s` ✅ |
| daemon 自愈 | 终止后不自愈（v33 结论） | TERM 18520 → 5320，`boot +0s asr=True say=True agent=True` ✅ |
| 18915 跨机 | 仅本机探过 | `XCONNECT 0` / `XGET 200 42318 153ms` / `0.0.0.0` 绑定 ✅ |
| 18915 自启 | `start-gateways.sh` 无登记 | `--list` 可见、`CNT=1` 无双实例 ✅ |
| TTS 主路 | 18918 优先、10993 行 retry | 18915 主路、无 `p18918` retry ✅ |
| `18911/18916` | DOWN | **仍 DOWN**（守卫如实报告，`VoiceService` 拉不起）🔴 |

**守卫输出样例**（`c2aca2715d66`）：
```
FG faces[play=DOWN,sayd=UP,health=DOWN,ctl=UP] hb.ts=1798176199 quiet=9 state=gated paused=False seq=624050 seg_age=0s
FG revive down=[18911, 18916]
FG after play=DOWN,sayd=UP,health=DOWN,ctl=UP
```

---

## 5 端口矩阵（零新端口）

| 侧 | 端口 | 状态 | 本轮用途 |
|---|---|---|---|
| LX04 | `18911` | DOWN | 守卫检测项，未强修 |
| LX04 | `18912` | UP | `/stat` 取 `synth_ms=20286` |
| LX04 | `18916` | DOWN | 守卫检测项 |
| LX04 | `18917` | UP（本机） | `/dev seq=18` `/world gen=2704` `/evo` |
| LX04 | `18990` | DOWN | kwsd2 停用，未复活 |
| MI9 | `18915` | UP `0.0.0.0` | 主路 TTS，自启已登记 |
| MI9 | `18918` | CLOSED | 不用作兜底（v33） |
| MI9 | `18901/18914/18200` | UP | 未动 |

**明确未启**：`18919` 影子 HTTP、GUI/Float 新 IPC、任何新看护口；未装 `com.termux.gui`/`com.termux.window`（v29 盖章都不存在）；未编译 APK（`build8.sh`/`build_vosk.sh` 均未跑）。

---

## 6 改动 · 备份 · 回滚（全部可一键还原）

| 改动 | 备份 | 回滚 |
|---|---|---|
| 新增 `$HOME/lx_face_guard.py` (1379B) | 无（新文件） | `rm $HOME/lx_face_guard.py` |
| `lx_recover.sh` 追加第 53 行 | `lx_recover.sh.bak_V35_20261225` (1853B) | `adb shell "cp .../lx_recover.sh.bak_V35_20261225 .../lx_recover.sh"` |
| `start-gateways.sh` 第 71 行 | `start-gateways.sh.bak_V35_20261225` | `cp .../start-gateways.sh.bak_V35_20261225 .../start-gateways.sh` |
| `wake_daemon.py:413` | `wake_daemon.py.bak_V35_20261225` | 还原 bak + `/proc` 精确 TERM 当前 pid，`lxwatch2` 自动拉回 |
| 辅助 `sg_patch_v35.py` | — | 可删（一次性） |

`lxwatch2.py` **未改**（避免动正在跑的唯一守护）；v33【5】日志路径本轮未复现失败，列为待核不盲改。

---

## 7 剩余项（按优先级，未擅自做）

1. **`18911/18916` 起不来**：capsule pid 26980 在、`L2DOverlayService` 开机已调，仍无播放/健康面 → 需读 `dumpsys activity services com.lx04.capsule` 与 capsule 内 HTTP server 归属；**不 force-stop capsule**（会碰 P0）
2. **P35N/O 修正回执待核**：用新标记复核 `_ports` 是否为 breaker-aware 版
3. **800ms 硬预算**：需区分**路由预算**（快速判主路可用）与**合成预算**（冷合成 ~2s，不能设 0.8s）；现 `timeout=8` 对全新句子偏紧（已见 `TimeoutError`），建议加 `tts_deadline_ms` 总预算 + 快速失败，属需点头改动
4. **sayd 双实例**（12350 / 29641）：`.off` 脚本与 `lxwatch2` 各拉一份，需裁决归属，未擅自杀
5. **播放期静音 `wake_asr`**、**软件 AGC（MI9 侧 pcm）**、**ITN/词典**、**唤醒 3s 仲裁**：v33 清单，未动
6. **`haru_ctl.py`** 并发注入常驻仍在第 6 位，归属未裁决
7. 目标基线 在线<1.5s / 离线<2.5s / P95<2.5s：需 `say-ms` 首字分位数验证；**清单绿灯 ≠ 画面绿灯**

---

## 8 红线与如实说明

不动 `4.py`/boot 层/Magisk 本体；不 force-stop 桌面与系统 App；不用 `workflow_dispatch`/raw 域名；不把实时切换塞 Gitee 三字段队列；不双发 A/B 同一 `cmd_id`；sensitive 只走 trusted、全灭 503 不降匿名；明文 TOKEN 不入库；**不改 `asrd.py` 选道**（v33 更正 1：奇位主麦正确）；**B1 前不动增益/阈值/模型/`LX_VAD_TAIL`**；不新增端口/插件/APK/常驻进程/框架；`timeout ≠ 没执行`、unknown 不重放。

本轮 **15 批全新标记、11 批 `ok exit=0` 回执**；F/L/N/O 无标记回执（catcher-target 盲区）→ 标执行、输出待核，**未重放、未编造**。P35F 的落地由 P35G 复核盖章、P35L 由 P35M 覆盖；**P35N 的 breaker 修正尚未拿到复核回执**，故 §3 标"待核"而非"已完成"。`user_doc` 全批「资源解析服务请求失败」仍是整条解析通道不可用，不作证据。两枚令牌仍明文，闭环稳定后建议轮换。

---

**收口**：这轮没有产出新设计稿，全部是**两端 ZeroTermux 上的文件改动 + 真机回执**。最大价值是把 v33/v34 的三条结论（保活是根因、18917 只绑本机、daemon TTS 顺序反了）变成了可验的动作：守卫在跑、自启已登记、主路已切、进程自愈被实证。剩下 `18911/18916` 两块 DOWN 面是下一单最该啃的骨头，守卫已经能逐轮报出它。
