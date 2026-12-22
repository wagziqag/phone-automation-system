#!/data/data/com.termux/files/usr/bin/bash
# deploy_menu_toggle.sh —— 把已注入的 LauncherCmd 开关编译进 capsule 并安装
# 现状：MenuEditActivity 最下面已有 root.addView(LauncherCmd.build(this));
#       LauncherCmd.java / RootExec.java 已在 src；缺的只是重编译 + 安装 + 回读
# 纪律：原 APK 必备份 / 同签名 / versionCode 递增 / 必回读 / 一键回滚 / 不改 src 接线
set -u
H=/data/data/com.termux/files/home
P=$H/capsule
D=$P/src/com/lx04/capsule
DEV=192.168.43.103:5555
LOG=$H/menu_toggle_deploy.log
BLD=$H/menu_toggle_build.log
SDK=$H/android-sdk
exec >"$LOG" 2>&1
TS=$(date +%s)
asc(){ tr -cd '\11\12\15\40-\176'; }

echo "[0] START $(date -u +%FT%TZ) boot_layer=UNTOUCHED no_src_edit=true"
echo "[A] BEFORE"
echo "[A] DEV=$(timeout 10 adb -s $DEV get-state </dev/null 2>&1 | asc)"
echo "[A] INSTALLED:"; timeout 20 adb -s $DEV shell "dumpsys package com.lx04.capsule" </dev/null 2>&1 | asc | grep -iE 'versionName|versionCode|codePath' | head -5
echo "[A] SRC_WIRE=$(timeout 8 grep -c 'LauncherCmd.build' $D/MenuEditActivity.java 2>/dev/null)"
echo "[A] SRC_LAUNCHER=$(timeout 8 grep -c 'pm enable' $D/LauncherCmd.java 2>/dev/null)"
echo "[A] ROOTEXEC=$(timeout 8 grep -c 'new ProcessBuilder' $D/RootExec.java 2>/dev/null)"
echo "[A] MANIFEST_BEFORE=$(timeout 6 grep -oE 'android:versionCode="[0-9]+"|android:versionName="[^"]+"' $P/AndroidManifest.xml 2>/dev/null | asc | tr '\n' ' ')"
echo "[A] MICO_DISABLED=$(timeout 12 adb -s $DEV shell 'pm list packages -d' </dev/null 2>&1 | asc | grep -ci micolauncher)"

echo "[B] BACKUP_INSTALLED_APK"
BP=$(timeout 20 adb -s $DEV shell "dumpsys package com.lx04.capsule" </dev/null 2>&1 | asc | grep -o 'codePath=[^ ]*' | head -1 | cut -d= -f2)
echo "[B] CODEPATH=$BP"
timeout 90 adb -s $DEV pull "$BP/base.apk" "$H/capsule_v23_backup.apk" </dev/null 2>&1 | asc | tail -3
echo "[B] BACKUP_SIZE=$(stat -c%s "$H/capsule_v23_backup.apk" 2>/dev/null || echo 0)"
echo "[B] BACKUP_CERT=$(timeout 25 $SDK/build-tools/34.0.0/apksigner verify --print-certs "$H/capsule_v23_backup.apk" 2>/dev/null | asc | grep -i 'SHA-256' | head -1)"

echo "[C] VERSION_BUMP (exact, backup)"
cp "$P/AndroidManifest.xml" "$H/AndroidManifest.xml.bak_menu_$TS"
python3 - "$P/AndroidManifest.xml" <<'PY'
import sys, pathlib, re
p = pathlib.Path(sys.argv[1]); s = p.read_text(encoding='utf-8', errors='replace')
m = re.search(r'android:versionCode="(\d+)"', s)
old = int(m.group(1)) if m else 0
s2 = re.sub(r'android:versionCode="\d+"', 'android:versionCode="%d"' % (old+1), s, count=1)
s2 = re.sub(r'android:versionName="[^"]*"', 'android:versionName="%s"' % ('%s-menu-toggle' % old), s2, count=1)
if s2 == s: print('[C] NO_CHANGE'); raise SystemExit(0)
p.write_text(s2, encoding='utf-8')
print('[C] BUMPED', old, '->', old+1)
PY
echo "[C] MANIFEST_AFTER=$(timeout 6 grep -oE 'android:versionCode="[0-9]+"|android:versionName="[^"]+"' $P/AndroidManifest.xml 2>/dev/null | asc | tr '\n' ' ')"

echo "[D] BUILD (build8.sh full javac+d8)"
timeout 600 bash "$P/build8.sh" "$P" >"$BLD" 2>&1
echo "[D] BUILD_RC=$?"
echo "[D] BUILD_TAIL:"; timeout 8 tail -22 "$BLD" 2>/dev/null | asc
echo "[D] JAVAC_ERR=$(timeout 8 grep -c 'error:' "$P/build/javac.log" 2>/dev/null)"
echo "[D] CLASS_COUNT=$(timeout 8 find "$P/build/classes" -name '*.class' 2>/dev/null | wc -l)"
echo "[D] DEX_LAUNCHERCMD=$(timeout 8 grep -aq 'Lcom/lx04/capsule/LauncherCmd;' "$P/build/dex/classes.dex" 2>/dev/null && echo YES || echo NO)"
echo "[D] DEX_ROOTEXEC=$(timeout 8 grep -aq 'Lcom/lx04/capsule/RootExec;' "$P/build/dex/classes.dex" 2>/dev/null && echo YES || echo NO)"
echo "[D] APK_SIZE=$(stat -c%s "$P/build/capsule.apk" 2>/dev/null || echo 0)"
echo "[D] NEW_CERT=$(timeout 25 $SDK/build-tools/34.0.0/apksigner verify --print-certs "$P/build/capsule.apk" 2>/dev/null | asc | grep -i 'SHA-256' | head -1)"

echo "[E] INSTALL"
timeout 180 adb -s $DEV install -r -t "$P/build/capsule.apk" </dev/null 2>&1 | asc | tail -8
echo "[E] INSTALL_RC=$?"

echo "[F] READBACK"
echo "[F] INSTALLED:"; timeout 20 adb -s $DEV shell "dumpsys package com.lx04.capsule" </dev/null 2>&1 | asc | grep -iE 'versionName|versionCode|codePath' | head -5
echo "[F] ENABLED_STATE=$(timeout 15 adb -s $DEV shell "dumpsys package com.lx04.capsule" </dev/null 2>&1 | asc | grep -iE 'User 0:|enabled=' | head -5)"
echo "[F] PKG_PRESENT=$(timeout 12 adb -s $DEV shell 'pm list packages com.lx04.capsule' </dev/null 2>&1 | asc | grep -c 'com.lx04.capsule')"
echo "[F] LOGCAT:"; timeout 18 adb -s $DEV shell "logcat -d -t 300" </dev/null 2>&1 | asc | grep -iE 'lx04menu|launcher_toggle|lx04root' | tail -8
echo "[F] MICO_DISABLED_AFTER=$(timeout 12 adb -s $DEV shell 'pm list packages -d' </dev/null 2>&1 | asc | grep -ci micolauncher)"

echo "[G] ROLLBACK_INFO"
echo "[G] ROLLBACK=adb -s $DEV install -r -t $H/capsule_v23_backup.apk ; cp $H/AndroidManifest.xml.bak_menu_$TS $P/AndroidManifest.xml"
echo "[G] SRC_WIRE_STILL=$(timeout 8 grep -c 'LauncherCmd.build' $D/MenuEditActivity.java 2>/dev/null)"
echo "[G] NOTE=toggle UI not clicked; user chooses on/off in edit menu"
echo "[9] DONE $(date -u +%FT%TZ)"
