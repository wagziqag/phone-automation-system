# LX04 双层舞台落地包（不编译 APK）

**用途**：按两份问答分享的建议修复并落实 `.model3.json` 双层舞台 + 互动映射到真机；沙盒不编译 APK，编译工作在 MI9（本包只落 JSON/PNG/sh 资源）。

## 真机排查结论（2026-12-22 04:17–04:20）

| 项 | 真机 |
|---|---|
| 清单路径 | `res/haru/haru_greeter_t03.model3.json`（不是 `files/haru/`） |
| 结构 | **官方结构**：`Version` 顶层，`Moc/Textures/Expressions/Motions` 在 `FileReferences` 内 |
| 贴图 | 2 张 1024×1024，合计 **0.79MB / 6MB**，已符合 ≤1024 限制 |
| `Groups` | `EyeBlink` + `LipSync:ParamMouthOpenY`（`l2d.mouth=0.0` 是驱动没接，不是模型不支持） |
| `HitAreas` | 官方 `Id`/`Name`（`HitArea`=Head、`HitArea2`=Body），**无 index** |
| `moc3` | `MOC3` magic，内含 `HitArea`/`HitArea2` 与 `B_FACE_00`/`B_BODY_001_*` Drawable 名 |
| `DisplayInfo` | 指向 `haru_greeter_t03.cdi3.json`，**真机不存在**（NO_CDI3） |
| `Expressions` | 清单写 `F01..F08`，真机实际是 `f00/f01/f03/f04/f05/f06/f07/F02`（大小写混用，缺 F03/F08）|
| `models.json` | 3 个模型，实际只有 haru 落地 |
| `avatar.html` | **无 `_capsule_stage`/`HitAreas`/`interactions`/`background`/`layers` 关键字** → 渲染层不读自定义段 |
| MI9 构建环境 | `java/javac/gradle/aapt2` 有，`android-sdk` 有；`kotlinc/sdkmanager/apktool/d8` 缺 |

校验脚本对真机原清单跑出 **12 errors / 1 warn**（`3cc9d5fa777d`）：7 个 Expressions 指向不存在、cdi3 缺、2 个 HitAreas 无 index、1 个警告无 `_capsule_stage`。

## 修复内容

**`stage.model3.json`**（新增，不覆盖原清单）：
- 保留官方 `Version/FileReferences/Groups/HitAreas` 一字不动
- **修 8 个 Expressions.File 指向真机真实文件名**（消掉 7 个 ERROR）
- **去掉 `DisplayInfo` 行**（cdi3 不存在，官方程序本就忽略此段）
- 加 `_capsule_stage`：`layers` 双层（bg z=0 static / actor z=1 live2d `"model":"."`）、`second_window:false`、fps30、1024/3层/6MB 约束、`degrade:only_down`、safe_stage、`motion_alias`/`expression_alias` 把语义名映射到真机真实文件与表情名、`fx_whitelist`
- 加 `interactions` 6 条：tap 头/身、voice `STAGE_GREET`、scene `DEVICE_ARRIVE`、`TIME_NIGHT`/`TIME_DAY` 换背景
- `HitAreas` **不编造 index**：官方 model3.json 本就不带，命中靠 moc3 内嵌 hit area 定义；文档强调的「填错 index」在真机上不适用，但 `cdi3.json` 缺失仍要记一笔

**`textures/bg_bedroom.png` / `bg_night.png`**：800×480（≤1024），补齐文档说的「缺背景文件」；夜景由 `stage_set` 动态切换。

**`互动映射与广播.json`**：标准指令表 + Android 8.0+ 显式广播约定（`-n com.lx04.capsule/.StageReceiver`）、LX04 约束、HitAreas 核对说明、回滚清单。

**`lx04-model-check.sh`**：适配官方 `FileReferences` 结构；查 JSON/官方字段/引用文件/PNG≤1024/≤3层/≤6MB/HitAreas/interactions.do 白名单/不开第二窗口/降级只降不升。本地 2 种故意弄坏样例测试通过。

**`deploy_stage.sh`**：MI9 侧拉 GitHub（匿名 contents API + no-cache + git blob sha 回读）→ 用真机 pull 镜像作资源根跑校验 → `adb push` 只新增文件 → **必回读** → 审计。不改 `learn.json`、不覆盖原清单、不重启服务、不编译 APK。

## 生效边界（人审项）

1. **渲染层不读 `_capsule_stage`**：`avatar.html` 无相关关键字，双层/互动要生效需改 HTML/JS，或在 MI9 编译 `StageReceiver` 与舞台 Service（红线 v2 已解除 APK 限制，编译工作在 MI9）
2. **切清单**：`learn.json` 的 `model` 仍指向 `haru/haru_greeter_t03.model3.json`；切成 `haru/stage.model3.json` 属人审动作，会触发渲染切换
3. **HitAreas.index**：若要按文档模板填 index，需 Cubism Viewer 打开 moc3 查真实 Drawable 序号；本包不编造
4. `cdi3.json` 仍缺（不影响官方程序出人，但 Drawable 序号无来源）

## 回滚

删 `res/haru/stage.model3.json`、`res/haru/互动映射与广播.json`、`res/haru/textures/`；原清单 `haru_greeter_t03.model3.json` 与本包备份 `.bak_stage` 都在。
