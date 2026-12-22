#!/data/data/com.termux/files/usr/bin/bash
# deploy_cmd_switch.sh —— capsule 编辑菜单底部开关：MI9 编译 → adb push → 安装 → 回读 → 双向实测
# 沙盒不编译；不动 boot 层、4.py、网关/策略；必回读、全量备份、可回滚
set -u
H=/data/data/com.termux/files/home
P=$H/capsule
LOG=$H/deploy_cmd_switch.log
ADB="adb -s 192.168.43.103:5555"
GH=https://api.github.com/repos/wagziqag/phone-automation-system/contents/lx04_capsule_cmd
exec >"$LOG" 2>&1
TS=$(date +%s)
asc(){ tr -cd '\11\12\15\40-\176'; }
say(){ echo "$(date -u +%FT%TZ) $*"; }

say "[0] START boot_layer=UNTOUCHED"
say "[A] BEFORE"
$ADB shell "dumpsys package com.lx04.capsule" </dev/null 2>&1 | grep -E "versionCode|versionName" | asc | head -3
say "[A] ML_DISABLED_LIST:"; $ADB shell "pm list packages -d" </dev/null 2>&1 | grep -i mico | asc

say "[B] PULL_FROM_GITHUB"
F=LauncherCmd.java
curl -fsSL "$GH/$F?nocache=$TS" -o "$H/_cmd_pull.json" </dev/null
python3 -c "import json,base64;open('$P/src/com/lx04/capsule/$F','wb').write(base64.b64decode(json.load(open('$H/_cmd_pull.json'))['content']))"
F=patch_capsule.py
curl -fsSL "$GH/$F?nocache=$TS" -o "$H/_cmd_pull.json" </dev/null
python3 -c "import json,base64;open('$H/$F','wb').write(base64.b64decode(json.load(open('$H/_cmd_pull.json'))['content']))"
say "[B] SHA_LOCAL=$(sha256sum "$P/src/com/lx04/capsule/LauncherCmd.java" | cut -c1-16) SIZE=$(stat -c%s "$P/src/com/lx04/capsule/LauncherCmd.java")"

say "[C] BACKUP_LX04_APK"
AP=$($ADB shell "pm path com.lx04.capsule" </dev/null 2>&1 | sed 's/^package://' | tr -d '\r' | head -1)
say "[C] APK_PATH=$AP"
$ADB pull "$AP" "$H/capsule_v23_backup_$TS.apk" </dev/null 2>&1 | tail -2 | asc
say "[C] BACKUP_SIZE=$(stat -c%s "$H/capsule_v23_backup_$TS.apk" 2>/dev/null || echo FAIL)"

say "[D] PATCH"
python3 "$H/patch_capsule.py" 2>&1 | asc

say "[E] BUILD_ON_MI9"
timeout 600 bash "$P/build8.sh" "$P" > "$H/build_cmd_switch.out" 2>&1
BRC=$?
asc < "$H/build_cmd_switch.out" | tail -25
say "[E] BUILD_RC=$BRC"
say "[E] APK=$(stat -c%s "$P/build/capsule.apk" 2>/dev/null || echo MISSING)"
say "[E] DEX_HAS_LAUNCHERCMD=$(grep -ac 'Lcom/lx04/capsule/LauncherCmd;' "$P/build/dex/classes.dex" 2>/dev/null)"
if [ ! -f "$P/build/capsule.apk" ]; then say "[E] ABORT no apk"; exit 3; fi

say "[F] PUSH_INSTALL"
$ADB push "$P/build/capsule.apk" /data/local/tmp/capsule_v24.apk </dev/null 2>&1 | tail -2 | asc
say "[F] PUSH_LOCAL_SIZE=$(stat -c%s "$P/build/capsule.apk")"
say "[F] INSTALL_OUT:"; $ADB shell "pm install -r /data/local/tmp/capsule_v24.apk" </dev/null 2>&1 | asc | head -6

say "[G] READBACK_VERSION"
$ADB shell "dumpsys package com.lx04.capsule" </dev/null 2>&1 | grep -E "versionCode|versionName|User 0:" | asc | head -5
say "[G] KEYSTORE=$(grep -o 'KEYSTORE=.*' "$H/build_cmd_switch.out" | tail -1)"
say "[G] RESTART_FACE:"; $ADB shell "am start -n com.lx04.capsule/.FaceActivity" </dev/null 2>&1 | asc | head -5
sleep 3
say "[G] RESUMED:"; $ADB shell "dumpsys activity activities" </dev/null 2>&1 | grep -E "mResumedActivity" | asc | head -3

say "[H] EDIT_UI_START"
$ADB shell "am start -n com.lx04.capsule/.MenuEditActivity" </dev/null 2>&1 | asc | head -5
sleep 2
say "[H] RESUMED_EDIT:"; $ADB shell "dumpsys activity activities" </dev/null 2>&1 | grep -E "mResumedActivity" | asc | head -3
say "[H] LOGCAT_LX04MENU:"; $ADB shell "logcat -d -t 200" </dev/null 2>&1 | grep -i "lx04menu\|lx04root" | asc | tail -12

say "[I] BIDIRECTIONAL_CMD_TEST (root su -c, equal to RootExec.sh)"
say "[I] BEFORE:"; $ADB shell "dumpsys package com.xiaomi.micolauncher" </dev/null 2>&1 | grep -E "User 0:" | asc | head -2
$ADB shell "su -c 'pm enable com.xiaomi.micolauncher'" </dev/null 2>&1 | asc | head -3
say "[I] AFTER_ON:"; $ADB shell "dumpsys package com.xiaomi.micolauncher" </dev/null 2>&1 | grep -E "User 0:" | asc | head -2
$ADB shell "su -c 'pm disable-user com.xiaomi.micolauncher'" </dev/null 2>&1 | asc | head -3
say "[I] AFTER_OFF:"; $ADB shell "dumpsys package com.xiaomi.micolauncher" </dev/null 2>&1 | grep -E "User 0:" | asc | head -2
say "[I] D_LIST:"; $ADB shell "pm list packages -d" </dev/null 2>&1 | grep -i mico | asc

say "[J] FINAL"
say "[J] CAPSULE_VER:"; $ADB shell "dumpsys package com.lx04.capsule" </dev/null 2>&1 | grep -E "versionCode|versionName" | asc | head -3
say "[J] GATEWAY=$(timeout 4 curl -s -m2 -o /dev/null -w %{http_code} http://127.0.0.1:18901/health </dev/null)"
say "[J] ROLLBACK=adb push $H/capsule_v23_backup_$TS.apk /data/local/tmp/old.apk ; pm install -r ; restore bak_cmd_$TS"
say "[9] DONE ts=$TS boot_layer=UNTOUCHED"
