#!/data/data/com.termux/files/usr/bin/bash
# deploy7.sh —— 根因修复：buf 复用导致「整段放大→残留二次放大→全饱和」
# 撤销 APK 侧增益三处（保留 hb 四态），v23 装机；增益交回 MI9 桥接（历轮已实证 clamp=0）
# 用户态；不动 boot 层；精确启停 capsule；必回读
set -u
H=$HOME; P=$PREFIX; LOG=$H/capsule_v23_clean.log
exec >"$LOG" 2>&1
A="adb -s 192.168.43.103:5555"; $A connect 192.168.43.103:5555 >/dev/null 2>&1
echo "[0] START $(date -u +%FT%TZ) boot_layer=UNTOUCHED"
ROOT=$H/capsule; SRC=$ROOT/src/com/lx04/capsule; VS=$SRC/VoiceService.java

echo "[B] REVERT_GAIN"
TS=$(date +%s); tar czf "$H/capsule_backup_p7_$TS.tgz" -C "$ROOT" src AndroidManifest.xml 2>/dev/null
echo "[B] BACKUP7=$H/capsule_backup_p7_$TS.tgz"
python3 - "$ROOT" <<'PY'
import sys,pathlib,re
root=pathlib.Path(sys.argv[1]); P=root/'src'/'com'/'lx04'/'capsule'
vs=P/'VoiceService.java'; s=vs.read_text(encoding='utf-8',errors='replace'); rep=[]
a='EarGate.process(buf, buf.length);'
if s.count(a)==1: s=re.sub(r'\n[ \t]*'+re.escape(a),'',s); rep.append('SEG_GAIN_REMOVED')
else: rep.append('SEG_GAIN_MISS hits=%d'%s.count(a))
a='int r = Math.max(rms / 64, 30);'; b='int r = Math.max(rms, 30);'
if s.count(a)==1: s=s.replace(a,b,1); rep.append('NOISEFOLD_REVERTED')
else: rep.append('NOISEFOLD_MISS hits=%d'%s.count(a))
a='quietThr = Math.max(30, noiseFloor * 11 / 5);'; b='quietThr = Math.max(200, noiseFloor * 11 / 5);'
if s.count(a)==1: s=s.replace(a,b,1); rep.append('THR_REVERTED')
else: rep.append('THR_MISS hits=%d'%s.count(a))
rep.append('HB_FOURSTATE_KEPT=%s'%('EarGate.state(System.currentTimeMillis()' in s))
vs.write_text(s,encoding='utf-8')
for r in rep: print('[B]',r)
PY
POK=$(python3 - <<'PY'
import os,pathlib
s=(pathlib.Path(os.environ['HOME'])/'capsule/src/com/lx04/capsule/VoiceService.java').read_text(errors='replace')
print('true' if 'EarGate.process(' not in s and 'Math.max(rms, 30)' in s and 'Math.max(200, noiseFloor' in s else 'false')
PY
)
echo "[B] PATCH_OK=$POK"

echo "[C] BUILD"
python3 - "$ROOT/AndroidManifest.xml" <<'PY'
import sys,pathlib
p=pathlib.Path(sys.argv[1]); s=p.read_text(encoding='utf-8',errors='replace')
s=s.replace('android:versionCode="22"','android:versionCode="23"',1)
p.write_text(s,encoding='utf-8'); print('[C] versionCode 22->23')
PY
bash "$H/capsule/build8.sh" > "$H/capsule_build8_v23.log" 2>&1
BRC=$?; echo "[C] BUILD_RC=$BRC"; tail -6 "$H/capsule_build8_v23.log"
APK="$H/capsule/build/capsule.apk"; APKS=$H/android-sdk/build-tools/34.0.0/apksigner
"$P/bin/aapt" dump badging "$APK" 2>/dev/null | head -1

echo "[D] INSTALL_AND_RESTART"
SN=$($APKS verify --print-certs "$APK" 2>/dev/null | grep 'SHA-256' | head -1 | awk '{print $NF}')
SC=$($APKS verify --print-certs "$H/lx04_current_base.apk" 2>/dev/null | grep 'SHA-256' | head -1 | awk '{print $NF}')
if [ "$POK" = "true" ] && [ "$BRC" = "0" ] && [ -n "$SN" ] && [ "$SN" = "$SC" ]; then
  timeout 70 $A install -r "$APK" 2>&1 | tail -2
  timeout 20 $A shell "am force-stop com.lx04.capsule" </dev/null >/dev/null 2>&1
  sleep 2
  timeout 20 $A shell "am start-foreground-service -n com.lx04.capsule/.VoiceService" </dev/null 2>&1 | head -3
  timeout 20 $A shell "am start -n com.lx04.capsule/.FaceActivity" </dev/null 2>&1 | head -4
  sleep 8
  echo "[D] PID=$(timeout 8 $A shell "ps -A -o PID,NAME | grep com.lx04.capsule" </dev/null | tr '\n' ' ')"
  echo "[D] VER=$($A shell dumpsys package com.lx04.capsule 2>/dev/null | grep -m1 versionCode)"
  echo "[D] HB=$(timeout 6 $A shell "cat /storage/emulated/0/Android/data/com.lx04.capsule/files/pcm/hb.json" </dev/null | head -c 330)"
  echo "[D] EV:"; timeout 8 $A shell "tail -8 /storage/emulated/0/Android/data/com.lx04.capsule/files/capsule.log" </dev/null | grep 'ev=seg' | tail -5
  for p in 18917 18916 18911; do printf "[D] %s=" $p; timeout 5 curl -s -m3 -o /dev/null -w %{http_code} http://192.168.43.103:$p/health </dev/null; echo; done
  echo "[D] 19050=$(timeout 5 curl -s -m3 http://127.0.0.1:19050/health </dev/null | head -c 260)"
else echo "[D] GATE_FAIL POK=$POK BRC=$BRC -> PATCH_DEFERRED"; fi

echo "[E] MI9_UPSTREAM (read-only)"
echo "[E] BRIDGE_PS:"; timeout 6 ps -ef 2>/dev/null | grep -E 'mic_upstream_bridge|orchestrator' | grep -v grep | head -4
echo "[E] BRIDGE_LOG:"; timeout 6 tail -6 $H/mic_bridge_run.log 2>/dev/null
echo "[E] KEYWORDS:"; timeout 6 cat $H/kws-model/keywords.txt 2>/dev/null | head -4
echo "[E] ROLLBACK=adb install -r $H/lx04_current_base.apk"
echo "[9] DONE $(date -u +%FT%TZ) boot_layer=UNTOUCHED"
