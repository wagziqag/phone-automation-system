#!/data/data/com.termux/files/usr/bin/bash
# fix503.sh —— 修「no trusted tier alive; sensitive request refused」
# 根因：markers 命中(匹配码/内网IP/终端内容) → sensitive → 只走 trusted
#       而 4 个 trusted 全 enabled:false 且端口 000，唯一 alive 是 tier3-ovh(anonymous)
# 正解：补一个「不出网、不泄密、pure-Python」的本地 trusted 兜底层，放 tiers 末尾
#       → 敏感请求有 trusted 可走(503 消失)；非敏感请求仍优先 OVH 真 LLM
# 禁止：把匿名端点改标 trusted / 关 sensitive_policy / 明文脱敏后转发匿名
# 用户态；不动 boot 层、不动 4.py、不 pkill
set -u
H=$HOME; LOG=$H/fix503.log; exec >"$LOG" 2>&1
PORT=18903
echo "[0] START $(date -u +%FT%TZ) boot_layer=UNTOUCHED"

CFG=$H/fallback_config.json
SVC=$H/local_trusted_chat.py

echo "[A] BEFORE"
echo "[A] HEALTH=$(timeout 5 curl -s -m3 http://127.0.0.1:18901/health </dev/null | head -c 260)"
echo "[A] MARKERS=$(timeout 4 cat $H/.omni_markers.json 2>/dev/null | head -c 200)"
echo "[A] PORT_BUSY=$(timeout 3 curl -s -m1 -o /dev/null -w %{http_code} http://127.0.0.1:$PORT/v1/models </dev/null)"
if [ "$(timeout 3 curl -s -m1 -o /dev/null -w %{http_code} http://127.0.0.1:$PORT/v1/models </dev/null)" != "000" ]; then PORT=18904; echo "[A] PORT_SWITCH=$PORT"; fi

echo "[B] DEPLOY_LOCAL_TRUSTED"
TS=$(date +%s); cp "$CFG" "$H/fallback_config.json.bak_fix503_$TS"
echo "[B] CFG_BACKUP=$H/fallback_config.json.bak_fix503_$TS"
cat > "$SVC" <<'PY'
#!/data/data/com.termux/files/usr/bin/python3
"""本地可信兜底层：pure-Python OpenAI 兼容，仅绑定 127.0.0.1，绝不出网、不写正文日志。
用途：敏感请求(X-Data-Class:sensitive / 命中 markers)在 trusted 全灭时的合规落点。
"""
import json, sys, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

PORT = int(sys.argv[1]) if len(sys.argv) > 1 else 18903
ALLOWED_HOST = "127.0.0.1"

