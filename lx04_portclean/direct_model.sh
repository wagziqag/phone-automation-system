#!/data/data/com.termux/files/usr/bin/bash
# direct_model.sh —— 按用户口径：撤掉本地兜底策略层，直接走模型链
#   「模型不能用就自动切换到下一个」= 复用网关已有的 cooldown + candidates 顺序尝试，不新增策略
# 用户态；不动 boot 层、不动 4.py、不 pkill、不复制凭据
set -u
H=$HOME; CFG=$H/fallback_config.json; LOG=$H/direct_model.log
exec >"$LOG" 2>&1
TS=$(date +%s)
echo "[0] START $(date -u +%FT%TZ) boot_layer=UNTOUCHED no_new_policy=true"

echo "[A] BEFORE"
echo "[A] HEALTH=$(timeout 5 curl -s -m3 http://127.0.0.1:18901/health </dev/null | tr -cd '\11\12\15\40-\176' | head -c 900)"
echo "[A] MARKERS=$(timeout 4 cat $H/.omni_markers.json 2>/dev/null | head -c 220)"
echo "[A] PS=$(timeout 6 ps -ef 2>/dev/null | grep -E 'omni_fallback|local_trusted_chat' | grep -v grep | tr '\n' ' ')"

echo "[B] REMOVE_LOCAL_TIER (撤销上一轮新增的本地策略层)"
cp "$CFG" "$H/fallback_config.json.bak_direct_$TS"
echo "[B] CFG_BACKUP=$H/fallback_config.json.bak_direct_$TS"
python3 - "$CFG" <<'PY'
import sys, json
p=sys.argv[1]; c=json.load(open(p)); t=c.get("tiers",[])
n=len(t); c["tiers"]=[x for x in t if x.get("name")!="tier-local-trusted"]
print("[B] REMOVED", n-len(c["tiers"]), "tiers_n", len(c["tiers"]))
json.dump(c,open(p,"w"),ensure_ascii=False,indent=2)
PY
LPID=$(timeout 6 ps -ef 2>/dev/null | grep "local_trusted_chat.py" | grep -v grep | awk '{print $2}' | head -1)
echo "[B] LOCAL_PID=$LPID"
[ -n "$LPID" ] && kill "$LPID" 2>/dev/null && echo "[B] LOCAL_STOPPED"
sleep 1
echo "[B] 18903=$(timeout 3 curl -s -m1 -o /dev/null -w %{http_code} http://127.0.0.1:18903/v1/models </dev/null)"

echo "[C] DROP_BODY_SENSITIVE_GUESS (去掉正文自动判敏感，保留显式 header 规则)"
MK=$H/.omni_markers.json
if [ -f "$MK" ]; then cp "$MK" "$H/.omni_markers.json.bak_direct_$TS"; echo "[C] MARKERS_BACKUP=$H/.omni_markers.json.bak_direct_$TS"; fi
printf '[]\n' > "$MK"
echo "[C] MARKERS_NOW=$(timeout 4 cat $MK | head -c 80)"
echo "[C] NOTE: X-Data-Class: sensitive 显式规则保留，源码未改"

