#!/data/data/com.termux/files/usr/bin/bash
# direct_model.sh —— 按用户要求：直接走模型，不增加任何策略层
#   1) 幂等清除上一轮本地模板层（tier-local-trusted / 18903 进程）
#   2) 启用链里已有的真模型上游（tier3-llm7 实测 200）
#   3) 修好 tier0-dsh 这个 trusted 真模型（清陈旧 service.lock + standalone 启动）
#   4) 不做：不改 sensitive_policy、不删 markers、不新增兜底层、不动 boot 层
# 用户态；不动 4.py；不 pkill
set -u
H=$HOME; LOG=$H/direct_model.log; exec >"$LOG" 2>&1
TS=$(date +%s)
CFG=$H/fallback_config.json
G=$H/omni_fallback_gateway.py

echo "[0] START $(date -u +%FT%TZ) boot_layer=UNTOUCHED"
echo "[A] BEFORE"
echo "[A] HEALTH=$(timeout 5 curl -s -m3 http://127.0.0.1:18901/health </dev/null | tr -cd '\11\12\15\40-\176' | head -c 260)"
echo "[A] CFG_TIERS:"; python3 -c "import json;d=json.load(open('$CFG'));print([(t['name'],t['enabled'],t['data_class']) for t in d['tiers']])" 2>/dev/null
echo "[A] LTC_PS=$(timeout 6 ps -ef 2>/dev/null | grep local_trusted_chat | grep -v grep | head -2 | tr '\n' ' ')"

echo "[B] REMOVE_TEMPLATE_LAYER (idempotent)"
cp "$CFG" "$H/fallback_config.json.bak_direct_$TS"
echo "[B] CFG_BACKUP=$H/fallback_config.json.bak_direct_$TS"
LPID=$(timeout 6 ps -ef 2>/dev/null | grep "local_trusted_chat.py" | grep -v grep | awk '{print $2}' | head -1)
if [ -n "$LPID" ]; then kill "$LPID" 2>/dev/null; echo "[B] KILLED_TEMPLATE_PID=$LPID"; else echo "[B] TEMPLATE_ABSENT"; fi
python3 - "$CFG" <<'PY'
import sys,json
p=sys.argv[1]; c=json.load(open(p)); t=c.setdefault('tiers',[])
before=len(t)
t[:] = [x for x in t if x.get('name')!='tier-local-trusted']
print('[B] TIERS',before,'->',len(t))
# 只启用「已是真模型、探测 200」的匿名层，不新增任何层
names=['tier3-llm7','tier3-pollinations','tier3-ovh']
for x in t:
    if x.get('name') in names and not x.get('enabled'):
        x['enabled']=True; print('[B] ENABLED',x['name'])
json.dump(c,open(p,'w'),ensure_ascii=False,indent=2)
PY
echo "[B] TIERS_NOW:"; python3 -c "import json;d=json.load(open('$CFG'));print([(t['name'],t['enabled']) for t in d['tiers']])" 2>/dev/null

echo "[C] DSH_TRUSTED (fix real model, no new policy)"
DSHD=$H/dsh-our-free-model
SET=$H/.our-free-model/settings.json
echo "[C] SET_BEFORE=$(timeout 6 python3 -c "import json;d=json.load(open('$SET'));print(str(d.get('forward'))[:240])" 2>/dev/null)"
echo "[C] LOCK_BEFORE:"; timeout 6 ls -l $H/.our-free-model/service.lock 2>/dev/null
# dsh forward 端口对齐 tier0-dsh.base_url(18900)：只改端口+启用，不改结构
python3 - "$SET" <<'PY'
import sys,json
p=sys.argv[1]; d=json.load(open(p)); f=d.setdefault('forward',{})
f['enabled']=True; f['host']='127.0.0.1'; f['port']=18900
json.dump(d,open(p,'w'),ensure_ascii=False,indent=2)
print('[C] FORWARD_SET',f)
PY
# 清陈旧锁（备份后删），ofm.log 已实证「service.lock 归属无法确认」是启动失败因
[ -f "$H/.our-free-model/service.lock" ] && cp "$H/.our-free-model/service.lock" "$H/service.lock.bak_direct_$TS" && rm -f "$H/.our-free-model/service.lock" && echo "[C] STALE_LOCK_REMOVED"
echo "[C] CLI_HELP:"; (cd "$DSHD" && timeout 12 node packages/standalone/cli.mjs --help </dev/null 2>&1 | head -c 700); echo
# 启动真模型上游（唯一新增的是进程，不是策略层）
setsid nohup bash -c "cd '$DSHD' && node packages/standalone/cli.mjs" </dev/null >>"$H/dsh_direct.out" 2>&1 &
echo "[C] DSH_SPAWN=$!"
sleep 8
for p in 18900 18899; do printf "[C] DSH_%s=" $p; timeout 4 curl -s -m2 -o /dev/null -w %{http_code} http://127.0.0.1:$p/v1/models </dev/null; echo; done
echo "[C] DSH_MODELS=$(timeout 6 curl -s -m4 http://127.0.0.1:18900/v1/models </dev/null | tr -cd '\11\12\15\40-\176' | head -c 260)"
echo "[C] DSH_LOG:"; timeout 6 tail -12 "$H/dsh_direct.out" 2>/dev/null | tr -cd '\11\12\15\40-\176'

