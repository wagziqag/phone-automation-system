package com.lx04.capsule;

import android.app.Activity;
import android.content.Context;
import android.content.pm.PackageManager;
import android.graphics.Color;
import android.util.Log;
import android.util.TypedValue;
import android.view.Gravity;
import android.view.View;
import android.view.ViewGroup;
import android.widget.CompoundButton;
import android.widget.LinearLayout;
import android.widget.Switch;
import android.widget.TextView;

/**
 * 编辑菜单最底部：原厂桌面(MicoLauncher) 开关。
 * 开 = pm enable；关 = pm disable-user（绝不用系统级 pm disable，避免设置页全灰）。
 * 命令调用统一走 RootExec.sh(su -c)，状态用 PackageManager 回读；回读不符即还原开关且不落档。
 */
public class LauncherCmd {

    private static final String TAG = "lx04menu";
    private static final String PKG = "com.xiaomi.micolauncher";
    private static final String SP_KEY = "mico_launcher_on";
    private static final String CMD_ON = "pm enable " + PKG;
    private static final String CMD_OFF = "pm disable-user " + PKG;

    /** 真实启用态，零 root 读取；异常时退回上次的落档值 */
    static boolean readState(Context c) {
        try {
            int st = c.getPackageManager().getApplicationEnabledSetting(PKG);
            return st == PackageManager.COMPONENT_ENABLED_STATE_ENABLED
                    || st == PackageManager.COMPONENT_ENABLED_STATE_DEFAULT;
        } catch (Throwable t) {
            Log.i(TAG, "readState err " + t);
            return MenuStore.sp(c).getBoolean(SP_KEY, false);
        }
    }

    private static int dp(Context c, float v) {
        return Math.round(v * c.getResources().getDisplayMetrics().density);
    }

    static View build(final Activity a) {
        LinearLayout box = new LinearLayout(a);
        box.setOrientation(LinearLayout.HORIZONTAL);
        box.setGravity(Gravity.CENTER_VERTICAL);
        box.setPadding(dp(a, 6), dp(a, 16), dp(a, 6), dp(a, 6));

        LinearLayout txt = new LinearLayout(a);
        txt.setOrientation(LinearLayout.VERTICAL);
        TextView t = new TextView(a);
        t.setText("原厂桌面 MicoLauncher");
        t.setTextSize(TypedValue.COMPLEX_UNIT_SP, 14);
        t.setTextColor(Color.parseColor("#111111"));
        TextView s = new TextView(a);
        s.setText("开=pm enable / 关=pm disable-user（系统设置仍可启用）");
        s.setTextSize(TypedValue.COMPLEX_UNIT_SP, 10);
        s.setTextColor(Color.parseColor("#666666"));
        txt.addView(t);
        txt.addView(s);

        final Switch sw = new Switch(a);
        sw.setChecked(readState(a));

        final CompoundButton.OnCheckedChangeListener[] holder =
                new CompoundButton.OnCheckedChangeListener[1];
        holder[0] = new CompoundButton.OnCheckedChangeListener() {
            @Override
            public void onCheckedChanged(final CompoundButton b, final boolean on) {
                final String cmd = on ? CMD_ON : CMD_OFF;
                new Thread(new Runnable() {
                    @Override
                    public void run() {
                        boolean ok = RootExec.sh(cmd);
                        final boolean real = readState(a);
                        Log.i(TAG, "launcher_toggle want=" + on + " cmd=" + cmd
                                + " rc_ok=" + ok + " readback=" + real);
                        a.runOnUiThread(new Runnable() {
                            @Override
                            public void run() {
                                if (real != on) {
                                    b.setOnCheckedChangeListener(null);
                                    b.setChecked(real);
                                    b.setOnCheckedChangeListener(holder[0]);
                                    Log.i(TAG, "launcher_toggle REVERT mismatch");
                                } else {
                                    MenuStore.sp(a).edit().putBoolean(SP_KEY, on).apply();
                                }
                            }
                        });
                    }
                }, "launcher-toggle").start();
            }
        };
        sw.setOnCheckedChangeListener(holder[0]);

        box.addView(txt, new LinearLayout.LayoutParams(0,
                ViewGroup.LayoutParams.WRAP_CONTENT, 1f));
        box.addView(sw, new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.WRAP_CONTENT,
                ViewGroup.LayoutParams.WRAP_CONTENT));
        return box;
    }
}
