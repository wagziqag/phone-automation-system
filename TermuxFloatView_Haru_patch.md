# Termux:Float → Haru 载体 · 源码级 patch 设计（设计态，未编译未装机）

> ⚠️ 类名/包路径基于公开资料的通用结构推断，**未经 LX04 真机 dex 反编译核实**。落地前必须先跑 S1 探针（`dumpsys package com.termux.window`、`unzip -l` classes.dex 类清单、`termux.float.properties` 现值、`haru_core.js` 全文）对账，类名不一致则按实际类名平移，不硬套。
> GPLv3 衍生作品：保留 LICENSE、源码可得、同许可证；不能只丢二进制。

## 1 改动清单（5 文件 + 1 新增）

| 文件 | 动作 |
|---|---|
| `AndroidManifest.xml` | 确认/补 `SYSTEM_ALERT_WINDOW`；`versionCode` 递增（v18 教训） |
| `TermuxFloatService.java`（或实际 Service 类） | 增 `haruStageView` 生命周期管理 |
| **新增 `HaruStageView.java`** | Canvas/TextureView 帧舞台 + 命中 + Matrix |
| `TermuxFloatView.java` | **不动**（保留终端拖动/缩放/通知隐藏） |
| `termux.float.properties` | 增 `haru.*` 扩展键，合并非覆盖 |
| `res/...` / 通知 | 增「隐藏舞台」项，与终端隐藏分离 |

## 2 TermuxFloatService 增量（伪 diff）

```java
// fields
private HaruStageView haruStageView;
private WindowManager.LayoutParams stageParams;
private volatile boolean stageAttached = false;

// onCreate / onShow: after terminal view addView
void attachStage() {
    if (stageAttached) return;
    try {
        stageParams = HaruOverlayParams.buildStageParams(getApplicationContext());
        haruStageView = new HaruStageView(this);
        haruStageView.setScaleProvider(HaruScale.read());   // haru_scale.json 唯一真值源
        WindowManager wm = (WindowManager) getSystemService(WINDOW_SERVICE);
        wm.addView(haruStageView, stageParams);
        stageAttached = true;
    } catch (Throwable t) {
        // API27 SYSTEM_ALERT_WINDOW 未授权会静默/抛异常 -> 只记事件，不崩溃终端
        stageAttached = false;
        ZtEvents.emit("stage_attach_fail", type(t));
    }
}

// 与终端隐藏分离：通知里「隐藏舞台」只调这个，不动 terminal view
void detachStage() {
    if (!stageAttached) return;
    try { ((WindowManager) getSystemService(WINDOW_SERVICE)).removeView(haruStageView); }
    catch (Throwable t) { ZtEvents.emit("stage_detach_fail", type(t)); }
    finally { haruStageView = null; stageAttached = false; }
}

// onDestroy 必须对称，防孤儿窗口
@Override public void onDestroy() { detachStage(); super.onDestroy(); }
```

**要点**：`addView/removeView` 必须 try/finally 对称；`stageAttached` volatile；任何失败只上报 `/dev kind=float_state`，**不重启终端会话、不碰 P0 链**。

## 3 新增 HaruStageView（骨架）

```java
public class HaruStageView extends View {
    private final Matrix matrix = new Matrix();
    private float scale = 1.0f;
    private FramePack pack;              // MI9 预渲染帧包，size_gate 通过后才载入
    private RectF hitBox = new RectF();  // 人物包围盒（未乘逆变换前）

    @Override protected void onDraw(Canvas c) {
        // 只播帧，不解析 moc3；口型三档与 scale 正交，不相乘
        if (pack != null) pack.draw(c, matrix, mouthLevel());
    }

    @Override public boolean onTouchEvent(MotionEvent e) {
        // 逆变换：屏幕坐标 -> 帧坐标，再查 HitArea（Id/Name，不编 index）
        float[] p = {e.getX(), e.getY()};
        Matrix inv = new Matrix(); matrix.invert(inv); inv.mapPoints(p);
        if (!hitBox.contains(p[0], p[1])) return false;   // 窗口内但人物外：不下穿也不提交
        ZtEvents.emit("touch", "id=" + hitByName(p[0], p[1]));
        return true;
    }

    void setScale(float s) {
        // 跨滞回带才 updateViewLayout，不是每次变化
        scale = clamp(s, HaruScale.min(), HaruScale.max());
        matrix.setScale(scale, scale);
        HaruOverlayParams.applyBounds(stageParams, hitBox, scale);  // bounds/Matrix/HitArea 三处同值
        invalidate();
    }
}
```

**不引框架**：不用 Cubism/Web SDK（Chrome 61 跑不了、Native Core 仅 arm64、LX04 是 armeabi-v7a）。

## 4 事件与同步（不另起总线）

- `ZtEvents.emit` → 写 `$HOME/ztfloat/events.jsonl`（**本地 spool，非权威**），由 shim 转发到 `18917/dev` 的 `kind=hotload|scale|touch|float_state`
- 权威账本仍是 `state/EVENTS.jsonl`；Float **绝不直接写** `CHECKPOINT.json`
- `msg_id` 60s 去重；`schema_ver` 不匹配走兼容分支，不当「从头执行」

## 5 属性扩展（合并，非覆盖）

```properties
# ~/.termux/termux.float.properties 追加；已有键不动
haru.stage.enabled=true
haru.scale.default=0.75
haru.scale.min=0.5
haru.scale.max=1.5
haru.decor.enabled=true
haru.framepack.url=<MI9 manifest v2 路径>
```
落地前 `cp ~/.termux/termux.float.properties ~/.termux/termux.float.properties.bak_FLOAT_<时刻>`。

## 6 失败即停判据

`SYSTEM_ALERT_WINDOW` 未授权 / 证书不一致 / `versionCode <= installed` / class 清单缺 `HaruStageView` / `haru_scale.json` 解析失败 / `size_gate` 否决 → **一律不装机**，回退到 R9（v26 shim 保底）。

## 7 与连续对话/世界/学习的关系

Float **不接管**话轮（`BYE`/lease/ECHO_ACK 仍在原链）；只显示四态；消费 `evo.json`/`interact.json`/`18917/world` 不反写；只上报 `learn_events.jsonl` 不上线改权重。
