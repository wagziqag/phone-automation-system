// HaruOverlayParams.java  [设计态参考片段 / API 27 / 未编译未装机]
// 三套 WindowManager.LayoutParams 的构建与尺度联动。
// 落地前必须用 S1 真机探针对账现有 flags / 权限 / 类名，不硬套。

package com.termux.window; // TODO: 按 S1 dex 类清单核实实际包名

import android.content.Context;
import android.graphics.PixelFormat;
import android.graphics.RectF;
import android.os.Build;
import android.view.Gravity;
import android.view.WindowManager;

public final class HaruOverlayParams {

    private HaruOverlayParams() {}

    /** W2 人物舞台：区内可点、区外下穿、不抢焦点与按键 */
    public static WindowManager.LayoutParams buildStageParams(Context ctx) {
        WindowManager.LayoutParams p = new WindowManager.LayoutParams();
        p.type = overlayType();                       // API27 -> TYPE_APPLICATION_OVERLAY
        p.format = PixelFormat.TRANSLUCENT;
        p.gravity = Gravity.TOP | Gravity.LEFT;

        // FLAG_NOT_FOCUSABLE 隐含 FLAG_NOT_TOUCH_MODAL；显式写出便于回读对账
        p.flags = WindowManager.LayoutParams.FLAG_NOT_FOCUSABLE
                | WindowManager.LayoutParams.FLAG_NOT_TOUCH_MODAL
                | WindowManager.LayoutParams.FLAG_WATCH_OUTSIDE_TOUCH  // 只旁路，不接管
                | WindowManager.LayoutParams.FLAG_HARDWARE_ACCELERATED;

        // ✗ 禁止 FLAG_NOT_TOUCHABLE：否则 Haru 自己收不到点击
        // ✗ 禁止缺 FLAG_NOT_TOUCH_MODAL：否则下层窗口收不到事件
        // ✗ 禁止吞 HOME/BACK/电源长按：FLAG_NOT_FOCUSABLE 已保证不抢按键

        p.width  = WindowManager.LayoutParams.WRAP_CONTENT;
        p.height = WindowManager.LayoutParams.WRAP_CONTENT;
        p.x = 0;
        p.y = 0;
        return p;
    }

    /** W3 装饰层：靴子/脚底阴影/启动浮层，完全不接收触摸 */
    public static WindowManager.LayoutParams buildDecorParams() {
        WindowManager.LayoutParams p = new WindowManager.LayoutParams();
        p.type = overlayType();
        p.format = PixelFormat.TRANSLUCENT;
        p.gravity = Gravity.TOP | Gravity.LEFT;
        p.flags = WindowManager.LayoutParams.FLAG_NOT_FOCUSABLE
                | WindowManager.LayoutParams.FLAG_NOT_TOUCHABLE
                | WindowManager.LayoutParams.FLAG_NOT_TOUCH_MODAL;
        p.width  = WindowManager.LayoutParams.WRAP_CONTENT;
        p.height = WindowManager.LayoutParams.WRAP_CONTENT;
        return p;
    }

    /** W1 终端窗口：保留原实现，不动（拖动/缩放/键盘/通知隐藏）。此处仅占位说明 */
    public static WindowManager.LayoutParams terminalParamsUnchanged() {
        return null; // 不构建、不覆盖；由 TermuxFloatView 原逻辑管理
    }

    private static int overlayType() {
        // API 26+ 必须用 APPLICATION_OVERLAY；API27 设备需 SYSTEM_ALERT_WINDOW 授权
        if (Build.VERSION.SDK_INT >= 26) {
            return WindowManager.LayoutParams.TYPE_APPLICATION_OVERLAY;
        }
        return WindowManager.LayoutParams.TYPE_PHONE; // 兼容分支，LX04(API27) 不走
    }

    /**
     * bounds 收缩到「人物包围盒 × scale」，与帧 Matrix、HitArea 逆变换三处同值。
     * 只在 scale 跨滞回带时调用 updateViewLayout，不是每次变化。
     */
    public static void applyBounds(WindowManager.LayoutParams p, RectF hitBox, float scale) {
        float w = hitBox.width()  * scale;
        float h = hitBox.height() * scale;
        p.width  = Math.max(1, Math.round(w));
        p.height = Math.max(1, Math.round(h));
        p.x = Math.max(0, Math.round(hitBox.left * scale));
        p.y = Math.max(0, Math.round(hitBox.top  * scale));
    }

    /** OBSCURED / PARTIALLY_OBSCURED 命中支付/密码/权限框 -> 临时把 W2 降成 NOT_TOUCHABLE */
    public static void degradeToUntouchable(WindowManager.LayoutParams p) {
        p.flags |= WindowManager.LayoutParams.FLAG_NOT_TOUCHABLE;
        // 播完当前 TTS 再降；播完恢复时清掉该位并回到 buildStageParams 的 flags 组合
    }

    public static void restoreTouchable(WindowManager.LayoutParams p) {
        p.flags &= ~WindowManager.LayoutParams.FLAG_NOT_TOUCHABLE;
        p.flags |= WindowManager.LayoutParams.FLAG_NOT_TOUCH_MODAL
                | WindowManager.LayoutParams.FLAG_WATCH_OUTSIDE_TOUCH;
    }
}
