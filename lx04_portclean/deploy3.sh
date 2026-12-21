#!/data/data/com.termux/files/usr/bin/bash
# deploy3.sh —— 用户态；P0「修假零」：EarGate 四态门控 + 偶数路增益 + v20 重编译 + 真机安装必回读
# 不动 boot 层：~/.termux/boot、Magisk service.d、boot 分区一律不写
# 容错纪律：精确匹配不到插入点 → PATCH_DEFERRED，只落源码不装 APK，绝不瞎改
set -u
H=$HOME; P=$PREFIX; LOG=$H/capsule_eargate.log
exec >"$LOG" 2>&1
echo "[0] START $(date -u +%FT%TZ) boot_layer=UNTOUCHED"
ROOT=$H/capsule; SRC=$ROOT/src/com/lx04/capsule

# ---- A. 本地读源码（一次发车同时拿到源码信息，不再依赖额外探针） ----
echo "[A] SRC_INSPECT"
echo "[A] HB_WRITER:"; grep -rlnE 'hb\.json|"hb"|thr=|floor=' "$SRC" --include='*.java' 2>/dev/null | head -8
echo "[A] EV_SEG_WRITER:"; grep -rln 'ev=seg' "$SRC" --include='*.java' 2>/dev/null | head -8
echo "[A] REC_READ_LINES:"; grep -rnE 'AudioRecord|\.read\(|short\[\]|rms|peak|thr|floor' "$SRC/RecServer.java" 2>/dev/null | head -40
echo "[A] HB_JSON_NOW:"; A="adb -s 192.168.43.103:5555"; $A connect 192.168.43.103:5555 >/dev/null 2>&1
timeout 8 $A shell "cat /storage/emulated/0/Android/data/com.lx04.capsule/files/pcm/hb.json" </dev/null | head -c 400; echo

# ---- B. 落 EarGate.java + 容错补丁 ----
echo "[B] PATCH3"
TS=$(date +%s); tar czf "$H/capsule_backup_p3_$TS.tgz" -C "$ROOT" src AndroidManifest.xml 2>/dev/null
echo "[B] BACKUP3=$H/capsule_backup_p3_$TS.tgz"
cat > "$SRC/EarGate.java" <<'JAVA'
package com.lx04.capsule;
/** 采音门控：四态替代假零 + 偶数路软件增益（2 通道交错，真麦在偶数路）。A1 可回滚灰度。 */
public final class EarGate {
    public static final double GAIN = 16.0;
    public static final int THR = 30;
    public static final int FLOOR = 3;
    public static volatile long lastSegMs = 0L;
    private EarGate() {}
    /** unknown / stale / zero / gated / active —— 不把未知伪装成静音 */
    public static String state(long nowMs, int rms, int peak) {
        if (lastSegMs > 0L && nowMs - lastSegMs > 3000L) return "stale";
        if (rms == 0 && peak == 0) return "unknown";
        if (rms < FLOOR) return "zero";
        if (rms < THR) return "gated";
        return "active";
    }
    /** 只放大偶数路，clamp 防溢出；奇数路为 AEC 参考，保持原样 */
    public static int process(short[] buf, int n) {
        int pk = 0;
        for (int i = 0; i < n; i += 2) {
            int v = (int) (buf[i] * GAIN);
            if (v > Short.MAX_VALUE) v = Short.MAX_VALUE;
            if (v < -Short.MIN_VALUE) v = -Short.MIN_VALUE;
            buf[i] = (short) v;
            int a = v < 0 ? -v : v;
            if (a > pk) pk = a;
        }
        lastSegMs = System.currentTimeMillis();
        return pk;
    }
}
JAVA
echo "[B] EarGate.java written $(stat -c%s "$SRC/EarGate.java") bytes"

python3 - "$ROOT" <<'PY'
import sys, pathlib, re
root = pathlib.Path(sys.argv[1]); P = root/'src'/'com'/'lx04'/'capsule'
report=[]
# 1) 在 AudioRecord.read 之后插入 EarGate.process（容错：只在唯一命中时改）
for f in P.glob('*.java'):
    if f.name=='EarGate.java': continue
    s=f.read_text(encoding='utf-8',errors='replace')
    if 'AudioRecord' not in s or '.read(' not in s: continue
    m=list(re.finditer(r'^([ \t]*)(?:int|short)\s+(\w+)\s*=\s*\w*\.read\(\s*([A-Za-z_]\w*)\s*,', s, re.M))
    if len(m)!=1:
        report.append('READ_MATCH=%s hits=%d SKIP'%(f.name,len(m))); continue
    mm=m[0]; indent=mm.group(1); buf=mm.group(3)
    line_end=s.find('\n', mm.end())
    ins='\n%sEarGate.process(%s, Math.max(0, %s));'%(indent, buf, mm.group(2))
    if 'EarGate.process' in s:
        report.append('READ_ALREADY %s'%f.name); continue
    s=s[:line_end]+ins+s[line_end:]
    f.write_text(s,encoding='utf-8')
    report.append('PROCESS_INSERTED %s buf=%s ret=%s'%(f.name,buf,mm.group(2)))
