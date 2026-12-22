#!/data/data/com.termux/files/usr/bin/bash
# deploy8.sh —— 决定性判定：seg 文件真值 vs hb 统计口径；顺带干净重启 v23 + 全服务回读
set -u
H=$HOME; LOG=$H/capsule_segtruth.log; exec >"$LOG" 2>&1
A="adb -s 192.168.43.103:5555"
D=/storage/emulated/0/Android/data/com.lx04.capsule/files/pcm
echo "[0] START $(date -u +%FT%TZ)"
$A connect 192.168.43.103:5555 >/dev/null 2>&1; sleep 1

echo "[A] RESTART_CLEAN"
echo "[A] BEFORE_PID=$(timeout 8 $A shell "ps -A -o PID,NAME | grep com.lx04.capsule" </dev/null | tr '\n' ' ')"
timeout 20 $A shell "am force-stop com.lx04.capsule" </dev/null 2>&1 | head -2
sleep 3; $A connect 192.168.43.103:5555 >/dev/null 2>&1; sleep 1
timeout 20 $A shell "am start-foreground-service -n com.lx04.capsule/.VoiceService" </dev/null 2>&1 | head -3
timeout 20 $A shell "am start -n com.lx04.capsule/.FaceActivity" </dev/null 2>&1 | head -3
sleep 12
echo "[A] AFTER_PID=$(timeout 8 $A shell "ps -A -o PID,NAME | grep com.lx04.capsule" </dev/null | tr '\n' ' ')"
echo "[A] VER=$($A shell dumpsys package com.lx04.capsule 2>/dev/null | grep -m1 versionCode)"

echo "[B] SEG_TRUTH"
LATEST=$(timeout 10 $A shell "ls -t $D/seg_*.pcm 2>/dev/null | head -1" </dev/null | tr -d '\r')
echo "[B] LATEST=$LATEST"
timeout 20 $A pull "$LATEST" "$H/seg_truth.pcm" </dev/null 2>&1 | tail -2
python3 - "$H/seg_truth.pcm" <<'PY'
import sys,struct,math,os
p=sys.argv[1]
b=open(p,'rb').read()[:64000]
n=len(b)//2; s=struct.unpack('<%dh'%n,b[:n*2])
rms=math.sqrt(sum(x*x for x in s)/n) if n else 0
pk=max((abs(x) for x in s),default=0)
clip=sum(1 for x in s if abs(x)>=32760)
print('[B] BYTES=%d N=%d RMS=%.1f PEAK=%d CLIP=%d CLIPRATIO=%.3f'%(len(b),n,rms,pk,clip,clip/n if n else 0))
print('[B] HEAD=%s'%str(s[:12]))
PY
echo "[B] HB=$(timeout 6 $A shell "cat $D/hb.json" </dev/null | head -c 330)"
echo "[B] EV:"; timeout 8 $A shell "tail -6 $D/../capsule.log" </dev/null | grep 'ev=seg' | tail -4

echo "[C] ENDPOINTS"
for p in 18917 18916 18911; do printf "[C] %s=" $p; timeout 5 curl -s -m3 -o /dev/null -w %{http_code} http://192.168.43.103:$p/health </dev/null; echo; done
echo "[C] 18917_BODY=$(timeout 5 curl -s -m3 http://192.168.43.103:18917/health </dev/null | head -c 160)"
echo "[C] 19050=$(timeout 5 curl -s -m3 http://127.0.0.1:19050/health </dev/null | head -c 260)"
echo "[C] LISTEN:"; timeout 10 $A shell "netstat -tlnp 2>/dev/null | grep LISTEN | grep -E '18916|18911|18917'" </dev/null | head -5
echo "[9] DONE $(date -u +%FT%TZ)"
