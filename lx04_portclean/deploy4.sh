#!/data/data/com.termux/files/usr/bin/bash
# deploy4.sh —— P0 精确靶点：VoiceService 增益×64 + 折回噪声底 + 门限下调 + hb 四态
# 用户态；不动 boot 层；每处替换要求唯一命中，否则 PATCH_DEFERRED 不装机
set -u
H=$HOME; P=$PREFIX; LOG=$H/capsule_ear_v21.log
exec >"$LOG" 2>&1
echo "[0] START $(date -u +%FT%TZ) boot_layer=UNTOUCHED"
ROOT=$H/capsule; SRC=$ROOT/src/com/lx04/capsule; VS=$SRC/VoiceService.java
A="adb -s 192.168.43.103:5555"; $A connect 192.168.43.103:5555 >/dev/null 2>&1

# ---- A. 打印靶点片段（回执自带源码证据） ----
echo "[A] TARGET_SNIPPET"
timeout 8 sed -n '168,192p' "$VS" 2>/dev/null
echo "[A] FEED/HB"
timeout 8 sed -n '274,306p' "$VS" 2>/dev/null
timeout 8 sed -n '322,334p' "$VS" 2>/dev/null
echo "[A] HB_BEFORE"; timeout 6 $A shell "cat /storage/emulated/0/Android/data/com.lx04.capsule/files/pcm/hb.json" </dev/null | head -c 300; echo

# ---- B. 精确补丁 ----
echo "[B] PATCH4"
TS=$(date +%s); tar czf "$H/capsule_backup_p4_$TS.tgz" -C "$ROOT" src AndroidManifest.xml 2>/dev/null
echo "[B] BACKUP4=$H/capsule_backup_p4_$TS.tgz"
python3 - "$ROOT" <<'PY'
import sys, pathlib, re
root=pathlib.Path(sys.argv[1]); P=root/'src'/'com'/'lx04'/'capsule'
vs=P/'VoiceService.java'; eg=P/'EarGate.java'
rep=[]
# 0) EarGate 改为全样本增益 ×64（VoiceService 是 CHANNEL_IN_MONO，不是 2 通道交错）
s=eg.read_text(encoding='utf-8',errors='replace')
if 'public static final double GAIN = 16.0;' in s:
    s=s.replace('public static final double GAIN = 16.0;','public static final double GAIN = 64.0;',1)
    s=s.replace('for (int i = 0; i < n; i += 2) {','for (int i = 0; i < n; i++) {',1)
    eg.write_text(s,encoding='utf-8'); rep.append('EARGATE_GAIN64_FULLSAMPLE')
else: rep.append('EARGATE_ALREADY_OR_MISS')
# 1) 撤掉 v20 打偏的两处插入（RecServer / RecProbe 请求式采音，非 seg 链）
for f in P.glob('*.java'):
    if f.name in ('EarGate.java','VoiceService.java'): continue
    s=f.read_text(encoding='utf-8',errors='replace')
    if 'EarGate.process(' not in s: continue
    s2=re.sub(r'\n[ \t]*EarGate\.process\([^\n]*\);','',s)
    if s2!=s: f.write_text(s2,encoding='utf-8'); rep.append('REVERT_OFFTARGET '+f.name)
s=vs.read_text(encoding='utf-8',errors='replace')
# 2) 在常驻采音 r.read 之后插增益
needle='int k = r.read(buf, filled, buf.length - filled);'
if s.count(needle)==1 and 'EarGate.process(buf' not in s:
    m=re.search(r'^([ \t]*)'+re.escape(needle), s, re.M)
    e=s.find('\n',m.end()); ind=m.group(1)
    s=s[:e]+'\n'+ind+'EarGate.process(buf, Math.max(0, k));'+s[e:]
    rep.append('GAIN_INSERTED_AT_READ')
