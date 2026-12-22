#!/data/data/com.termux/files/usr/bin/bash
# fix_keep_gap.sh —— 补网关看门狗自愈缺口 + 修冷启顺序竞态
#  1) v2(126s 最坏) -> v3(6s 巡检/秒级拉回)，服务表改指向 v3 + 真实日志路径
#  2) 把 dsh-direct-keep 挪到 omni-gateway 之前，消除「网关先起、trusted 后起」空窗
#  3) 不新增策略、不改 sensitive_policy、不动 boot 层、不 pkill
set -u
H=/data/data/com.termux/files/home
SG=$H/start-gateways.sh
LOG=$H/fix_keep_gap.log
exec >"$LOG" 2>&1
TS=$(date +%s)
asc(){ tr -cd '\11\12\15\40-\176'; }

echo "[0] START $(date -u +%FT%TZ) boot_layer=UNTOUCHED"
echo "[A] BEFORE"
echo "[A] SG_SHA=$(sha256sum "$SG" 2>/dev/null | cut -c1-16)"
echo "[A] KEEPV2_PS=$(timeout 6 ps -ef 2>/dev/null | grep omni_gw_keep_v2.sh | grep -v grep | head -2 | tr '\n' ' ')"
echo "[A] V3_EXISTS=$([ -f "$H/omni_gw_keep_v3.sh" ] && stat -c%s "$H/omni_gw_keep_v3.sh" || echo NO)"
echo "[A] TABLE:"; timeout 6 grep -nE 'omni-gateway\||omni-gw-keep\||dsh-direct-keep\|' "$SG" 2>/dev/null | asc; echo

echo "[B] BACKUP"
cp "$SG" "$H/start-gateways.sh.bak_gap_$TS"
echo "[B] BACKUP=$H/start-gateways.sh.bak_gap_$TS"

echo "[C] EXACT_PATCH_TABLE"
python3 - "$SG" <<'PY'
import sys, pathlib, re
p = pathlib.Path(sys.argv[1]); s = p.read_text(encoding='utf-8', errors='replace')
old_keep = '"omni-gw-keep|proc|omni_gw_keep_v2.sh|sh $H/omni_gw_keep_v2.sh|omni_gw_keep.out"'
new_keep = '"omni-gw-keep|proc|omni_gw_keep_v3.sh|sh $H/omni_gw_keep_v3.sh|omni_gateway.log"'
dsh = '"dsh-direct-keep|proc|dsh_direct_keep.sh|sh $H/dsh_direct_keep.sh|dsh_direct_keep.out"'
gw = '"omni-gateway|http|18901:/health|python3 $H/omni_fallback_gateway.py|omni_gateway.out"'
if old_keep in s:
    s = s.replace(old_keep, new_keep, 1); print('[C] KEEP_V2_TO_V3')
elif new_keep in s:
    print('[C] KEEP_V3_ALREADY')
else:
    print('[C] FAIL keep line not found'); raise SystemExit(2)
# 顺序：dsh keep 提到 gateway 之前
if dsh in s and gw in s:
    if s.find(dsh) < s.find(gw):
        print('[C] ORDER_ALREADY_OK')
    else:
        s = s.replace('  ' + dsh + '\n', '', 1)
        s = s.replace('  ' + gw, '  ' + dsh + '\n  ' + gw, 1)
        print('[C] ORDER_MOVED dsh-direct-keep before omni-gateway')
else:
    print('[C] FAIL dsh/gw line not found'); raise SystemExit(2)
p.write_text(s, encoding='utf-8')
lines = s.splitlines()
idx = {}
for i, l in enumerate(lines):
    for k in ('omni-gateway|', 'omni-gw-keep|', 'dsh-direct-keep|'):
        if k in l: idx[k] = i
print('[C] ORDER_IDX', idx)
PY
echo "[C] RC=$?"
echo "[C] SYNTAX_RC=$(bash -n "$SG" 2>&1 | head -3; echo $?)"
echo "[C] TABLE_AFTER:"; timeout 6 grep -nE 'omni-gateway\||omni-gw-keep\||dsh-direct-keep\|' "$SG" 2>/dev/null | asc; echo

