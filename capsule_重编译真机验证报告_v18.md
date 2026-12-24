# capsule 重新编译 · 真机验证报告 v18
（2026-12-24 14:2x–14:4x CST｜接 CHECKPOINT `ckpt_20261224_140x_v17`，step=10 / offset=19）

> 本轮**真发车、真编译、真回执**。所有数字来自 receipts 原件；无数字处标「未取」。
> 通道按 ENTRY v2 §2.3：**A 优先 → 判不可用 → 记 channel_fallback → 测 B → B 执行**。

---

## 1 通道实走与降级记录

| 步 | 事实 | 证据 |
|---|---|---|
| P2 读 | `ckpt_20261224_140x_v17`，step=10 / `[██████████░░] 10/13` / offset=19 | GitHub Contents API GET |
| 判 A | 沙盒直连 `https://gitee.com/...` = **403**；但 `catcher.json ts=06:19:49Z caught=True target=c732b0a62bf7`，A 面由并发会话（芝麻域 Sesame-AG 编译流）活跃投递 | 元宝无 Gitee 写权限 → 对本次发车判 A 不可用 |
| 降级 | 记 `channel_fallback`（判据 1+5：直连 403 / catcher target 非本 id） | 按 §2.3 五步 |
| 测 B | `echo hello` 等价只读探针 `commands/yuanbao-cc20c878.json` → 回执 **`a44183f5a112` status=ok** | `YB_CAP_PRE1_END` |
| 一次 cancelled | PRE2 的 run **`51525968736` conclusion=cancelled**（并发 workflow 抢占），**未重放** | actions/runs 列表 |
| 换新命令 | PRE3 `696d2564` → **`541aa523fa0f` ok**；PRE4 `a393ffe7`→ **`f17e1320ba88` ok**（4000 字符截断，末尾标记丢失，按全量扫原件取回） | §2.4「换一条新命令串行重试」 |

**B 通道结论**：可用；但 `latest.json` 被并发回执频繁覆盖（观测到 `8a090f890549 / d6601d1dc2e5 / c995572be03d / 33681cce37a5 / 9fdc13b54059 / f17e1320ba88 …` 连续换 id），**必须按标记扫 receipts 原件**，不能用 latest 单点判。

## 2 编译前置（真机盖章）

- `build8.sh` 实际位置 **`$HOME/capsule/build8.sh`**（不是仓库内；仓库只有 `capsule_rules/`、`lx04_capsule_cmd/`）
- 现装包 `$HOME/capsule.apk` 7582802 B (Dec 22 19:20)，sha256 前16 `59be056abff0d409`
- 已有备份 `capsule_v23_orig.apk`(Dec 24 13:11)、`capsule_v23_backup_1797924026.apk`
- LX04 已装 **`versionCode=40 minSdk=26 targetSdk=27`**
- `build8.sh` 流程：aapt2 compile→link(min26/target27)→javac(-source/-target 8, classpath 仅 android.jar)→d8(tools35)→校验 5 类→打包→zipalign→apksigner(v1+v2, `debug.keystore`)
- `AndroidManifest.xml:80` 声明 `.VoskWakeReceiver`；`_vosk75/vosk.jar`(17 个 class，含 `org/vosk/Model.class`、`SpeechService.class`) 在 MI9 本地

## 3 第一次编译：真实失败（`3111a2a4fc9a`）

```
echo [YB_CAP_BUILD1_BEGIN] ... cp -p capsule.apk capsule_v23_prebuild_1798093872.apk ...
[3] javac
VoskBridge.java:2-5: package org.vosk / org.vosk.android does not exist
COMPILE FAILED rc=1 - abort
```
- 根因：**`build8.sh` 是缺 Vosk classpath 的简化版**；`VoskBridge.java` + `VoskWakeReceiver.java` 是 Vosk 按需识别遗留，v5/v6 已判「Vosk grammar 做唤醒」死路，但代码仍在 src 里
- 备份已做成：`capsule_v23_prebuild_1798093872.apk`
- `[OUT]` 空、`apksigner verify` FileNotFound → 无产物，**未装机、未覆盖任何东西**

## 4 定位正解与第二次编译：成功（`690531266d94`）

`capsule/build_vosk.sh` 是官方带依赖脚本：
```
VOSKJAR=$HOME/_vosk75/vosk.jar
JNAJAR=$HOME/_vosk_build/jna/classes.jar
javac -classpath "$JAR:$VOSKJAR:$JNAJAR" ...
```
执行 `bash capsule/build_vosk.sh $HOME/capsule` 结果：
```
[3] javac      classes: 214
[4] d8 (tools 35)
[4b] OK RecServer / RecProbe / DesktopActivity / FaceActivity / CapsuleAccessibilityService
[5] package    packed 7559330
[6] align+sign KEYSTORE=$HOME/capsule/debug.keystore
-rw------- 7574400 Dec 24 14:37 $HOME/capsule/build/capsule.apk
DONE
```
- `apksigner verify`：证书 `CN=lx04`，SHA-256 `184d34ece6dc5e1acdf77062396a9f1aa8e58351c56780a900f5fd285d07a596`
- `aapt2 dump badging`：`package: name='com.lx04.capsule' versionCode='40' versionName='40-carrier-hotload' compileSdkVersion='34'`
- 新包 sha256 前16 `a4ed8885c4a34d78`（与现装不同，重编译字节差）

