#!/data/data/com.termux/files/usr/bin/bash
# verify_failover.sh —— 可逆实验：停 tier0-dsh 后发非敏感请求，看网关是否自动切下一层仍 200
# 秒级恢复 dsh；不动 boot 层、不动 4.py、不 pkill、不改任何配置/策略
set -u
H=$HOME; LOG=$H/verify_failover.log; exec >"$LOG" 2>&1
echo "[0] START $(date -u +%FT%TZ) policy_unchanged=true"

echo "[A] BEFORE=$(timeout 5 curl -s -m3 http://127.0.0.1:18901/health </dev/null | tr -cd '\11\12\15\40-\176' | head -c 1300)"
DPID=$(timeout 6 ps -ef 2>/dev/null | grep "standalone/cli.mjs" | grep -v grep | awk '{print $2}' | head -1)
echo "[A] DSH_PID=$DPID"

echo "[B] STOP_DSH_SIMULATE_OUTAGE"
[ -n "$DPID" ] && kill "$DPID" 2>/dev/null && echo "[B] KILLED=$DPID"
sleep 3
echo "[B] 18900=$(timeout 4 curl -s -m3 -o /dev/null -w %{http_code} http://127.0.0.1:18900/v1/models </dev/null)"

echo "[C] REQUEST_WHILE_TIER0_DOWN (非敏感正文，不带内网IP/匹配码)"
timeout 40 curl -s -m36 -o "$H/fo_req.json" -w "[C] HTTP=%{http_code}\n" \
  -X POST http://127.0.0.1:18901/v1/chat/completions \
  -H "Content-Type: application/json" \
  -d '{"model":"auto","messages":[{"role":"user","content":"hello, reply with hi"}],"max_tokens":60}' </dev/null
echo "[C] BODY=$(timeout 4 head -c 500 "$H/fo_req.json" 2>/dev/null | tr -cd '\11\12\15\40-\176')"
echo "[C] HEALTH_MID=$(timeout 5 curl -s -m3 http://127.0.0.1:18901/health </dev/null | tr -cd '\11\12\15\40-\176' | head -c 1500)"

echo "[D] RESTORE_DSH"
LOCK=$H/.our-free-model/service.lock
[ -f "$LOCK" ] && { OLDPID=$(python3 -c "import json;print(json.load(open(\"$LOCK\")).get(\"pid\",\"\"))" 2>/dev/null); if ! kill -0 "$OLDPID" 2>/dev/null; then rm -f "$LOCK"; echo "[D] STALE_LOCK_REMOVED"; fi; }
setsid nohup sh -c "cd $H/dsh-our-free-model && node packages/standalone/cli.mjs" </dev/null >>"$H/dsh_start_edsh.log" 2>&1 &
echo "[D] NEW_DSH_PID=$!"
K=$(python3 -c "import json;print(json.load(open(\"$H/.our-free-model/settings.json\")).get(\"forwardKey\",\"\"))" 2>/dev/null)
for i in 1 2 3 4 5; do
  sleep 4
  M=$(timeout 5 curl -s -m4 -o /dev/null -w %{http_code} -H "Authorization: Bearer $K" http://127.0.0.1:18900/v1/models </dev/null)
  echo "[D] MODELS_TRY$i=$M"; [ "$M" = "200" ] && break
done
echo "[D] RESTORED=$M"

echo "[E] FINAL_HEALTH=$(timeout 5 curl -s -m3 http://127.0.0.1:18901/health </dev/null | tr -cd '\11\12\15\40-\176' | head -c 1700)"
echo "[E] GWLOG:"; timeout 6 tail -25 "$H/omni_gateway.out" 2>/dev/null | tr -cd '\11\12\15\40-\176' | grep -E "OK tier|COOLDOWN|CLIENT_ERR" | tail -10
echo "[E] VERDICT: [C] HTTP=200 且 body 非 sensitive_policy_503 → tier0 挂了自动切下一家成功"
echo "[9] DONE $(date -u +%FT%TZ)"