echo "[D] SWITCH_KEEP (exact pid, no pkill)"
KP=$(timeout 6 ps -ef 2>/dev/null | grep omni_gw_keep_v2.sh | grep -v grep | awk '{print $2}' | head -1)
echo "[D] OLD_KEEP_PID=$KP"
[ -n "$KP" ] && kill "$KP" 2>/dev/null
sleep 2
echo "[D] OLD_KEEP_LEFT=$(timeout 6 ps -ef 2>/dev/null | grep omni_gw_keep_v2.sh | grep -v grep | wc -l)"
echo "[D] VIA_TABLE:"; timeout 90 bash "$SG" 2>/dev/null | asc | grep -E 'SPAWN|SKIP|READBACK|OK|FAIL|END|PRECLEAN' | tail -22
echo "[D] V3_PS=$(timeout 6 ps -ef 2>/dev/null | grep omni_gw_keep_v3.sh | grep -v grep | head -2 | tr '\n' ' ')"
echo "[D] V3_LOG:"; timeout 6 tail -6 "$H/omni_gateway.log" 2>/dev/null | asc

echo "[E] SELFHEAL_KILL_GATEWAY (proves gap closed)"
GP=$(timeout 6 ps -ef 2>/dev/null | grep "python3 $H/omni_fallback_gateway.py" | grep -v grep | awk '{print $2}' | head -1)
echo "[E] KILL_GW_PID=$GP"
[ -n "$GP" ] && kill "$GP" 2>/dev/null
sleep 3
echo "[E] T3_18901=$(timeout 3 curl -s -m1 -o /dev/null -w %{http_code} http://127.0.0.1:18901/health </dev/null)"
sleep 9
echo "[E] T12_18901=$(timeout 3 curl -s -m1 -o /dev/null -w %{http_code} http://127.0.0.1:18901/health </dev/null)"
echo "[E] GW_PS=$(timeout 6 ps -ef 2>/dev/null | grep "python3 $H/omni_fallback_gateway.py" | grep -v grep | head -2 | tr '\n' ' ')"
echo "[E] V3_LOG_NOW:"; timeout 6 tail -10 "$H/omni_gateway.log" 2>/dev/null | asc
echo "[E] DUP_NOISE=$(timeout 6 tail -30 "$H/omni_gateway.out" 2>/dev/null | grep -c 'Address already in use')"

echo "[F] MODEL_DIRECT_STILL_OK"
timeout 25 curl -s -m22 -o "$H/fg_plain.json" -w "[F] PLAIN=%{http_code}\n" \
 -X POST http://127.0.0.1:18901/v1/chat/completions -H 'Content-Type: application/json' \
 -d '{"model":"auto","messages":[{"role":"user","content":"say ok"}]}' </dev/null
echo "[F] PLAIN_BODY=$(timeout 4 head -c 180 "$H/fg_plain.json" 2>/dev/null | asc)"
timeout 25 curl -s -m22 -o "$H/fg_sens.json" -w "[F] SENS=%{http_code}\n" \
 -X POST http://127.0.0.1:18901/v1/chat/completions -H 'Content-Type: application/json' \
 -H 'X-Data-Class: sensitive' \
 -d '{"model":"auto","messages":[{"role":"user","content":"status"}]}' </dev/null
echo "[F] SENS_BODY=$(timeout 4 head -c 180 "$H/fg_sens.json" 2>/dev/null | asc)"

echo "[G] FINAL"
echo "[G] STATUS:"; timeout 20 bash "$SG" --status 2>/dev/null | asc | grep -E '\[UP\]|\[DOWN\]' | head -12
echo "[G] HEALTH=$(timeout 5 curl -s -m3 http://127.0.0.1:18901/health </dev/null | asc | head -c 900)"
echo "[G] POLICY=$(timeout 6 grep -c 'trusted-only+503' "$H/omni_fallback_gateway.py" 2>/dev/null)"
echo "[G] PORTS=$(for p in 18900 18901; do printf '%s=' $p; timeout 3 curl -s -m1 -o /dev/null -w %{http_code} http://127.0.0.1:$p/health </dev/null; printf ' '; done)"
echo "[G] ROLLBACK=cp $H/start-gateways.sh.bak_gap_$TS $SG ; kill <v3 pid> ; sh $H/omni_gw_keep_v2.sh"
echo "[9] DONE $(date -u +%FT%TZ) boot_layer=UNTOUCHED"
