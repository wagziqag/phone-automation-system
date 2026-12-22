#!/data/data/com.termux/files/usr/bin/bash
# autostart_dsh.sh —— 把 dsh-direct-keep 补进 start-gateways.sh 的 SERVICES 表
# 精确补丁：只在数组闭合前追加 1 行；--list/--status/READBACK 自动变成 9 项
# 不动 boot 层、不动 4.py、不 pkill、必回读、全量备份、可一键回滚
set -u
H=/data/data/com.termux/files/home
SG=$H/start-gateways.sh
KEEP=$H/dsh_direct_keep.sh
LOG=$H/autostart_dsh.log
exec >"$LOG" 2>&1
TS=$(date +%s)
LINE='"dsh-direct-keep|proc|dsh_direct_keep.sh|sh $H/dsh_direct_keep.sh|dsh_direct_keep.out"'

echo "[0] START $(date -u +%FT%TZ) boot_layer=UNTOUCHED"
echo "[A] BEFORE"
echo "[A] SG_SHA=$(sha256sum "$SG" 2>/dev/null | cut -c1-16)"
echo "[A] KEEP_EXISTS=$([ -f "$KEEP" ] && stat -c%s "$KEEP" || echo NO)"
echo "[A] SERVICES_N=$(timeout 6 grep -c '^  "' "$SG" 2>/dev/null)"
echo "[A] HAS_DSH=$(timeout 6 grep -c 'dsh-direct-keep' "$SG" 2>/dev/null)"
echo "[A] STATUS_BEFORE:"; timeout 20 bash "$SG" --status 2>/dev/null | tr -cd '\11\12\15\40-\176' | grep -E '\[UP\]|\[DOWN\]' | head -12

echo "[B] BACKUP"
cp "$SG" "$H/start-gateways.sh.bak_dsh_$TS"
echo "[B] BACKUP=$H/start-gateways.sh.bak_dsh_$TS"

echo "[C] EXACT_PATCH"
python3 - "$SG" "$KEEP" "$LINE" <<'PY'
import sys, pathlib
sg, keep, line = pathlib.Path(sys.argv[1]), pathlib.Path(sys.argv[2]), sys.argv[3]
s = sg.read_text(encoding='utf-8', errors='replace')
if 'dsh-direct-keep' in s:
    print('[C] ALREADY_PRESENT no-op'); raise SystemExit(0)
# 只认 SERVICES=( ... ) 的闭合行，精确插在闭合前
marker = '\n)\n'
i = s.find('SERVICES=(')
if i < 0:
    print('[C] FAIL no SERVICES array'); raise SystemExit(2)
j = s.find(marker, i)
if j < 0:
    print('[C] FAIL no closing paren'); raise SystemExit(2)
s2 = s[:j] + '\n  ' + line + s[j:]
sg.write_text(s2, encoding='utf-8')
print('[C] PATCHED appended 1 service line at offset', j)
print('[C] VERIFY_LINE', 'dsh-direct-keep' in sg.read_text(encoding='utf-8', errors='replace'))
PY
echo "[C] RC=$?"
echo "[C] SYNTAX:"; bash -n "$SG" 2>&1 | head -5; echo "[C] SYNTAX_RC=$?"
echo "[C] SERVICES_N_AFTER=$(timeout 6 grep -c '^  "' "$SG" 2>/dev/null)"
echo "[C] HAS_DSH_AFTER=$(timeout 6 grep -c 'dsh-direct-keep' "$SG" 2>/dev/null)"
echo "[C] LIST:"; timeout 20 bash "$SG" --list 2>/dev/null | tr -cd '\11\12\15\40-\176' | grep 'probe=' | tail -10

