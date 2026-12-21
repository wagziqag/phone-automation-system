#!/usr/bin/env python3
# trace_probe.py —— 全链路只读观测探针（补报告缺口 #1/#2 的落地物）
# 只在 MI9 侧跑：读 19050 /health、bridge 日志、LX04 hb.json（经 adb 只读），
# 输出带 trace_id 的结构化 JSONL 到 stdout；不写 LX04、不改服务、不重放、不联网上传。
# 核心：把 hb.json 的 rms=0 假零拆成 unknown / zero / stale / active 四态。
import json, os, subprocess, sys, time, hashlib

HOME = os.path.expanduser("~")
ADB = "adb -s 192.168.43.103:5555"
HB = "/sdcard/Android/data/com.lx04.capsule/files/pcm/hb.json"
SEQ = "/sdcard/Android/data/com.lx04.capsule/files/pcm/seq"
BRIDGE_LOG = os.path.join(HOME, "mic_bridge_run.log")
STALE_SEC = 120


def sh(cmd, timeout=12):
    try:
        p = subprocess.run(["sh", "-c", cmd], capture_output=True, text=True,
                           timeout=timeout, stdin=subprocess.DEVNULL)
        return p.returncode, p.stdout.strip(), p.stderr.strip()
    except Exception as e:
        return -1, "", str(e)[:120]


def curl(url):
    rc, o, _ = sh("curl -s -m 3 %s </dev/null" % url, 6)
    if rc != 0 or not o:
        return {}
    try:
        return json.loads(o)
    except Exception:
        return {}


def read_remote(path):
    rc, o, _ = sh("%s shell 'cat %s'" % (ADB, path), 12)
    if rc != 0 or not o:
        return {}, rc
    try:
        return json.loads(o), rc
    except Exception:
        return {}, rc


def audio_state(hb, now=None):
    """四态裁决：unknown(信道不可读) / stale(心跳过期) / zero(有效采样但能量为零)
       / active(有真信号) / gated(能量低于门控, 假零嫌疑)"""
    if not hb:
        return "unknown", "hb_unreadable"
    now = now or int(time.time())
    ts = hb.get("ts", 0)
    if not isinstance(ts, (int, float)) or now - ts > STALE_SEC:
        return "stale", "hb_age=%ss" % (now - ts if isinstance(ts, (int, float)) else "?")
    rms = hb.get("rms", 0); peak = hb.get("peak", 0)
    thr = hb.get("thr", 0); floor = hb.get("floor", 0)
    if hb.get("paused") is True:
        return "zero", "paused=true"
    if rms == 0 and peak == 0:
        # 有 fresh 心跳、ring 全零：可能是真静音，也可能是 thr/floor 把低幅样本量化掉了
        return "gated", "rms=0 peak=0 thr=%s floor=%s (假零嫌疑, 不参与门控判定)" % (thr, floor)
    if thr and rms < thr:
        return "gated", "rms=%s < thr=%s" % (rms, thr)
    return "active", "rms=%s peak=%s" % (rms, peak)


def emit(ev, **kw):
    d = {"trace_id": TID, "ts": int(time.time()), "event": ev,
         "cfg_hash": CFG, "schema_version": 2}
    d.update(kw)
    print(json.dumps(d, ensure_ascii=False, sort_keys=True))
    return d


def selftest():
    ok = tot = 0
    def ck(n, c):
        nonlocal ok, tot; tot += 1; ok += 1 if c else 0
        if not c: print("[FAIL]", n, file=sys.stderr)
    now = int(time.time())
    ck("无 hb → unknown", audio_state({}, now)[0] == "unknown")
    ck("过期心跳 → stale", audio_state({"ts": now - 999, "rms": 999}, now)[0] == "stale")
    ck("fresh 全零 → gated", audio_state({"ts": now, "rms": 0, "peak": 0, "thr": 200, "floor": 60}, now)[0] == "gated")
    ck("低幅未过门 → gated", audio_state({"ts": now, "rms": 4, "peak": 82, "thr": 200}, now)[0] == "gated")
    ck("真信号 → active", audio_state({"ts": now, "rms": 1378, "peak": 25784, "thr": 200}, now)[0] == "active")
    ck("paused → zero", audio_state({"ts": now, "rms": 0, "paused": True}, now)[0] == "zero")
    ck("四态互异", len({audio_state(x, now)[0] for x in [
        {}, {"ts": now - 999}, {"ts": now, "rms": 0, "peak": 0, "thr": 200},
        {"ts": now, "rms": 1378, "peak": 25784, "thr": 200}]}) == 4)
    print("[SELFTEST] %d/%d" % (ok, tot))
    return 0 if ok == tot else 2


if __name__ == "__main__":
    if "--selftest" in sys.argv:
        sys.exit(selftest())
    TID = hashlib.sha1(("%s|%s" % (time.time(), os.getpid())).encode()).hexdigest()[:12]
    CFG = "trace_probe_v1"
    events = []
    rc, o, _ = sh("adb connect 192.168.43.103:5555 </dev/null", 8)
    events.append(emit("audio", stage="adb_connect", rc=rc, out=o[:60]))

    kws = curl("http://127.0.0.1:19050/health")
    events.append(emit("kws", **({"stage": "health", "hits": kws.get("hits"),
                                 "chunks": kws.get("chunks"), "last_rms": kws.get("last_rms"),
                                 "vad_rms": kws.get("vad_rms")} if kws else
                                {"stage": "health", "state": "unknown"})))

    gw = curl("http://127.0.0.1:18901/health")
    events.append(emit("gateway", stage="health", alive_tiers=gw.get("alive_tiers", [])))

    hb, rc = read_remote(HB)
    state, why = audio_state(hb)
    events.append(emit("audio", stage="hb", state=state, why=why,
                       hb_ts=hb.get("ts"), hb_rms=hb.get("rms"), hb_peak=hb.get("peak")))

    rc, seq, _ = sh("%s shell 'cat %s'" % (ADB, SEQ), 10)
    events.append(emit("audio", stage="seq", seq=seq.strip(), rc=rc))

    try:
        with open(BRIDGE_LOG, "rb") as f:
            f.seek(0, 2); sz = f.tell(); f.seek(max(0, sz - 600)); tail = f.read().decode("utf-8", "replace")
        lines = [x for x in tail.splitlines() if '"round"' in x][-3:]
        posts = [json.loads(x).get("posted") for x in lines]
    except Exception:
        posts = []
    events.append(emit("audio", stage="bridge_tail", posts=posts,
                       stalled=bool(posts) and all(p == 0 for p in posts)))

    chain = {
        "kws_ok": bool(kws), "gw_ok": bool(gw), "hb_fresh": state != "unknown" and state != "stale",
        "audio_real": state == "active", "upstream_stalled": events[-1].get("stalled")
    }
    emit("verdict", chain=chain,
         note="audio_real=False 时任何 KWS 调参都在下游; 先修 seg 落盘与 hb 假零")