## 5 复核（`574d4bb78fb8`）

| 判据 | 结果 |
|---|---|
| 旧包证书 SHA-256 | `184d34ec...596` |
| 新包证书 SHA-256 | `184d34ec...596` → **签名一致 ✅** |
| 新 dex 类面 | `VoskBridge=True RecServer=True DesktopActivity=True FaceActivity=True` |
| LX04 在跑 | `versionCode=40`（**未装机**） |

## 6 A1 灰度判定（逐条）

| 灰度硬规则 | 状态 |
|---|---|
| 签名一致 | ✅ 新旧同 `CN=lx04` 证书 |
| 原 APK 必备份 | ✅ `capsule_v23_prebuild_1798093872.apk` + 既有 `capsule_v23_orig.apk` |
| 产物回读 | ✅ verify + badging + sha |
| 一键回滚 | ✅ 现装包未动；`build/` 可 `rm -rf` 重建；备份可直接还原 |
| **versionCode 递增** | ❌ **新包仍 40 = 已装 40** → **装机不满足硬规则，本轮不安装** |
| cfg_hash 不符拒启 | 未触及（未装机） |

**结论**：编译链路与产物验证**真机通过**；**装机被 A1 灰度规则正确拦下**，不是失败。

## 7 三个值得记的发现

1. **`versionName='40-carrier-hotload'`**：manifest 已被并发会话改成"载体热加载"命名，但 **`versionCode` 没升、dex 里 `VoskBridge` 仍在** → 载体化「去业务 Java」**尚未落地**，只是命名先行。这正好印证前几轮翻案纪律：应然/命名 ≠ 实然。
2. **`build8.sh` 会真实编译失败**，正解是 `build_vosk.sh`。以后发车编译必须带 Vosk classpath，或按载体化方案真正摘除 `VoskBridge.java`+`VoskWakeReceiver.java`+manifest receiver 段（带 `.bak_HOT_*`）。
3. 并发会话在密集编译 Sesame-AG（`SES_BUILD*/SES_INST1/SES_CLOSE1` 等 run 每约 1 分钟一条），我的 PRE2 被 cancelled、latest 被覆盖 —— 与「先协调停手」纪律完全吻合。

## 8 剩余风险与下一步

- **P0 最高优先仍是 A1 采音停更处置**（`hb.json`/`seg`/`seq` 自 12:07:44 停更，13:13:25 实测 seq=587461 未变）；本轮编译未触及采音链。
- 装机要等：**递增 versionCode（改 manifest，需点头）→ 重编 → A1 灰度影子跑 → 装完回读 → 一键回滚就位**。
- 载体化去业务 Java：按 `designs/capsule_carrier_v1.md` S1 先只读探 dex 类清单/CtlServer 业务分支/双目录 diff/cfg_hash，再谈 S7 改 APK。
- 两枚令牌仍明文，闭环稳定后建议轮换。

## 9 命令与回执索引（不重放）
| 标记 | commands 文件 | 回执 id | 结果 |
|---|---|---|---|
| `YB_CAP_PRE1_END` | `yuanbao-cc20c878.json` | `a44183f5a112` | B 通道测通 |
| `YB_CAP_PRE2_END` | `yuanbao-3419c0ab.json` | — | run `51525968736` cancelled，未重放 |
| `YB_CAP_PRE3_END` | `yuanbao-696d2564.json` | `541aa523fa0f` | build8.sh/versionCode |
| `YB_CAP_PRE4_END` | `yuanbao-a393ffe7.json`→(PRE4 `696d2564` 之前) `yuanbao-...` | `f17e1320ba88` | Vosk 依赖面（4000 截断） |
| `YB_CAP_BUILD1_END` | `yuanbao-ed1f8451.json` | `3111a2a4fc9a` | 编译失败（缺 Vosk classpath） |
| `YB_CAP_PRE5_END` | `yuanbao-a393ffe7.json` | `9a3d7fa22763` | build_vosk.sh / manifest / jar |
| `YB_CAP_BUILD2_END` | `yuanbao-08a9b919.json` | `690531266d94` | **编译成功** |
| `YB_CAP_VFY1_END` | `yuanbao-af46c0ed.json` | `574d4bb78fb8` | 签名一致复核 |