elif 'EarGate.process(buf' in s: rep.append('GAIN_ALREADY')
else: rep.append('GAIN_READ_MISS hits=%d'%s.count(needle))
# 3) 自适应噪声底折回原始量级（否则增益被 updateFloor 吃掉）
a='int r = Math.max(rms, 30);'; b='int r = Math.max(rms / 64, 30);'
if s.count(a)==1: s=s.replace(a,b,1); rep.append('NOISEFOLD_PATCHED')
else: rep.append('NOISEFOLD_MISS hits=%d'%s.count(a))
# 4) 门限下限 200 -> 30
a='quietThr = Math.max(200, noiseFloor * 11 / 5);'; b='quietThr = Math.max(30, noiseFloor * 11 / 5);'
if s.count(a)==1: s=s.replace(a,b,1); rep.append('THR_PATCHED')
else: rep.append('THR_MISS hits=%d'%s.count(a))
# 5) hb state 四态化
a='+ ",\\"state\\":\\"" + capState + "\\""'; b='+ ",\\"state\\":\\"" + EarGate.state(System.currentTimeMillis(), rms, pk) + "\\""'
if s.count(a)==1: s=s.replace(a,b,1); rep.append('HB_STATE_PATCHED')
else: rep.append('HB_STATE_MISS hits=%d'%s.count(a))
vs.write_text(s,encoding='utf-8')
for r in rep: print('[B]',r)
core=sum(1 for r in rep if r in ('GAIN_INSERTED_AT_READ','GAIN_ALREADY'))==1 and 'NOISEFOLD_PATCHED' in rep and 'THR_PATCHED' in rep and 'HB_STATE_PATCHED' in rep
print('[B] PATCH_OK=%s'%str(core).lower())
PY
POK=$(python3 - <<'PY'
import os,pathlib
p=pathlib.Path(os.environ['HOME'])/'capsule/src/com/lx04/capsule/VoiceService.java'
s=p.read_text(errors='replace')
print('true' if all(x in s for x in ('EarGate.process(buf','Math.max(rms / 64, 30)','Math.max(30, noiseFloor','EarGate.state(System.currentTimeMillis()')) else 'false')
PY
)
echo "[B] PATCH_OK=$POK"

# ---- C. v21 编译 ----
echo "[C] BUILD"
python3 - "$ROOT/AndroidManifest.xml" <<'PY'
import sys,pathlib
p=pathlib.Path(sys.argv[1]); s=p.read_text(encoding='utf-8',errors='replace')
s=s.replace('android:versionCode="20"','android:versionCode="21"',1)
p.write_text(s,encoding='utf-8'); print('[C] versionCode 20->21')
PY
bash "$H/capsule/build8.sh" > "$H/capsule_build8_v21.log" 2>&1
BRC=$?; echo "[C] BUILD_RC=$BRC"; tail -12 "$H/capsule_build8_v21.log"
APK="$H/capsule/build/capsule.apk"; APKS=$H/android-sdk/build-tools/34.0.0/apksigner
echo "[C] APK_SHA=$(sha256sum "$APK" 2>/dev/null | cut -c1-16)"
"$P/bin/aapt" dump badging "$APK" 2>/dev/null | head -1
echo "[C] SIG_NEW=$($APKS verify --print-certs "$APK" 2>/dev/null | grep 'SHA-256' | head -1 | awk '{print $NF}')"
echo "[C] SIG_CUR=$($APKS verify --print-certs "$H/lx04_current_base.apk" 2>/dev/null | grep 'SHA-256' | head -1 | awk '{print $NF}')"

# ---- D. 装机 + 必回读 ----
echo "[D] INSTALL"
SN=$($APKS verify --print-certs "$APK" 2>/dev/null | grep 'SHA-256' | head -1 | awk '{print $NF}')
SC=$($APKS verify --print-certs "$H/lx04_current_base.apk" 2>/dev/null | grep 'SHA-256' | head -1 | awk '{print $NF}')
if [ "$POK" = "true" ] && [ "$BRC" = "0" ] && [ -n "$SN" ] && [ "$SN" = "$SC" ]; then
  echo "[D] GATE_PASS=true"
  timeout 70 $A install -r "$APK" 2>&1 | tail -3
  sleep 6
  echo "[D] VER=$($A shell dumpsys package com.lx04.capsule 2>/dev/null | grep -m1 versionCode)"
  echo "[D] HB_AFTER=$(timeout 6 $A shell "cat /storage/emulated/0/Android/data/com.lx04.capsule/files/pcm/hb.json" </dev/null | head -c 320)"
  echo "[D] EV_AFTER:"; timeout 8 $A shell "tail -8 /storage/emulated/0/Android/data/com.lx04.capsule/files/capsule.log" </dev/null | grep 'ev=seg' | tail -5
  echo "[D] 18917=$(timeout 5 curl -s -m3 http://192.168.43.103:18917/health </dev/null | head -c 150)"
  echo "[D] 19050=$(timeout 5 curl -s -m3 http://127.0.0.1:19050/health </dev/null | head -c 260)"
  echo "[D] ROLLBACK=adb install -r $H/lx04_current_base.apk"
else echo "[D] GATE_FAIL POK=$POK BRC=$BRC SIG_MATCH=$([ "$SN" = "$SC" ] && echo true || echo false) -> PATCH_DEFERRED 不装机"; fi
echo "[9] DONE $(date -u +%FT%TZ) boot_layer=UNTOUCHED"
