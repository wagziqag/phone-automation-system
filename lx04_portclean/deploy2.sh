#!/data/data/com.termux/files/usr/bin/bash
# deploy2.sh —— 用户态；kotlinc 可用性修复 + 清掉残余幽灵端口引用 + v19 重编译 + 真机安装必回读
# 不动 boot 层：~/.termux/boot、Magisk service.d、boot 分区一律不写
set -u
H=$HOME; P=$PREFIX; LOG=$H/capsule_portclean2.log
exec >"$LOG" 2>&1
echo "[0] START $(date -u +%FT%TZ) boot_layer=UNTOUCHED"

# ---- A. kotlinc 真正可用（jansi 原生库报错，照 Termux 官方 build.sh 加 -Dkotlin.colors.enabled=false） ----
echo "[A] KOTLINC_FIX"
K=$P/opt/kotlin/bin/kotlinc
python3 - "$K" <<'PY'
import sys
p=sys.argv[1]; s=open(p,encoding='utf-8',errors='replace').read()
if '-Dkotlin.colors.enabled=false' not in s:
    lines=s.splitlines()
    # 插在最后一行 exec 之前（Termux 官方就是 '$ i\' 插到末尾前）
    idx=max([i for i,l in enumerate(lines) if l.strip().startswith(('exec ','java '))] or [len(lines)-1])
    lines.insert(idx, 'JAVA_OPTS="$JAVA_OPTS -Dkotlin.colors.enabled=false"')
    open(p,'w',encoding='utf-8').write('\n'.join(lines)+'\n')
    print('[A] PATCHED')
else: print('[A] ALREADY_OK')
PY
echo "[A] VERSION: $(timeout 25 kotlinc -version 2>&1 | tr '\n' ' ' | head -c 200)"
echo 'fun main(){println("KOTLINC_OK_LX04")}' > "$H/kotlinc_dl/hello.kt"
timeout 60 kotlinc "$H/kotlinc_dl/hello.kt" -include-runtime -d "$H/kotlinc_dl/hello.jar" 2>&1 | head -4
echo "[A] RUN: $(timeout 15 java -jar $H/kotlinc_dl/hello.jar 2>&1 | head -1)"

# ---- B. 清掉残余幽灵端口引用（8083 / 18900 / 18902） ----
echo "[B] PATCH2"
TS=$(date +%s); tar czf "$H/capsule_backup_p2_$TS.tgz" -C "$H/capsule" src AndroidManifest.xml skills 2>/dev/null
echo "[B] BACKUP2=$H/capsule_backup_p2_$TS.tgz"
python3 - "$H/capsule" <<'PY'
import sys, pathlib
root=pathlib.Path(sys.argv[1]); P=root/'src'/'com'/'lx04'/'capsule'
f=P/'PanelActivity.java'
if f.exists():
    s=f.read_text(encoding='utf-8',errors='replace')
    a='wv.loadUrl("http://127.0.0.1:8083/panel");'
    b='wv.loadUrl("http://127.0.0.1:18917/desk");'
    print('[B] PanelActivity loadUrl x%d' % s.count(a)); s=s.replace(a,b)
    s=s.replace('原实现只加载 http://127.0.0.1:8083/panel，该端口停摆时面板整块不可用；',
                '原实现只加载已核销的幽灵端口 8083/panel，该端口停摆时面板整块不可用；')
    f.write_text(s,encoding='utf-8')
sk=root/'skills'/'model-gateway.md'
if sk.exists():
    s=sk.read_text(encoding='utf-8',errors='replace')
    s=s.replace('http://127.0.0.1:18900/v1','http://127.0.0.1:18901/v1（18900 已核销）')
    s=s.replace('--port 18900 --lan --lan-port 18902','--port 18901（18900/18902 已核销）')
    s=s.replace('18900 与 18902 的 `/v1/models`','18901 的 `/v1/models`')
    sk.write_text(s,encoding='utf-8'); print('[B] model-gateway.md updated')