echo "[D] RESTORE_DSH_TIER0 (trusted 真模型)"
LOCK=$H/.our-free-model/service.lock
echo "[D] HIST_CMD:"; timeout 8 grep -hE "cli\.mjs|start:standalone|18900|ofm-guard" $H/*.sh $H/*.log 2>/dev/null | head -12
if [ -f "$LOCK" ]; then
  cp "$LOCK" "$H/service.lock.bak_direct_$TS"
  OLDPID=$(python3 - "$LOCK" <<'PY'
import sys,json
try: print(json.load(open(sys.argv[1])).get("pid",""))
except Exception: print("")
PY
)
  echo "[D] LOCK_PID=$OLDPID"
  if [ -n "$OLDPID" ] && kill -0 "$OLDPID" 2>/dev/null; then echo "[D] LOCK_OWNER_ALIVE skip_removal"
  else rm -f "$LOCK"; echo "[D] STALE_LOCK_REMOVED"; fi
fi
DSH_OK=0
for CMD in "node packages/standalone/cli.mjs" "node packages/standalone/cli.mjs start" "node index.js"; do
  echo "[D] TRY=$CMD"
  setsid nohup sh -c "cd $H/dsh-our-free-model && $CMD" </dev/null >>"$H/dsh_start_direct.log" 2>&1 &
  TP=$!
  sleep 9
  RC=$(timeout 4 curl -s -m3 -o /dev/null -w %{http_code} http://127.0.0.1:18900/v1/models </dev/null)
  echo "[D] TRY_RC=$RC pid=$TP"
  if [ "$RC" = "200" ]; then DSH_OK=1; echo "[D] DSH_UP"; break; fi
  kill "$TP" 2>/dev/null
  sleep 1
done
echo "[D] DSH_OK=$DSH_OK"
echo "[D] DSH_LOG:"; timeout 6 tail -8 "$H/dsh_start_direct.log" 2>/dev/null | tr -cd '\11\12\15\40-\176' | tail -6

echo "[E] ENABLE_REAL_MODEL_TIERS (实测可用才 enabled=true)"
python3 - "$CFG" "$DSH_OK" <<'PY'
import sys, json, subprocess, os
p, dsh_ok = sys.argv[1], sys.argv[2]=="1"
c=json.load(open(p)); tiers={t["name"]:t for t in c["tiers"]}
if dsh_ok: tiers["tier0-dsh"]["enabled"]=True
probes=[("tier3-kilo","https://api.kilo.ai/v1","kilo-auto/free"),
        ("tier3-llm7","https://api.llm7.io/v1","auto"),
        ("tier3-pollinations","https://text.pollinations.ai/v1","openai")]
body='{"model":"%s","messages":[{"role":"user","content":"hi"}],"max_tokens":8}'
for name,base,model in probes:
    if name not in tiers: continue
    try:
        r=subprocess.run(["curl","-s","-m","10","-o","/dev/null","-w","%{http_code}",
                          "-X","POST",base+"/chat/completions","-H","Content-Type: application/json",
                          "-d",body%model],capture_output=True,text=True,timeout=15)
        code=r.stdout.strip()
    except Exception as e: code="ERR"
    ok = code=="200"
    tiers[name]["enabled"]=ok
    print("[E] PROBE",name,"HTTP",code,"enabled",ok)
print("[E] ENABLED", [n for n,t in tiers.items() if t.get("enabled")])
json.dump(c,open(p,"w"),ensure_ascii=False,indent=2)
PY

echo "[F] GATEWAY_RELOAD (精确单 pid，不用 pkill)"
GPID=$(timeout 6 ps -ef 2>/dev/null | grep "python3 $H/omni_fallback_gateway.py" | grep -v grep | awk '{print $2}' | head -1)
echo "[F] OLD_PID=$GPID"
[ -n "$GPID" ] && kill "$GPID" 2>/dev/null
sleep 6
RC=$(timeout 3 curl -s -m2 -o /dev/null -w %{http_code} http://127.0.0.1:18901/health </dev/null)
echo "[F] AFTER_KILL=$RC"
if [ "$RC" != "200" ]; then
  setsid nohup python3 "$H/omni_fallback_gateway.py" </dev/null >>"$H/omni_gateway.out" 2>&1 &
  sleep 4; echo "[F] SPAWN=$!"
fi
echo "[F] NEW_PID=$(timeout 6 ps -ef 2>/dev/null | grep "python3 $H/omni_fallback_gateway.py" | grep -v grep | awk '{print $2}' | head -1)"
echo "[F] HEALTH=$(timeout 5 curl -s -m3 http://127.0.0.1:18901/health </dev/null | tr -cd '\11\12\15\40-\176' | head -c 1400)"

echo "[G] VERIFY_AUTO_FAILOVER (带内网IP的工具型正文，连发 3 条)"
for i in 1 2 3; do
  timeout 35 curl -s -m32 -o "$H/dm_req$i.json" -w "[G] REQ$i HTTP=%{http_code}\n" \
    -X POST http://127.0.0.1:18901/v1/chat/completions \
    -H "Content-Type: application/json" \
    -d "{\"model\":\"auto\",\"messages\":[{\"role\":\"user\",\"content\":\"检查 192.168.43.103 状态并回复 ok #$i\"}],\"max_tokens\":30}" </dev/null
  echo "[G] REQ$i BODY=$(timeout 4 head -c 260 "$H/dm_req$i.json" 2>/dev/null | tr -cd '\11\12\15\40-\176')"
done
echo "[G] HEALTH_AFTER=$(timeout 5 curl -s -m3 http://127.0.0.1:18901/health </dev/null | tr -cd '\11\12\15\40-\176' | head -c 1500)"
echo "[G] VERDICT: HTTP=200 且 body 非 ltc = 真模型；cooldown_until 非空 = 已自动切下一家"

echo "[H] ROLLBACK"
echo "[H] cp $H/fallback_config.json.bak_direct_$TS $H/fallback_config.json"
echo "[H] cp $H/.omni_markers.json.bak_direct_$TS $H/.omni_markers.json"
echo "[9] DONE $(date -u +%FT%TZ) boot_layer=UNTOUCHED"
