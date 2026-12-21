# LX04 双层舞台落地包 v3（不编译 APK）

**用途**：按两份问答分享（含本轮"纠正背景位置 / 取消 6MB / 视差 / 两层同换 / 0.4s 保护 / 30 项自检"）修复并落到真机；沙盒不编译 APK，编译工作在 MI9。本包只落 JSON / PNG / sh / py 资源。

## 文件

| 文件 | 作用 |
|---|---|
| `stage.model3.json` | **主清单**：官方 `Version/FileReferences/Groups/HitAreas` 保留；`_capsule_stage` 三层（bg_far/bg_near/actor）+ 运行时内存策略 + 5 阶降级 + 视差 + 双层配对 + 语音纪律 + 走位；10 条 `interactions` |
| `stage_fallback.model3.json` | **保底舞台**：单层静态背景、15fps、关大部分互动，绝不黑屏 |
| `互动映射与广播.json` | 标准指令 + Android 8.0+ 显式广播约定 + 内存/视差/语音纪律 + 待办与回滚 |
| `舞台说明.md` | 与清单同目录的舞台说明文件（改了什么、字段速查、真机现状、如实说明、生效顺序） |
| `stage-selftest.py` | **30 项自检**（纯标准库）：内存不够仍画得出人物、两层背景在人物后、停电开灯被拦、非法走位整句撤回、两次解析一致、老设备写法 |
| `lx04-model-check.sh` | 清单校验：官方字段/引用文件/贴图≤1024/≤3层/无硬上限/降级阶梯/视差/配对/交互白名单 |
| `textures/bg_bedroom.png`、`bg_night.png` | 占位背景 800×480（≤1024），真机应换 Cubism 导出的真实素材 |
| `deploy_stage.sh` | MI9 侧：匿名 contents API 拉取（no-cache + git blob sha 回读）→ 用真机 pull 镜像作资源根跑校验与 30 项 → `adb push` → **必回读** → 审计 |

## 真机排查要点（2026-12-22 04:17–04:35）

- 清单在 `files/res/haru/haru_greeter_t03.model3.json`，官方 `FileReferences` 结构；贴图已 1024×1024、0.79MB
- `DisplayInfo` 指向的 `cdi3.json` 不存在；Expressions 大小写与真机文件名不符（本包已修 8 处）
- `HitAreas` 官方 `Id/Name` 无 index；moc3 内嵌 `HitArea`/`HitArea2` 命中定义，**不编造 index**
- `MemTotal 996900 kB` / `MemAvailable 331440 kB` → 写死 6MB 无意义，改运行时测量
- `l2d.on=0`、`l2d.mouth=0.0`、`learn.json.model` 仍指原清单 → **画面未生效**
- `avatar.html` 已有 `tier='full'`/`DEGRADE 0..2`/`degrade()`/`fallback()`/`speakStart|speakEnd|mouth` API → 渲染侧有降级与回退接口可对接
- 上一轮"三个 HTML 全 0 命中"是 `grep "\|"` 在 toybox 不生效的**探针方言坑**，用 `-E`/`grep -F` 重查后已纠正

## 部署（MI9 侧执行）

```bash
cd $HOME && sh deploy_stage.sh
```
前置：`$HOME/lx04_stage_probe/res/haru` 为上一次从 LX04 pull 的资源镜像（脚本会用 `textures/` 补齐并跑校验）。

## 边界

- 未编译 APK、未改签名、未重启服务；原清单与 `.bak_stage` 保持 `IDENTICAL`，`learn.json` 未动
- **双层舞台与互动映射未生效**：`l2d.on=0`、清单未切、日志无加载痕迹
- 30/30 是**清单/纪律层**绿灯，不是画面绿灯；演示页与背景图均为占位素材
- 语音识别未打通；官方人物动画工具在 LX04（32 位旧图形接口）用不了
