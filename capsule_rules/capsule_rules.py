#!/usr/bin/env python3
# capsule_rules.py —— 讯飞增量借鉴的 MI9 侧规则引擎（纯标准库，不联网，不改现有组件）
# 落点：18901 网关 / receipt_publisher spool / mic_upstream_bridge / wait-batch
# 纪律：只新增规则层，不动 4.py / APK / boot；unknown 一律不重放；必回读才报成功
import json, os, time, hmac, hashlib, random

HERE = os.path.dirname(os.path.abspath(__file__))
RULES = os.path.join(HERE, "xfyun_incremental_rules.json")
_cfg = json.load(open(RULES, encoding="utf-8"))
ERR = _cfg["error_taxonomy"]
BO = _cfg["backoff"]
RI = _cfg["request_integrity"]
SD = _cfg["stream_discipline"]
QG = _cfg["quality_gate"]
AT = _cfg["async_task"]
LR = _cfg["local_retention"]

# ---- 1. 错误码七类根因分级 ----

def classify_error(code=None, stderr=""):
    """返回 (root_cause, category_dict)。code 与 stderr 合并匹配；未知一律 unknown，不重试、不重放。"""
    blob = ((str(code) if code is not None else "") + " " + (stderr or "")).lower()
    c = ERR
    if any(k in blob for k in ("11207", "11208", "11209", "11210", "11211", "11212", "18005", "18008")):
        return "license", c["license"]
    if any(k in blob for k in ("18102", "18104", "18105")): return "resource", c["resource"]
    if "18007" in blob or "unauthenticated" in blob: return "auth", c["auth"]
    if "429" in blob or "qps" in blob or "ratelimit" in blob: return "ratelimit", c["ratelimit"]
    if "18501" in blob or "schema" in blob or "invalid" in blob: return "param", c["param"]
    if "timeout" in blob or "rc=35" in blob or "rst" in blob or "refused" in blob: return "network", c["network"]
    if "18200" in blob or "engine" in blob: return "engine", c["engine"]
    return "unknown", {"retry": False, "action": "reconcile_only", "example_codes": []}

def should_retry(code=None, stderr=""):
    cause, cat = classify_error(code, stderr)
    return bool(cat.get("retry")), cause, cat.get("action")

# Failure Taxonomy 增量：request_reached_wire 分 pre/post-wire
# pre-wire（DNS / 连接拒绝 / 连接超时 / 握手前 RST）：请求字节未发出，写操作也 repeat-safe
# post-wire（读超时 / 中段 RST / 截断 / broken pipe）：效果 unknown_outcome，只能状态查询/对账，绝不盲重复
def wire_phase(stderr=""):
    e = (stderr or "").lower()
    if any(k in e for k in ("dns", "name or service not known", "connection refused",
                            "econnrefused", "connect timeout", "connect phase")):
        return "pre_wire"
    if any(k in e for k in ("read timeout", "rst", "reset by peer", "broken pipe",
                            "truncated", "unexpected eof", "rc=35")):
        return "post_wire_unknown_outcome"
    return "unknown"

def backoff_ms(attempt):
    """指数退避 + 全抖动；无固定 sleep，破惊群。attempt 从 1 起。"""
    cap = min(BO["max_ms"], BO["base_ms"] * (BO["factor"] ** max(0, attempt - 1)))
    return random.randint(0, cap) if BO["jitter"] else cap

# ---- 2. 请求完整性：时间窗 + 幂等 ----
_seen = set()
def verify_request(req_id, issued_ts, mac="", secret=""):
    """返回 (ok, reason)。19998 用后即锁之上补防篡改 + 防重放。"""
    now = int(time.time())
    if abs(now - int(issued_ts)) > RI["timestamp_window_sec"]:
        return False, "outside_timestamp_window"
    if req_id in _seen:
        return False, "dedup_hit"
    if secret:
        expect = hmac.new(secret.encode(), (req_id + "|" + str(issued_ts)).encode(), hashlib.sha256).hexdigest()
        if not hmac.compare_digest(expect, mac):
            return False, "bad_mac"
    _seen.add(req_id)
    return True, "ok"

# ---- 3. 流式帧序：中间文本只上屏，末帧才进 TTS ----
def stream_frame_guard(status, seq, text, audio_sec=0):
    f = SD["frame"]
    if status not in (0, 1, 2): return {"ok": False, "action": "schema_error", "why": "bad_status"}
    if not (f["seq_range"][0] <= int(seq) <= f["seq_range"][1]):
        return {"ok": False, "action": "schema_error", "why": "bad_seq"}
    if audio_sec > f["max_audio_sec"]:
        return {"ok": False, "action": "async_task", "why": "audio_over_60s"}
    if status == 2:
        return {"ok": True, "action": "final_to_tts_and_archive", "text": text, "seq": seq}
    return {"ok": True, "action": "partial_to_ui_only", "text": text, "seq": seq}

