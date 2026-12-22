#!/data/data/com.termux/files/usr/bin/bash
# deploy5.sh —— 修 v21 饱和缺陷：增益从「每次 read 重复放大累积 buf」改到「写 seg 前整段一次」
# 用户态；不动 boot 层；精确命中才装机；顺带只读复核词表/KWS 状态
set -u
H=$HOME; P=$PREFIX; LOG=$H/capsule_fix_sat.log
exec >"$LOG" 2>&1
echo "[0] START $(date -u +%FT%TZ) boot_layer=UNTOUCHED"
ROOT=$H/capsule; SRC=$ROOT/src/com/lx04/capsule; VS=$SRC/VoiceService.java
A="adb -s 192.168.43.103:5555"; $A connect 192.168.43.103:5555 >/dev/null 2>&1

echo "[A] BEFORE"
echo "[A] HB=$(timeout 6 $A shell "cat /storage/emulated/0/Android/data/com.lx04.capsule/files/pcm/hb.json" </dev/null | head -c 320)"
echo "[A] EV:"; timeout 8 $A shell "tail -5 /storage/emulated/0/Android/data/com.lx04.capsule/files/capsule.log" </dev/null | grep 'ev=seg' | tail -3
echo "[A] READ_CTX:"; timeout 8 sed -n '170,186p' "$VS" 2>/dev/null

echo "[B] PATCH5"
TS=$(date +%s); tar czf "$H/capsule_backup_p5_$TS.tgz" -C "$ROOT" src AndroidManifest.xml 2>/dev/null
echo "[B] BACKUP5=$H/capsule_backup_p5_$TS.tgz"
python3 - "$ROOT" <<'PY'
import sys, pathlib, re
root=pathlib.Path(sys.argv[1]); P=root/'src'/'com'/'lx04'/'capsule'
vs=P/'VoiceService.java'; s=vs.read_text(encoding='utf-8',errors='replace'); rep=[]
# 1) 撤掉 v21 打在 read 之后的重复放大行
n=len(re.findall(r'\n[ \t]*EarGate\.process\(buf, Math\.max\(0, k\)\);', s))
if n: s=re.sub(r'\n[ \t]*EarGate\.process\(buf, Math\.max\(0, k\)\);','',s); rep.append('REVERT_READ_GAIN x%d'%n)
else: rep.append('READ_GAIN_ABSENT')
# 2) 写 seg 前一次性处理整段（buf 已满，长度=buf.length）
needle='writeSeg(seq, buf);'
if 'EarGate.process(buf, buf.length)' in s: rep.append('SEG_GAIN_ALREADY')
elif s.count(needle)==1:
    m=re.search(r'^([ \t]*)'+re.escape(needle), s, re.M)
    s=s[:m.start()]+m.group(1)+'EarGate.process(buf, buf.length);\n'+s[m.start():]
    rep.append('SEG_GAIN_INSERTED')
else: rep.append('SEG_POINT_MISS hits=%d'%s.count(needle))
vs.write_text(s,encoding='utf-8')
for r in rep: print('[B]',r)
PY
POK=$(python3 - <<'PY'
import os,pathlib,re
s=(pathlib.Path(os.environ['HOME'])/'capsule/src/com/lx04/capsule/VoiceService.java').read_text(errors='replace')
print('true' if 'EarGate.process(buf, buf.length);' in s and 'EarGate.process(buf, Math.max(0, k));' not in s else 'false')
PY
)
echo "[B] PATCH_OK=$POK"
echo "[B] FIXED_CTX:"; timeout 6 sed -n '172,182p' "$VS" 2>/dev/null

echo "[C] BUILD"
python3 - "$ROOT/AndroidManifest.xml" <<'PY'
import sys,pathlib
p=pathlib.Path(sys.argv[1]); s=p.read_text(encoding='utf-8',errors='replace')
s=s.replace('android:versionCode="21"','android:versionCode="22"',1)
p.write_text(s,encoding='utf-8'); print('[C] versionCode 21->22')
PY
bash "$H/capsule/build8.sh" > "$H/capsule_build8_v22.log" 2>&1
BRC=$?; echo "[C] BUILD_RC=$BRC"; tail -8 "$H/capsule_build8_v22.log"
APK="$H/capsule/build/capsule.apk"; APKS=$H/android-sdk/build-tools/34.0.0/apksigner
echo "[C] APK_SHA=$(sha256sum "$APK" 2>/dev/null | cut -c1-16)"
"$P/bin/aapt" dump badging "$APK" 2>/dev/null | head -1

echo "[D] INSTALL"
SN=$($APKS verify --print-certs "$APK" 2>/dev/null | grep 'SHA-256' | head -1 | awk '{print $NF}')
SC=$($APKS verify --print-certs "$H/lx04_current_base.apk" 2>/dev/null | grep 'SHA-256' | head -1 | awk '{print $NF}')
if [ "$POK" = "true" ] && [ "$BRC" = "0" ] && [ -n "$SN" ] && [ "$SN" = "$SC" ]; then
  echo "[D] GATE_PASS=true"
  timeout 70 $A install -r "$APK" 2>&1 | tail -3
  sleep 7
  echo "[D] VER=$($A shell dumpsys package com.lx04.capsule 2>/dev/null | grep -m1 versionCode)"
  echo "[D] HB_AFTER=$(timeout 6 $A shell "cat /storage/emulated/0/Android/data/com.lx04.capsule/files/pcm/hb.json" </dev/null | head -c 340)"
  echo "[D] EV_AFTER:"; timeout 8 $A shell "tail -8 /storage/emulated/0/Android/data/com.lx04.capsule/files/capsule.log" </dev/null | grep 'ev=seg' | tail -5
  echo "[D] 18917=$(timeout 5 curl -s -m3 http://192.168.43.103:18917/health </dev/null | head -c 150)"
  echo "[D] 19050=$(timeout 5 curl -s -m3 http://127.0.0.1:19050/health </dev/null | head -c 280)"
  echo "[D] ROLLBACK=adb install -r $H/lx04_current_base.apk"
else echo "[D] GATE_FAIL POK=$POK BRC=$BRC -> PATCH_DEFERRED 不装机"; fi

echo "[E] KWS_AUDIT (read-only)"
echo "[E] KEYWORDS_MAIN:"; timeout 6 cat $H/kws-model/keywords.txt 2>/dev/null | head -6
echo "[E] KEYWORDS_B64:"; timeout 6 cat $H/kws-model/keywords.txt 2>/dev/null | base64 -w0 | head -c 400; echo
echo "[E] KWS_PS:"; timeout 6 ps -ef 2>/dev/null | grep -E 'kws_server' | grep -v grep | head -4
echo "[E] KWS_LOG_TAIL:"; timeout 6 tail -8 $H/kws_run.log 2>/dev/null
echo "[9] DONE $(date -u +%FT%TZ) boot_layer=UNTOUCHED"