m=root/'AndroidManifest.xml'; s=m.read_text(encoding='utf-8',errors='replace')
s=s.replace('android:versionCode="18"','android:versionCode="19"',1)
m.write_text(s,encoding='utf-8'); print('[B] versionCode 18->19')
PY
echo "[B] GHOST_LEFT:"; grep -rnE '18912|18913|:8083|18900|18902|1883|18765|:8022' "$H/capsule/src" "$H/capsule/AndroidManifest.xml" "$H/capsule/skills" 2>/dev/null | grep -v '已核销' | head -15
echo "[B] versionCode=$(grep -o 'android:versionCode="[0-9]*"' "$H/capsule/AndroidManifest.xml" | head -1)"

# ---- C. 重编译 v19 ----
echo "[C] BUILD"
bash "$H/capsule/build8.sh" > "$H/capsule_build8_v19.log" 2>&1
echo "[C] BUILD_RC=$?"; tail -8 "$H/capsule_build8_v19.log"
APK="$H/capsule/build/capsule.apk"
APKS=$H/android-sdk/build-tools/34.0.0/apksigner
echo "[C] APK_SIZE=$(stat -c%s "$APK" 2>/dev/null) SHA=$(sha256sum "$APK" 2>/dev/null | cut -c1-16)"
echo "[C] SIG_NEW=$($APKS verify --print-certs "$APK" 2>/dev/null | grep 'SHA-256' | head -1 | awk '{print $NF}')"
echo "[C] SIG_CUR=$($APKS verify --print-certs "$H/lx04_current_base.apk" 2>/dev/null | grep 'SHA-256' | head -1 | awk '{print $NF}')"
"$P/bin/aapt" dump badging "$APK" 2>/dev/null | head -1

# ---- D. 真机安装 + 必回读 ----
echo "[D] INSTALL"
A="adb -s 192.168.43.103:5555"; $A connect 192.168.43.103:5555 >/dev/null 2>&1
SIG_NEW=$($APKS verify --print-certs "$APK" 2>/dev/null | grep 'SHA-256' | head -1 | awk '{print $NF}')
SIG_CUR=$($APKS verify --print-certs "$H/lx04_current_base.apk" 2>/dev/null | grep 'SHA-256' | head -1 | awk '{print $NF}')
if [ -n "$SIG_NEW" ] && [ "$SIG_NEW" = "$SIG_CUR" ]; then
  echo "[D] SIG_MATCH=true"
  timeout 70 $A install -r "$APK" 2>&1 | tail -4
  sleep 4
  echo "[D] READBACK versionCode=$($A shell dumpsys package com.lx04.capsule 2>/dev/null | grep -m1 versionCode)"
  echo "[D] READBACK pm_path=$($A shell pm path com.lx04.capsule 2>/dev/null | head -1)"
  echo "[D] HEALTH_18917=$(timeout 5 curl -s -m3 http://192.168.43.103:18917/health </dev/null | head -c 200)"
  echo "[D] LISTEN:"; timeout 10 $A shell netstat -tlnp 2>/dev/null | grep LISTEN | grep -E '18916|18911|18917|5555|5037|8022|1995|1999' | head -14
  echo "[D] ROLLBACK_FILE=$H/lx04_current_base.apk (adb install -r 即可一键回滚)"
else echo "[D] SIG_MISMATCH abort_install"; fi

# ---- E. 端口裁决表（真机实测，只输出不动作） ----
echo "[E] PORT_VERDICT"
echo "[E] KEEP-LX04 5555 adbd / 18916 RecServer / 18911 PlayServer / 18917 CtlServer / 5037 loopback"
echo "[E] KEEP-MI9 18914 asrd / 19050 kws / 18901 gw"
echo "[E] GHOST(config/or-doc no listener) 18912 18913 18900 18902 1883 8083 18765 8000 8080"
echo "[E] ORPHAN-LX04 8022 sshd 0.0.0.0 —— 人审项，本轮不动（除去 boot 层）"
echo "[9] DONE $(date -u +%FT%TZ) boot_layer=UNTOUCHED"
