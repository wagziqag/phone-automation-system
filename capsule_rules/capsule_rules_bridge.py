#!/usr/bin/env python3
# capsule_rules_bridge.py —— 规则层接到现有组件的只读桥（不改 receipt_publisher / mic_upstream_bridge / kws_server）
# 设计：影子跑。原回执文件一字不动，只在 spool/enriched/ 产出带根因子类的副本，供诊断与灰度对照。
import json, os, sys, time, hashlib
import capsule_rules as R

HOME = os.path.expanduser("~")
OUT = os.path.join(HOME, "spool", "enriched")
AUDIT = os.path.join(HOME, "rules_bridge_audit.jsonl")

def _audit(row):
    os.makedirs(os.path.dirname(AUDIT), exist_ok=True)
    with open(AUDIT, "a", encoding="utf-8") as f:
        f.write(json.dumps(row, ensure_ascii=False) + "\n")

def enrich_receipt(rec):
    """给一条回执追加根因/可重试性；不丢任何原字段（对应 raw 回执保留全文的纪律）。"""
    code = rec.get("exit_code") if rec.get("exit_code") not in (0, "0", None) else None
    stderr = (rec.get("stderr") or "")[:400]
    status = rec.get("status") or ""
    cause, cat = R.classify_error(code, stderr)
    if status in ("timeout", "expired"):
        cause, cat = "network", R.ERR["network"]
    out = dict(rec)
    out["root_cause"] = cause
    out["retryable"] = bool(cat.get("retry"))
    out["retry_action"] = cat.get("action")
    out["wire_phase"] = R.wire_phase(stderr)
    out["schema_version"] = 2          # 对外恒 2，绝不升版本
    return out

def spool_pass(spool_dir, limit=10):
    os.makedirs(OUT, exist_ok=True)
    files = sorted([p for p in os.listdir(spool_dir) if p.endswith(".json")], reverse=True)[:R.LR["receipt_max"]]
    n = 0
    for fn in files:
        src = os.path.join(spool_dir, fn)
        dst = os.path.join(OUT, fn)
        try:
            d = json.load(open(src, encoding="utf-8"))
            if isinstance(d, list): d = {"items": d}
            e = enrich_receipt(d)
            json.dump(e, open(dst, "w", encoding="utf-8"), ensure_ascii=False)
            n += 1
        except Exception as ex:
            _audit({"ts": int(time.time()), "op": "spool_pass", "file": fn, "result": "schema_error", "why": str(ex)[:120]})
    _audit({"ts": int(time.time()), "op": "spool_pass", "scanned": len(files), "enriched": n, "result": "ok"})
    return n

def mic_gate(rms, peak):
    q = R.quality_gate(rms, peak)
    _audit({"ts": int(time.time()), "op": "mic_gate", "rms": rms, "peak": peak, "anomalies": q["anomalies"]})
    return q

def status():
    h = hashlib.sha256(open(R.RULES, "rb").read()).hexdigest()[:12]
    return {"rules_cfg_hash": h, "selftest": R.selftest(), "receipt_max": R.LR["receipt_max"],
            "components": ["receipt_publisher.py", "mic_upstream_bridge.py", "kws_server.py", "start-gateways.sh"],
            "mode": "shadow_only_no_constant_process"}

def selftest():
    a, b = R.selftest(); o = 0; t = 0
    def ck(c):
        nonlocal o, t
        t += 1; o += 1 if c else 0
    r = enrich_receipt({"cmd_id": "a" * 12, "status": "ok", "exit_code": 0, "output": "X"})
    ck(r["retryable"] is False and r["schema_version"] == 2 and r["output"] == "X")
    ck(enrich_receipt({"status": "timeout"})["root_cause"] == "network")
    ck(enrich_receipt({"status": "error", "stderr": "429"})["root_cause"] == "ratelimit")
    ck(enrich_receipt({"status": "error", "stderr": "11210"})["root_cause"] == "license")
    ck(enrich_receipt({"status": "error", "stderr": "no_such"})["root_cause"] == "unknown")
    ck(enrich_receipt({"status": "error", "stderr": "no_such"})["retryable"] is False)
    ck(mic_gate(4, 82)["anomalies"] == ["volume_too_low"])
    ck(enrich_receipt({"status": "error", "stderr": "Connection refused"})["wire_phase"] == "pre_wire")
    ck(enrich_receipt({"status": "error", "stderr": "Connection reset by peer"})["wire_phase"] == "post_wire_unknown_outcome")
    ck(len(status()["components"]) == 4)
    return a + o, b + t

if __name__ == "__main__":
    if "--selftest" in sys.argv:
        a, b = selftest(); print("[BRIDGE_SELFTEST] %d/%d" % (a, b)); sys.exit(0 if a == b else 1)
    if "--status" in sys.argv:
        print(json.dumps(status(), ensure_ascii=False)); sys.exit(0)
    if "--mic-gate" in sys.argv:
        print(json.dumps(mic_gate(float(sys.argv[2]), float(sys.argv[3])), ensure_ascii=False)); sys.exit(0)
    if "--spool" in sys.argv:
        d = sys.argv[2] if len(sys.argv) > 2 else os.path.join(HOME, "spool", "receipts")
        print("[SPOOL_PASS] enriched=%d" % spool_pass(d) if os.path.isdir(d) else "[SKIP] spool dir missing"); sys.exit(0)
    print("[USAGE] --selftest | --status | --mic-gate <rms> <peak> | --spool [dir]")
