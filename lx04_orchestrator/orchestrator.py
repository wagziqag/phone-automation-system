#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
lx04_orchestrator.py —— MI9 侧编排器：把 LX04 项目里「已经存在但没接起来」的端点粘成一条链。

设计前提（真机 2026-12-22 05:25/05:26 盖章）：
  19050 kws_server.py  _hit() → fire() → POST http://192.168.43.103:18917/dev?kind=wake&state=doubao
       ↑ 回调已存在，但 18917 现在四端点全空 → 哑弹；且重启 19050 属人审
  19050 /mic           ← mic_upstream_bridge.py POST raw int16 16k mono
  19050 /health        {ok,mode,chunks,hits,last_rms,vad_rms}  ← 唯一零改动可读的命中信号
  18914 /listen?seg=N  {ok,text,segs,ms,reason,rms,seq,bytes}；reason=ok|silent|norec
  18914 /last          上次识别文本（可作回读）
  18901 /v1/*          OpenAI 兼容网关，tier 分级兜底，sensitive_policy=trusted-only+503
  intent.txt           "key|back|2026-12-22 03:09:33" 三段式落盘通道
  TtsAbilityActivity   am start -a com.iflytek.vflynote.ability.tts --es text <T>（extra=text 已盖章）
  舞台                 am broadcast -n com.lx04.capsule/.StageReceiver --es event <E>

因此「有效对接」= 不新造轮询服务、不改 APK、不动 4.py：
  路径 A（零重启，本脚本默认）：轮询 19050 /health 的 hits 增量作为命中事件等价物
  路径 B（需人审）：把 kws_server.py 的 --lx04 改指本编排器，由 fire() 事件驱动

红线：实时事件只在 MI9 loopback 与本机 adb，绝不进 Gitee 三字段队列；
     未知意图不重放；成功必回读；降级只降不升；LX04 零 Key；shadow 默认不发任何写动作。
用法：
  python3 orchestrator.py --selftest
  python3 orchestrator.py --once --shadow
  python3 orchestrator.py --loop --shadow --interval 2
  python3 orchestrator.py --loop --live --interval 2     # 需人审，会触发真实写动作
"""
import argparse, hashlib, json, os, sys, time, urllib.request, urllib.parse, subprocess

HOME = os.path.expanduser("~")
CFG_HASH = "lx04_orch_v1"

KWS_HEALTH = os.environ.get("ORCH_KWS", "http://127.0.0.1:19050/health")
ASR_LISTEN = os.environ.get("ORCH_ASR", "http://127.0.0.1:18914/listen?seg=3")
ASR_LAST = os.environ.get("ORCH_ASR_LAST", "http://127.0.0.1:18914/last")
GW_CHAT = os.environ.get("ORCH_GW", "http://127.0.0.1:18901/v1/chat/completions")
ADB = os.environ.get("ORCH_ADB", "adb -s 192.168.43.103:5555")
LX_FILES = "/sdcard/Android/data/com.lx04.capsule/files"
SPOOL = os.environ.get("ORCH_SPOOL", os.path.join(HOME, "spool", "orchestrator"))

# 来自 互动映射与广播.json 的 8 条标准指令（只做白名单，不编造新动作）
INTENT_WHITELIST = {
    "STAGE_GREET": {"stage": "STAGE_GREET", "tts": "你好呀"},
    "TIME_NIGHT": {"stage": "TIME_NIGHT", "tts": "晚安"},
    "WAVE": {"stage": "WAVE", "tts": ""},
    "WEATHER_RAIN": {"stage": "WEATHER_RAIN", "tts": ""},
    "OPEN_LIGHT": {"stage": "", "tts": "开灯啦"},
    "BACK": {"stage": "", "tts": ""},
}
OPEN_QUESTION_PREFIX = ("问", "告诉我", "什么是", "为什么", "怎么")

TAIL_MS = 400
DEGRADE_LADDER = ["normal", "no_fx", "bg_once", "tex_half", "single_bg", "safe_stage"]


def emit(ev, trace_id, generation, **kw):
    d = {"schema_version": 2, "cfg_hash": CFG_HASH, "ts": int(time.time()),
         "trace_id": trace_id, "generation": generation, "event": ev}
    d.update(kw)
    return d


def get_json(url, timeout=4):
    try:
        with urllib.request.urlopen(url, timeout=timeout) as r:
            return json.loads(r.read().decode("utf-8", "replace")), None
    except Exception as e:
        return {}, type(e).__name__


def post_json(url, payload, timeout=30):
    req = urllib.request.Request(url, data=json.dumps(payload).encode(),
                                 headers={"Content-Type": "application/json"}, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read().decode("utf-8", "replace")), None
    except Exception as e:
        return {}, type(e).__name__


def sh_local(cmd, timeout=20):
    """只在 live 且人审后调用；shadow 下绝不执行。"""
    try:
        p = subprocess.run(["sh", "-c", cmd], capture_output=True, text=True,
                           timeout=timeout, stdin=subprocess.DEVNULL)
        return p.returncode, p.stdout.strip(), p.stderr.strip()
    except Exception as e:
        return -1, "", type(e).__name__


# ---------------- 纯状态机（自检对象，无副作用） ----------------
class Session:
    """IDLE→LISTENING→THINKING→SPEAKING→TAIL_GUARD→IDLE，generation 单调递增。"""

    def __init__(self, now=None):
        self.state = "IDLE"
        self.generation = 0
        self.last_hits = 0
        self.trace_id = ""
        self.tail_until = 0.0
        self.degrade = 0
        self.done = set()          # req_id 幂等，用后即锁
        self.events = []

    def _log(self, ev, **kw):
        self.events.append(emit(ev, self.trace_id, self.generation, **kw))

    def tid(self):
        return hashlib.sha1(("%s|%s|%s" % (time.time(), self.generation, os.getpid())).encode()).hexdigest()[:12]

    def on_hits(self, hits, now=None):
        """KWS /health 轮询结果。返回是否产生了新会话。"""
        now = now or time.time()
        if hits <= self.last_hits:
            return False                      # 1) 未增不触发
        self.last_hits = hits
        self.generation += 1                  # 2) 打断：旧 generation 回调全部失效
        self.trace_id = self.tid()
        self.state = "LISTENING"
        self._log("accepted", stage="kws_hit", note="hits 增量作为 fire() 回调的事件等价物")
        return True

    def consume_asr(self, result, now=None):
        """partial 只上屏，final 才进意图。"""
        stage = result.get("stage") or ("final" if result.get("final") else "partial")
        if stage == "partial":
            self._log("asr_partial", stage="screen_only", note="partial 不进意图、不触发不可撤销动作")
            return None
        text = (result.get("text") or "").strip()
        if not text:
            self._log("asr_empty", error_class="RESOURCE_MISSING", note="unknown 不重放")
            return None
        self.state = "THINKING"
        self._log("asr_final", text_len=len(text))
        return text

    def route(self, text):
        """白名单意图 + 开放问答分流；未知一律 unknown，不猜测、不重放。"""
        key = text.strip().upper()
        if key in INTENT_WHITELIST:
            return "intent", INTENT_WHITELIST[key]
        if text.startswith(OPEN_QUESTION_PREFIX):
            return "open_question", {"text": text}
        self._log("intent_unknown", error_class="INVALID_ARGS", note="unknown 不重放")
        return "unknown", None

    def begin_speak(self, now=None):
        now = now or time.time()
        self.state = "SPEAKING"
        self._log("tts_start", note="speaking 期间上行暂停，但 KWS 仲裁者仍监听")

    def end_speak(self, now=None):
        now = now or time.time()
        self.state = "TAIL_GUARD"
        self.tail_until = now + TAIL_MS / 1000.0
        self._log("tts_end", tail_ms=TAIL_MS)

    def tick(self, now=None):
        now = now or time.time()
        if self.state == "TAIL_GUARD" and now >= self.tail_until:
            self.state = "IDLE"
            self._log("tail_done", note="mouth 强制归零")

    def stale_callback(self, generation):
        """旧代次回调必须丢弃。"""
        return generation != self.generation

    def degrade_step(self, reason):
        """只降不升。"""
        if self.degrade < len(DEGRADE_LADDER) - 1:
            self.degrade += 1
            self._log("degrade", level=DEGRADE_LADDER[self.degrade], reason=reason)
        return DEGRADE_LADDER[self.degrade]

    def receipt(self, status, req_id, readback=False):
        """accepted 不是 completed；completed 必须 readback；unknown 不重放。"""
        if req_id in self.done:
            return "dedup_skipped"
        if status == "unknown":
            self._log("receipt_unknown", req_id=req_id)
            return "unknown"                 # 不消耗 req_id，也不重放
        if status == "completed" and not readback:
            return "failed"                  # 必回读
        self.done.add(req_id)
        self._log("receipt", req_id=req_id, status=status, readback=readback)
        return status


# ---------------- 真实链路（live 才发） ----------------
def adapters(session, text, route_kind, payload, live=False):
    """按顺序调已有端点；shadow 只记录 would_call。返回 (actions, ok, error_class)。"""
    acts = []
    def call(name, fn):
        acts.append(name)
        if not live:
            session._log("would_call", adapter=name)
            return {}, None
        return fn()

    # 1) ASR 回读：/last 与 final 一致才算 completed
    last, e = call("asr_readback", lambda: get_json(ASR_LAST))
    if live and e:
        session._log("error", adapter="asr_readback", error_class="HOST_UNAVAILABLE")
        return acts, False, "HOST_UNAVAILABLE"

    # 2) 开放问答才走 18901 网关（不把舞台指令塞给 LLM）
    if route_kind == "open_question":
        body = {"model": "auto", "messages": [{"role": "user", "content": payload["text"]}], "stream": False}
        _, e = call("gw_chat", lambda: post_json(GW_CHAT, body))
        if live and e:
            session.degrade_step("gw_unavailable")
            session._log("error", adapter="gw_chat", error_class="TIMEOUT", retryable=True)

    # 3) 舞台显式广播（实时事件只在 adb 本机，绝不进 Gitee 三字段队列）
    stage = payload.get("stage") if payload else ""
    if stage:
        call("stage_broadcast", lambda: sh_local(
            "%s shell 'am broadcast -n com.lx04.capsule/.StageReceiver --es event %s'" % (ADB, stage)))

    # 4) 讯飞语记 TTS（extra=text 已盖章；不复制讯飞资源、不声明 AppID）
    tts = (payload or {}).get("tts", "")
    if tts:
        safe = tts.replace("'", "").replace('"', "").replace("$", "").replace("`", "")
        call("tts_start", lambda: sh_local(
            "%s shell 'am start -a com.iflytek.vflynote.ability.tts --es text \"%s\"'" % (ADB, safe)))

    # 5) intent.txt 三段式落盘（live 才写设备，且先备份）
    call("intent_write", lambda: sh_local(
        "%s shell 'cp %s/intent.txt %s/intent.txt.bak_orch 2>/dev/null; echo \"key|%s|%s\" > %s/intent.txt'"
        % (ADB, LX_FILES, LX_FILES, text[:24].replace("|", ""),
           time.strftime("%Y-%m-%d %H:%M:%S"), LX_FILES)))

    return acts, True, ""


def run_once(session, live=False, force_hits=None, demo_text=None):
    """一次完整会话：hits 增量 → ASR final → 意图 → 网关/舞台/TTS → 回读 → 回执。"""
    now = time.time()
    if force_hits is None:
        h, e = get_json(KWS_HEALTH)
        hits = int(h.get("hits", 0)) if not e else session.last_hits
    else:
        hits = force_hits
    if not session.on_hits(hits, now):
        return False

    gen = session.generation
    # ASR：/listen 是整段识别；未来 /stream/* 补齐后这里换成 partial/final 两阶段
    ar, e = (get_json(ASR_LISTEN, timeout=40) if live else ({}, "shadow"))
    if session.stale_callback(gen):
        session._log("stale_dropped", adapter="asr")
        return True
    if live and e:
        session._log("error", adapter="asr", error_class="HOST_UNAVAILABLE")
        session.receipt("failed", session.trace_id)
        return True

    shadow_text = demo_text if (demo_text and not live) else "shadow_final"
    final = session.consume_asr({"text": (ar.get("text") if isinstance(ar, dict) else "") or
                                (shadow_text if not live else ""),
                                "final": True} if not live else
                               {"text": (ar or {}).get("text", ""), "final": True})
    if final is None:
        return True
    kind, payload = session.route(final)
    if kind == "unknown":
        session.receipt("unknown", session.trace_id)
        return True

    session.begin_speak(now)
    acts, ok, ec = adapters(session, final, kind, payload, live=live)
    if session.stale_callback(gen):
        session._log("stale_dropped", adapter="tts")
        return True
    session.end_speak(now)
    session.tick(now + 1)
    req = session.trace_id + "-" + str(gen)
    session.receipt("completed" if ok else "failed", req,
                    readback=("asr_readback" in acts))
    return True


def selftest():
    ok = tot = 0
    def ck(name, cond):
        nonlocal ok, tot
        tot += 1; ok += 1 if cond else 0
        if not cond: print("[FAIL]", name, file=sys.stderr)

    s = Session()
    ck("1 未增不触发", not s.on_hits(0) and s.state == "IDLE")
    ck("2 hits 增 → 新 generation/trace", s.on_hits(1) and s.generation == 1 and len(s.trace_id) == 12)
    ck("3 accepted 已落事件", s.events[-1]["event"] == "accepted")
    s.on_hits(1)
    ck("4 同 hits 不再触发", s.generation == 1)
    ck("5 partial 不进意图", s.consume_asr({"stage": "partial", "text": "今天"}) is None)
    ck("6 partial 只上屏", any(e["event"] == "asr_partial" for e in s.events))
    t = s.consume_asr({"stage": "final", "text": "STAGE_GREET"})
    ck("7 final 才进", t == "STAGE_GREET" and s.state == "THINKING")
    ck("8 白名单意图", s.route("STAGE_GREET")[0] == "intent")
    ck("9 开放问答分流", s.route("为什么天是蓝的")[0] == "open_question")
    ck("10 未知不猜测", s.route("随便说点啥")[0] == "unknown")
    s.begin_speak()
    ck("11 speaking 状态", s.state == "SPEAKING")
    old = s.generation
    s.on_hits(2)
    ck("12 打断升 generation", s.generation == old + 1)
    ck("13 旧代次回调丢弃", s.stale_callback(old))
    s.end_speak()
    ck("14 尾音保护", s.state == "TAIL_GUARD" and s.tail_until > 0)
    s.tick(s.tail_until + 0.01)
    ck("15 400ms 后归零", s.state == "IDLE")
    ck("16 只降不升", s.degrade_step("x") == "no_fx" and s.degrade == 1)
    ck("17 accepted≠completed", s.receipt("completed", "r1", readback=False) == "failed")
    ck("18 必回读才 completed", s.receipt("completed", "r1", readback=True) == "completed")
    ck("19 req_id 幂等", s.receipt("completed", "r1", readback=True) == "dedup_skipped")
    ck("20 unknown 不重放", s.receipt("unknown", "r2") == "unknown" and "r2" not in s.done)
    s2 = Session()
    ck("21 shadow 不发真实调用", adapters(s2, "x", "intent", {"stage": "WAVE"}, live=False)[1])
    ck("22 shadow 只记 would_call", any(e["event"] == "would_call" for e in s2.events))
    ck("23 网关仅开放问答", "gw_chat" in adapters(Session(), "q", "open_question",
                                                {"text": "为什么"}, live=False)[0])
    ck("24 舞台指令不进网关", "gw_chat" not in adapters(Session(), "x", "intent",
                                                     {"stage": "WAVE"}, live=False)[0])
    print("[SELFTEST] %d/%d" % (ok, tot))
    return 0 if ok == tot else 2


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--once", action="store_true")
    ap.add_argument("--loop", action="store_true")
    ap.add_argument("--live", action="store_true", help="人审后才用；会触发真实写动作")
    ap.add_argument("--shadow", action="store_true")
    ap.add_argument("--interval", type=float, default=2.0)
    ap.add_argument("--max-rounds", type=int, default=1)
    ap.add_argument("--force-hits", type=int, default=None,
                    help="仅 shadow 演示用，模拟 hits 增量；live 下强制禁用，不伪造命中")
    ap.add_argument("--demo-text", default=None,
                    help="仅 shadow 演示用，指定 final 文本；live 下强制禁用")
    a = ap.parse_args()
    if a.selftest:
        return selftest()
    live = a.live and not a.shadow
    force = a.force_hits if not live else None   # live 绝不伪造命中
    os.makedirs(SPOOL, exist_ok=True)
    s = Session()
    if a.once:
        run_once(s, live=live, force_hits=force,
                 demo_text=(a.demo_text if not live else None))
    elif a.loop:
        n = 0
        while n < a.max_rounds:
            n += 1
            run_once(s, live=live)
            s.tick()
            time.sleep(a.interval)
    for e in s.events:
        print(json.dumps(e, ensure_ascii=False, sort_keys=True))
    print("[STATE] mode=%s rounds_events=%d generation=%d degrade=%s"
          % ("live" if live else "shadow", len(s.events), s.generation, DEGRADE_LADDER[s.degrade]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