def config_mutex_check(opts):
    """官方两例互斥：dwa=wpgs 与 vinfo 不可同开；esr 未开离线命令词时 preloads 丢弃。"""
    bad = []
    if opts.get("dwa") == "wpgs" and opts.get("vinfo"): bad.append("dwa_wpgs_xor_vinfo")
    if not opts.get("esr_offline_cmd") and opts.get("preloads"): bad.append("preloads_requires_esr_offline_cmd")
    return (len(bad) == 0), bad

# ---- 4. ISE 音质异常三分类（直接对应 B 路线 rms/peak 数字）----
def quality_gate(rms, peak, floor=3, thr=30):
    anom = []
    if rms < floor * 2: anom.append("volume_too_low")
    if peak >= 32767 * 0.98: anom.append("clipping")
    if 0 < rms < thr and peak > 0 and peak / max(rms, 1) < 2: anom.append("low_snr")
    return {"anomalies": anom, "confidence": 1.0 - 0.25 * len(anom),
            "action": "lower_confidence_not_reject" if anom else "pass",
            "detect": QG["detect"]}

# ---- 5. 异步任务：长内容任务化 + 轮询补偿 ----
def poll_decision(status, calls, task_state=None):
    lim = AT["poll"]
    if status == AT["success_status"]: return "resolve"
    if calls >= lim["max_get_result_calls"]: return "save_state_then_compensate"
    return "save_state_then_compensate" if lim["on_timeout"].startswith("save") else "retry_poll"

def retention_ok(n):
    return n <= LR["receipt_max"]

# ---- 自检 ----
def selftest():
    ok = 0; tot = 0
    def ck(cond):
        nonlocal ok, tot
        tot += 1; ok += 1 if cond else 0
    ck(classify_error("11210")[0] == "license")
    ck(classify_error("18102")[0] == "resource")
    ck(classify_error("429")[0] == "ratelimit")
    ck(classify_error(stderr="TLS RST")[0] == "network")
    ck(classify_error("18200")[0] == "engine")
    ck(classify_error("no_such_code")[0] == "unknown")
    ck(should_retry("11210")[0] is False)
    ck(should_retry("429")[0] is True)
    ck(should_retry(stderr="timeout")[0] is True)
    for a in (1, 2, 3, 9): ck(0 <= backoff_ms(a) <= BO["max_ms"])
    ck(verify_request("a" * 12, int(time.time()))[0] is True)
    ck(verify_request("a" * 12, int(time.time()))[1] == "dedup_hit")
    ck(verify_request("b" * 12, int(time.time()) - 99999)[1] == "outside_timestamp_window")
    ck(verify_request("c" * 12, int(time.time()), "wrong", "s")[1] == "bad_mac")
    ck(stream_frame_guard(1, 5, "中间")["action"] == "partial_to_ui_only")
    ck(stream_frame_guard(2, 6, "最终")["action"] == "final_to_tts_and_archive")
    ck(stream_frame_guard(1, 5, "x", 61)["action"] == "async_task")
    ck(stream_frame_guard(9, 5, "x")["ok"] is False)
    ck(config_mutex_check({"dwa": "wpgs", "vinfo": 1})[0] is False)
    ck(config_mutex_check({"dwa": "wpgs"})[0] is True)
    ck("volume_too_low" in quality_gate(4, 82)["anomalies"])
    ck(quality_gate(3000, 9000)["action"] == "pass")
    ck(poll_decision(9, 1) == "resolve")
    ck(poll_decision(0, 100) == "save_state_then_compensate")
    ck(retention_ok(10) is True and retention_ok(11) is False)
    ck(wire_phase("getaddrinfo EAI_AGAIN / DNS fail") == "pre_wire")
    ck(wire_phase("Connection refused") == "pre_wire")
    ck(wire_phase("TLSv1.3 Client hello then Recv failure: Connection reset by peer") == "post_wire_unknown_outcome")
    ck(wire_phase("read timeout") == "post_wire_unknown_outcome")
    ck(wire_phase("") == "unknown")
    return ok, tot

if __name__ == "__main__":
    import sys
    if "--selftest" in sys.argv:
        a, b = selftest(); print("[SELFTEST] %d/%d" % (a, b)); sys.exit(0 if a == b else 1)
    if "--classify" in sys.argv:
        print(json.dumps(classify_error(sys.argv[2] if len(sys.argv) > 2 else None,
                                        sys.argv[3] if len(sys.argv) > 3 else ""), ensure_ascii=False)); sys.exit(0)
    print("[USAGE] --selftest | --classify <code> [stderr]")