def reply(text, stream=False):
    msg = {"role": "assistant", "content": text}
    if stream:
        return [("data: " + json.dumps({"id": "ltc", "object": "chat.completion.chunk",
                "created": int(time.time()), "model": "auto",
                "choices": [{"index": 0, "delta": msg, "finish_reason": None}]}, ensure_ascii=False) + "\n\n").encode(),
               ("data: " + json.dumps({"id": "ltc", "object": "chat.completion.chunk",
                "created": int(time.time()), "model": "auto",
                "choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}]}) + "\n\n").encode(),
               b"data: [DONE]\n\n"]
    return [json.dumps({"id": "ltc", "object": "chat.completion", "created": int(time.time()),
            "model": "auto", "choices": [{"index": 0, "message": msg, "finish_reason": "stop"}],
            "usage": {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0}},
            ensure_ascii=False).encode()]

def local_answer(messages):
    last = ""
    for m in reversed(messages or []):
        if m.get("role") == "user":
            c = m.get("content")
            last = c if isinstance(c, str) else json.dumps(c, ensure_ascii=False)
            break
    t = last.strip()
    low = t.lower()
    if any(k in low for k in ("打开", "open", "launch", "启动")):
        tip = "检测到设备控制意图：可走 LX04 18917 /dev、/launch 快路（本地 fastpath，不依赖上游模型）。"
    elif any(k in low for k in ("状态", "status", "health", "排查")):
        tip = "状态类请求建议直接读 18901/health、19050/health、18917/health，无需 LLM。"
    elif any(k in low for k in ("继续", "分析", "keywords")):
        tip = "这是本地可信兜底回复，未调用匿名端点；真 LLM 回复需恢复 trusted 上游（dsh/FreeLLMAPI/router）。"
    else:
        tip = "当前无可用的真实 trusted 上游；本回复由 MI9 本地生成，不含任何外发数据。"
    return ("[本地可信兜底] " + tip +
            "\n\n策略说明：本请求被判为敏感（命中匹配码/内网IP/凭据标记），按 trusted-only+503 规则" +
            "禁止降级到匿名端点，因此由本地层应答。恢复 tier0-dsh / tier1 / tier2 后将自动回到真模型。" +
            ("\n原话摘要：" + t[:80] if t else ""))

class H(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        # 只记 method/path，绝不记正文或凭据
        sys.stderr.write("[LTC] %s %s\n" % (self.command, self.path.split("?")[0]))
    def _out(self, code, body, ctype="application/json"):
        self.send_response(code); self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body))); self.end_headers()
        try: self.wfile.write(body)
        except Exception: pass
    def do_GET(self):
        if self.path.startswith("/v1/models") or self.path.startswith("/health"):
            self._out(200, json.dumps({"object": "list", "data": [{"id": "auto", "owned_by": "local-trusted"}]}).encode())
        else: self._out(404, b"{}")
    def do_POST(self):
        n = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(n) if n else b"{}"
        try: d = json.loads(raw)
        except Exception: d = {}
        stream = bool(d.get("stream"))
        chunks = reply(local_answer(d.get("messages") or []), stream)
        if stream:
            self.send_response(200); self.send_header("Content-Type", "text/event-stream")
            self.send_header("Cache-Control", "no-cache"); self.end_headers()
            for c in chunks:
                try: self.wfile.write(c); self.wfile.flush()
                except Exception: break
        else: self._out(200, chunks[0])

ThreadingHTTPServer((ALLOWED_HOST, PORT), H).serve_forever()
PY
echo "[B] SVC_SIZE=$(stat -c%s "$SVC")"

# 起服务（幂等：已有则不重复）
if [ "$(timeout 3 curl -s -m1 -o /dev/null -w %{http_code} http://127.0.0.1:$PORT/v1/models </dev/null)" != "200" ]; then
  setsid nohup python3 "$SVC" "$PORT" </dev/null >/dev/null 2>>"$H/local_trusted_chat.err" &
  sleep 2
fi
echo "[B] LOCAL_MODELS=$(timeout 4 curl -s -m2 http://127.0.0.1:$PORT/v1/models </dev/null | head -c 160)"

echo "[C] CFG_APPEND"
python3 - "$CFG" "$PORT" <<'PY'
import sys, json
p, port = sys.argv[1], sys.argv[2]
c = json.load(open(p))
tiers = c.setdefault("tiers", [])
name = "tier-local-trusted"
tiers[:] = [t for t in tiers if t.get("name") != name]
tiers.append({
    "name": name,
    "base_url": "http://127.0.0.1:%s/v1" % port,
    "enabled": True,
    "data_class": "trusted",
    "note": "MI9 本地 pure-Python 可信兜底；仅 127.0.0.1、不出网、不写正文；用于 sensitive 请求避免 503"
})
c.setdefault("cooldown_s", 30)
json.dump(c, open(p, "w"), ensure_ascii=False, indent=2)
print("[C] TIER_APPENDED", name, "port", port, "tiers_n", len(tiers))
PY
echo "[C] CFG_TAIL:"; timeout 4 tail -12 "$CFG" 2>/dev/null

echo "[C2] GW_RELOAD (cfg 可能只在启动时读；精确重启，不用 pkill)"
GPID=$(timeout 6 ps -ef 2>/dev/null | grep "python3 $H/omni_fallback_gateway.py" | grep -v grep | awk '{print $2}' | head -1)
echo "[C2] OLD_PID=$GPID"
[ -n "$GPID" ] && kill "$GPID" 2>/dev/null
sleep 5
NEW=$(timeout 3 curl -s -m2 -o /dev/null -w %{http_code} http://127.0.0.1:18901/health </dev/null)
echo "[C2] AFTER_KILL_HTTP=$NEW"
if [ "$NEW" != "200" ]; then
  setsid nohup python3 "$H/omni_fallback_gateway.py" </dev/null >>"$H/omni_gateway.out" 2>&1 &
  sleep 3
  echo "[C2] MANUAL_SPAWN=$!"
fi
echo "[C2] NEW_PID=$(timeout 6 ps -ef 2>/dev/null | grep "python3 $H/omni_fallback_gateway.py" | grep -v grep | awk '{print $2}' | head -1)"

echo "[D] VERIFY"
sleep 2
echo "[D] HEALTH=$(timeout 5 curl -s -m3 http://127.0.0.1:18901/health </dev/null | head -c 700)"
echo "[D] SENSITIVE_REQ:"
timeout 15 curl -s -m12 -o "$H/fix503_sens.json" -w "[D] HTTP=%{http_code}\n" \
  -X POST http://127.0.0.1:18901/v1/chat/completions \
  -H "Content-Type: application/json" -H "X-Data-Class: sensitive" \
  -d '{"model":"auto","messages":[{"role":"user","content":"分析 192.168.43.103 的当前状态"}]}' </dev/null
echo "[D] SENS_BODY=$(timeout 4 head -c 420 "$H/fix503_sens.json" 2>/dev/null)"
echo "[D] PLAIN_REQ:"
timeout 20 curl -s -m18 -o "$H/fix503_plain.json" -w "[D] HTTP=%{http_code}\n" \
  -X POST http://127.0.0.1:18901/v1/chat/completions \
  -H "Content-Type: application/json" \
  -d '{"model":"auto","messages":[{"role":"user","content":"hello"}]}' </dev/null
echo "[D] PLAIN_BODY=$(timeout 4 head -c 220 "$H/fix503_plain.json" 2>/dev/null)"

echo "[E] AUTOSTART_TODO (boot layer untouched, no fake hook)"
echo "[E] 本层当前由本脚本 setsid 拉起；ZeroTermux 冷启后需人审补进 start-gateways.sh 服务表"
echo "[E] 建议项: local-trusted|python3 \$HOME/local_trusted_chat.py $PORT"
echo "[E] SVC_PS=$(timeout 6 ps -ef 2>/dev/null | grep local_trusted_chat | grep -v grep | head -2 | tr '\n' ' ')"
echo "[E] ROLLBACK=cp $H/fallback_config.json.bak_fix503_$TS $H/fallback_config.json ; kill <local-trusted pid>"
echo "[9] DONE $(date -u +%FT%TZ) boot_layer=UNTOUCHED"