# 2) hb.json 的 state 写死 idle → 四态（容错：只在精确命中时改）
for f in P.glob('*.java'):
    s=f.read_text(encoding='utf-8',errors='replace')
    if 'hb.json' not in s and '"hb"' not in s: continue
    if 'EarGate.state' in s: report.append('HB_ALREADY %s'%f.name); continue
    old='"state":"idle"'
    if old in s:
        s=s.replace(old,'"state":""+EarGate.state(System.currentTimeMillis(),rms,peak)+""',1)
        f.write_text(s,encoding='utf-8'); report.append('HB_STATE_PATCHED %s'%f.name)
    else: report.append('HB_PATTERN_MISS %s (no state:idle literal)'%f.name)
for r in report: print('[B]',r)
# 3) 判定：process 插入成功才允许装机
ok=any(r.startswith('PROCESS_INSERTED') for r in report)
print('[B] PATCH_OK=%s'%ok)
PY
POK=$(python3 - <<'PY'
import os, pathlib
P = pathlib.Path(os.environ['HOME'])/'capsule/src/com/lx04/capsule'
print('true' if any('EarGate.process(' in f.read_text(errors='replace') for f in P.glob('*.java') if f.name!='EarGate.java') else 'false')
PY
)
echo "[B] PATCH_OK=$POK"

# ---- C. v20 重编译 ----
echo "[C] BUILD"
python3 - "$ROOT/AndroidManifest.xml" <<'PY'
import sys,pathlib
p=pathlib.Path(sys.argv[1]); s=p.read_text(encoding='utf-8',errors='replace')
s=s.replace('android:versionCode="19"','android:versionCode="20"',1)
p.write_text(s,encoding='utf-8'); print('[C] versionCode 19->20')
PY
bash "$H/capsule/build8.sh" > "$H/capsule_build8_v20.log" 2>&1
echo "[C] BUILD_RC=$?"; tail -10 "$H/capsule_build8_v20.log"
APK="$H/capsule/build/capsule.apk"; APKS=$H/android-sdk/build-tools/34.0.0/apksigner
echo "[C] APK_SIZE=$(stat -c%s "$APK" 2>/dev/null) SHA=$(sha256sum "$APK" 2>/dev/null | cut -c1-16)"
echo "[C] SIG_NEW=$($APKS verify --print-certs "$APK" 2>/dev/null | grep 'SHA-256' | head -1 | awk '{print $NF}')"
echo "[C] SIG_CUR=$($APKS verify --print-certs "$H/lx04_current_base.apk" 2>/dev/null | grep 'SHA-256' | head -1 | awk '{print $NF}')"
"$P/bin/aapt" dump badging "$APK" 2>/dev/null | head -1
echo "[C] EAR_IN_DEX=$(grep -c 'EarGate' "$H/capsule/build/javac.log" 2>/dev/null || echo n/a)"

# ---- D. 装机 + 必回读（仅 PATCH_OK 且签名一致） ----
echo "[D] INSTALL"
SIG_NEW=$($APKS verify --print-certs "$APK" 2>/dev/null | grep 'SHA-256' | head -1 | awk '{print $NF}')
SIG_CUR=$($APKS verify --print-certs "$H/lx04_current_base.apk" 2>/dev/null | grep 'SHA-256' | head -1 | awk '{print $NF}')
if [ "$POK" = "true" ] && [ -n "$SIG_NEW" ] && [ "$SIG_NEW" = "$SIG_CUR" ]; then
  echo "[D] GATE_PASS=true SIG_MATCH=true"
  timeout 70 $A install -r "$APK" 2>&1 | tail -3
  sleep 5
  echo "[D] VER=$($A shell dumpsys package com.lx04.capsule 2>/dev/null | grep -m1 versionCode)"
  echo "[D] HB_AFTER=$(timeout 6 $A shell "cat /storage/emulated/0/Android/data/com.lx04.capsule/files/pcm/hb.json" </dev/null | head -c 300)"
  echo "[D] EV_AFTER:"; timeout 8 $A shell "tail -6 /storage/emulated/0/Android/data/com.lx04.capsule/files/capsule.log" </dev/null | grep 'ev=seg' | tail -4
  echo "[D] 18917=$(timeout 5 curl -s -m3 http://192.168.43.103:18917/health </dev/null | head -c 160)"
  echo "[D] 19050=$(timeout 5 curl -s -m3 http://127.0.0.1:19050/health </dev/null | head -c 300)"
  echo "[D] ROLLBACK=adb install -r $H/lx04_current_base.apk"
else echo "[D] GATE_FAIL POK=$POK SIG_MATCH=$([ "$SIG_NEW" = "$SIG_CUR" ] && echo true || echo false) -> PATCH_DEFERRED 不装机"; fi
echo "[9] DONE $(date -u +%FT%TZ) boot_layer=UNTOUCHED"
