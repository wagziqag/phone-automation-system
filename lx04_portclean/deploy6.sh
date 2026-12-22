#!/data/data/com.termux/files/usr/bin/bash
# deploy6.sh —— 判定「v22 已装但进程仍是 v21」：精确停 capsule → 拉前台服务 → 必回读 pid/hb/端口
# 用户态；不动 boot 层；不 pkill；不碰 micolauncher
set -u
H=$HOME; LOG=$H/capsule_restart_v22.log
exec >"$LOG" 2>&1
A="adb -s 192.168.43.103:5555"; $A connect 192.168.43.103:5555 >/dev/null 2>&1
echo "[0] START $(date -u +%FT%TZ) boot_layer=UNTOUCHED"

pids(){ timeout 8 $A shell "ps -A -o PID,NAME 2>/dev/null | grep com.lx04.capsule" </dev/null | tr '\n' ' '; }
echo "[A] BEFORE_PID=$(pids)"
echo "[A] BEFORE_HB=$(timeout 6 $A shell "cat /storage/emulated/0/Android/data/com.lx04.capsule/files/pcm/hb.json" </dev/null | head -c 320)"
echo "[A] BEFORE_18917=$(timeout 5 curl -s -m3 http://192.168.43.103:18917/health </dev/null | head -c 160)"
echo "[A] SERVICES:"; timeout 10 $A shell "dumpsys activity services com.lx04.capsule" </dev/null | grep -E 'ServiceRecord|app=ProcessRecord' | head -6

echo "[B] RESTART"
# 精确包名停止（红线只禁 micolauncher），不用 pkill
timeout 20 $A shell "am force-stop com.lx04.capsule" </dev/null 2>&1 | head -3
sleep 3
echo "[B] AFTER_STOP_PID=$(pids)"
# 8.1 必须 start-foreground-service（skills 文档已踩坑）
timeout 20 $A shell "am start-foreground-service -n com.lx04.capsule/.VoiceService" </dev/null 2>&1 | head -5
sleep 8
echo "[B] AFTER_START_PID=$(pids)"

echo "[C] READBACK"
echo "[C] VER=$($A shell dumpsys package com.lx04.capsule 2>/dev/null | grep -m1 versionCode)"
echo "[C] HB=$(timeout 6 $A shell "cat /storage/emulated/0/Android/data/com.lx04.capsule/files/pcm/hb.json" </dev/null | head -c 340)"
echo "[C] EV:"; timeout 8 $A shell "tail -8 /storage/emulated/0/Android/data/com.lx04.capsule/files/capsule.log" </dev/null | grep 'ev=seg' | tail -5
echo "[C] 18917=$(timeout 5 curl -s -m3 http://192.168.43.103:18917/health </dev/null | head -c 170)"
echo "[C] 18916=$(timeout 5 curl -s -m3 http://192.168.43.103:18916/health </dev/null | head -c 170)"
echo "[C] LISTEN:"; timeout 10 $A shell "netstat -tlnp 2>/dev/null | grep LISTEN | grep -E '18916|18911|18917'" </dev/null | head -6
echo "[C] 19050=$(timeout 5 curl -s -m3 http://127.0.0.1:19050/health </dev/null | head -c 280)"
echo "[C] VERDICT: hb_rms 不再 32768 且 18917=200 → v22 进程生效；仍 32768 → 增益过强需降档"
echo "[9] DONE $(date -u +%FT%TZ) boot_layer=UNTOUCHED"