echo "[D] SPAWN_KEEP_VIA_TABLE"
# 用服务表自己的幂等逻辑拉起（等价于冷启 .bashrc → start-gateways.sh）
timeout 90 bash "$SG" 2>/dev/null | tr -cd '\11\12\15\40-\176' | grep -E 'SPAWN|SKIP|READBACK|OK|FAIL|END|PRECLEAN' | tail -22
echo "[D] KEEP_PS=$(timeout 6 ps -ef 2>/dev/null | grep dsh_direct_keep.sh | grep -v grep | head -2 | tr '\n' ' ')"
echo "[D] DSH_PS=$(timeout 6 ps -ef 2>/dev/null | grep 'standalone/cli.mjs' | grep -v grep | head -2 | tr '\n' ' ')"
echo "[D] 18900=$(timeout 4 curl -s -m2 -o /dev/null -w %{http_code} http://127.0.0.1:18900/health </dev/null)"
echo "[D] 18901=$(timeout 4 curl -s -m2 -o /dev/null -w %{http_code} http://127.0.0.1:18901/health </dev/null)"
echo "[D] KEEP_LOG:"; timeout 6 tail -10 "$H/dsh_direct_keep.log" 2>/dev/null | tr -cd '\11\12\15\40-\176'

echo "[E] VERIFY_REAL_MODEL_STILL_DIRECT"
timeout 25 curl -s -m22 -o "$H/ad_plain.json" -w "[E] PLAIN_HTTP=%{http_code}\n" \
  -X POST http://127.0.0.1:18901/v1/chat/completions -H 'Content-Type: application/json' \
  -d '{"model":"auto","messages":[{"role":"user","content":"say ok"}]}' </dev/null
echo "[E] PLAIN_BODY=$(timeout 4 head -c 200 "$H/ad_plain.json" 2>/dev/null | tr -cd '\11\12\15\40-\176')"
timeout 25 curl -s -m22 -o "$H/ad_sens.json" -w "[E] SENS_HTTP=%{http_code}\n" \
  -X POST http://127.0.0.1:18901/v1/chat/completions -H 'Content-Type: application/json' \
  -H 'X-Data-Class: sensitive' \
  -d '{"model":"auto","messages":[{"role":"user","content":"status"}]}' </dev/null
echo "[E] SENS_BODY=$(timeout 4 head -c 200 "$H/ad_sens.json" 2>/dev/null | tr -cd '\11\12\15\40-\176')"

echo "[F] SELFHEAL_SIM (kill exact dsh pid, wait keep interval 20s)"
DPID=$(timeout 6 ps -ef 2>/dev/null | grep 'node packages/standalone/cli.mjs' | grep -v grep | awk '{print $2}' | head -1)
echo "[F] KILL_DSH_PID=$DPID"
[ -n "$DPID" ] && kill "$DPID" 2>/dev/null
sleep 26
echo "[F] AFTER_26S_18900=$(timeout 4 curl -s -m2 -o /dev/null -w %{http_code} http://127.0.0.1:18900/health </dev/null)"
echo "[F] DSH_PS_NOW=$(timeout 6 ps -ef 2>/dev/null | grep 'standalone/cli.mjs' | grep -v grep | head -2 | tr '\n' ' ')"
echo "[F] KEEP_LOG_NOW:"; timeout 6 tail -8 "$H/dsh_direct_keep.log" 2>/dev/null | tr -cd '\11\12\15\40-\176'
echo "[F] MODEL_AFTER_HEAL:"
timeout 25 curl -s -m22 -o "$H/ad_heal.json" -w "[F] HTTP=%{http_code}\n" \
  -X POST http://127.0.0.1:18901/v1/chat/completions -H 'Content-Type: application/json' \
  -d '{"model":"auto","messages":[{"role":"user","content":"hi"}]}' </dev/null
echo "[F] BODY=$(timeout 4 head -c 160 "$H/ad_heal.json" 2>/dev/null | tr -cd '\11\12\15\40-\176')"

echo "[G] FINAL_STATUS"
timeout 20 bash "$SG" --status 2>/dev/null | tr -cd '\11\12\15\40-\176' | grep -E '\[UP\]|\[DOWN\]' | head -14
echo "[G] HEALTH=$(timeout 5 curl -s -m3 http://127.0.0.1:18901/health </dev/null | tr -cd '\11\12\15\40-\176' | head -c 900)"
echo "[G] POLICY=$(timeout 6 grep -c 'trusted-only+503' "$H/omni_fallback_gateway.py" 2>/dev/null)"
echo "[G] ROLLBACK=cp $H/start-gateways.sh.bak_dsh_$TS $SG ; kill <keep pid>"
echo "[9] DONE $(date -u +%FT%TZ) boot_layer=UNTOUCHED"