echo "[C2] GW_RELOAD (cfg in memory, exact pid, no pkill)"
GPID=$(timeout 6 ps -ef 2>/dev/null | grep "python3 $G" | grep -v grep | awk '{print $2}' | head -1)
echo "[C2] OLD_PID=$GPID"
[ -n "$GPID" ] && kill "$GPID" 2>/dev/null
sleep 4
if [ "$(timeout 3 curl -s -m2 -o /dev/null -w %{http_code} http://127.0.0.1:18901/health </dev/null)" != "200" ]; then
  setsid nohup python3 "$G" </dev/null >>"$H/omni_gateway.out" 2>&1 &
  sleep 3; echo "[C2] MANUAL_SPAWN=$!"
fi
echo "[C2] NEW_PID=$(timeout 6 ps -ef 2>/dev/null | grep "python3 $G" | grep -v grep | awk '{print $2}' | head -1)"

echo "[D] VERIFY_DIRECT_MODEL"
echo "[D] HEALTH=$(timeout 5 curl -s -m3 http://127.0.0.1:18901/health </dev/null | tr -cd '\11\12\15\40-\176' | head -c 1000)"
for i in 1 2 3; do
  timeout 25 curl -s -m22 -o "$H/dm_plain$i.json" -w "[D] PLAIN$i HTTP=%{http_code}\n" \
    -X POST http://127.0.0.1:18901/v1/chat/completions -H "Content-Type: application/json" \
    -d "{\"model\":\"auto\",\"messages\":[{\"role\":\"user\",\"content\":\"say ok\"}]}" </dev/null
  echo "[D] PLAIN$i BODY=$(timeout 4 head -c 180 "$H/dm_plain$i.json" 2>/dev/null | tr -cd '\11\12\15\40-\176')"
done
timeout 25 curl -s -m22 -o "$H/dm_sens.json" -w "[D] SENS HTTP=%{http_code}\n" \
  -X POST http://127.0.0.1:18901/v1/chat/completions -H "Content-Type: application/json" \
  -H "X-Data-Class: sensitive" \
  -d "{\"model\":\"auto\",\"messages\":[{\"role\":\"user\",\"content\":\"status\"}]}" </dev/null
echo "[D] SENS_BODY=$(timeout 4 head -c 240 "$H/dm_sens.json" 2>/dev/null | tr -cd '\11\12\15\40-\176')"
echo "[D] HEALTH_AFTER=$(timeout 5 curl -s -m3 http://127.0.0.1:18901/health </dev/null | tr -cd '\11\12\15\40-\176' | head -c 1000)"
echo "[D] GWLOG:"; timeout 6 tail -60 "$H/omni_gateway.out" 2>/dev/null | tr -cd '\11\12\15\40-\176' | grep -E "OK tier|COOLDOWN|CLIENT_ERR" | tail -14

echo "[E] POLICY_UNCHANGED"
echo "[E] SENSITIVE_POLICY=$(timeout 6 grep -c 'trusted-only+503' "$G" 2>/dev/null)"
echo "[E] MARKERS=$(timeout 4 cat $H/.omni_markers.json 2>/dev/null | tr -cd '\11\12\15\40-\176' | head -c 200)"
echo "[E] TIER_COUNT=$(python3 -c "import json;print(len(json.load(open('$CFG'))['tiers']))" 2>/dev/null)"
echo "[E] ROLLBACK=cp $H/fallback_config.json.bak_direct_$TS $CFG"
echo "[9] DONE $(date -u +%FT%TZ) boot_layer=UNTOUCHED"
