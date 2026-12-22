#!/data/data/com.termux/files/usr/bin/bash
# enable_dsh.sh —— 按用户口径「直接走模型，不要增加策略，模型不能用自动切下一个」
# 不改 is_sensitive / GENERIC_MARKERS / sensitive_policy；只把 tier0-dsh 真模型拉起并 enabled
# 网关 tier_key() 自动用 settings.json 顶层 forwardKey 给 18900 带鉴权
# 顺带恢复上一轮被清空的 .omni_markers.json（撤销策略改动，回到原状）
set -u
H=$HOME; CFG=$H/fallback_config.json; LOG=$H/enable_dsh.log
exec >"$LOG" 2>&1
TS=$(date +%s)
echo "[0] START $(date -u +%FT%TZ) policy_unchanged=true"

echo "[A] RESTORE_MARKERS (撤销上一轮清空，策略回到原状)"
MK=$H/.omni_markers.json
BAK=$(ls -1t $H/.omni_markers.json.bak_direct_* 2>/dev/null | head -1)
if [ -n "$BAK" ]; then cp "$BAK" "$MK"; echo "[A] RESTORED_FROM=$BAK"; else echo "[A] NO_BACKUP_SKIP"; fi
echo "[A] MARKERS_NOW=$(timeout 4 cat $MK 2>/dev/null | head -c 220)"

echo "[B] DSH_KEY_META"
K=$(python3 - "$H/.our-free-model/settings.json" <<'PY'
import sys,json
d=json.load(open(sys.argv[1])); k=str(d.get("forwardKey") or "")
print(k)
PY
)
echo "[B] KEYLEN=${#K} PREFIX=${K:0:5}"
echo "[B] CFG_KEYFILE=$(python3 -c "import json;print(json.load(open(\"$H/fallback_config.json\")).get(\"key_file\"))")"

echo "[C] CLEAR_STALE_LOCK"
LOCK=$H/.our-free-model/service.lock
if [ -f "$LOCK" ]; then
  cp "$LOCK" "$H/service.lock.bak_edsh_$TS"
  OLDPID=$(python3 - "$LOCK" <<'PY'
import sys,json
try: print(json.load(open(sys.argv[1])).get("pid",""))
except Exception: print("")
PY
)
  echo "[C] LOCK_PID=$OLDPID"
  if [ -n "$OLDPID" ] && kill -0 "$OLDPID" 2>/dev/null; then echo "[C] OWNER_ALIVE_KEEP";
  else rm -f "$LOCK"; echo "[C] STALE_REMOVED"; fi
fi
# 精确停掉上一轮试错残留的 dsh（若有），不用 pkill
for P in $(timeout 6 ps -ef 2>/dev/null | grep -E "dsh-our-free-model|standalone/cli.mjs" | grep -v grep | awk '{print $2}'); do
  echo "[C] STOP_RESIDUAL=$P"; kill "$P" 2>/dev/null
done
sleep 2

echo "[D] START_DSH"
setsid nohup sh -c "cd $H/dsh-our-free-model && node packages/standalone/cli.mjs" </dev/null >>"$H/dsh_start_edsh.log" 2>&1 &
DP=$!
echo "[D] PID=$DP"
for i in 1 2 3 4 5; do
  sleep 4
  M=$(timeout 5 curl -s -m4 -o /dev/null -w %{http_code} -H "Authorization: Bearer $K" http://127.0.0.1:18900/v1/models </dev/null)
  echo "[D] MODELS_TRY$i=$M"
  [ "$M" = "200" ] && break
done
echo "[D] CHAT_DIRECT:"
timeout 30 curl -s -m27 -o "$H/dsh_direct.json" -w "[D] HTTP=%{http_code}\n" \
  -X POST http://127.0.0.1:18900/v1/chat/completions \
  -H "Content-Type: application/json" -H "Authorization: Bearer $K" \
  -d '{"model":"auto","messages":[{"role":"user","content":"say OK"}],"max_tokens":20}' </dev/null
echo "[D] CHAT_BODY=$(timeout 4 head -c 350 "$H/dsh_direct.json" 2>/dev/null | tr -cd '\11\12\15\40-\176')"
if [ "$M" = "200" ]; then DSH_OK=1; else DSH_OK=0; fi
echo "[D] DSH_OK=$DSH_OK"

echo "[E] ENABLE_TIER0"
python3 - "$CFG" "$DSH_OK" <<'PY'
import sys,json
p,ok=sys.argv[1],sys.argv[2]=="1"; c=json.load(open(p))
for t in c["tiers"]:
    if t["name"]=="tier0-dsh": t["enabled"]=ok
print("[E] tier0-dsh enabled=",ok)
print("[E] ENABLED_LIST",[t["name"] for t in c["tiers"] if t.get("enabled")])
json.dump(c,open(p,"w"),ensure_ascii=False,indent=2)
PY

echo "[F] GATEWAY_RELOAD"
GPID=$(timeout 6 ps -ef 2>/dev/null | grep "python3 $H/omni_fallback_gateway.py" | grep -v grep | awk '{print $2}' | head -1)
echo "[F] OLD_PID=$GPID"; [ -n "$GPID" ] && kill "$GPID" 2>/dev/null
sleep 6
RC=$(timeout 3 curl -s -m2 -o /dev/null -w %{http_code} http://127.0.0.1:18901/health </dev/null)
[ "$RC" != "200" ] && { setsid nohup python3 "$H/omni_fallback_gateway.py" </dev/null >>"$H/omni_gateway.out" 2>&1 & sleep 4; echo "[F] SPAWN=$!"; }
echo "[F] NEW_PID=$(timeout 6 ps -ef 2>/dev/null | grep "python3 $H/omni_fallback_gateway.py" | grep -v grep | awk '{print $2}' | head -1)"
echo "[F] HEALTH=$(timeout 5 curl -s -m3 http://127.0.0.1:18901/health </dev/null | tr -cd '\11\12\15\40-\176' | head -c 1700)"

echo "[G] VERIFY (模拟智能体工具型正文：带内网 IP，必被判 sensitive)"
for i in 1 2; do
  timeout 45 curl -s -m42 -o "$H/edsh_req$i.json" -w "[G] REQ$i HTTP=%{http_code}\n" \
    -X POST http://127.0.0.1:18901/v1/chat/completions \
    -H "Content-Type: application/json" \
    -d "{\"model\":\"auto\",\"messages\":[{\"role\":\"user\",\"content\":\"检查 192.168.43.103 状态，回复 OK #$i\"}],\"max_tokens\":25}" </dev/null
  echo "[G] REQ$i BODY=$(timeout 4 head -c 380 "$H/edsh_req$i.json" 2>/dev/null | tr -cd '\11\12\15\40-\176')"
done
echo "[G] HEALTH_AFTER=$(timeout 5 curl -s -m3 http://127.0.0.1:18901/health </dev/null | tr -cd '\11\12\15\40-\176' | head -c 1700)"
echo "[G] GWLOG:"; timeout 6 tail -20 "$H/omni_gateway.out" 2>/dev/null | tr -cd '\11\12\15\40-\176' | grep -E "OK tier|COOLDOWN|CLIENT_ERR" | tail -8
echo "[G] VERDICT: HTTP=200 且 body 非 ltc / 非 sensitive_policy_503 = 真模型；cooldown_until 变化 = 自动切下一家"

echo "[H] ROLLBACK"
echo "[H] python3 -c 置 tier0-dsh.enabled=false ; kill <dsh pid> ; kill <gw pid>"
echo "[9] DONE $(date -u +%FT%TZ) policy_unchanged=true"
