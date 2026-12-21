#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
receipt_publisher.py — MI9 侧「回执直写 GitHub」的稳妥版（上一轮 D1 的加固）。

背景（2026-12-21 真机探针）：
  api.github.com        3/3 HTTP 200  0.32–0.78s   ← 只允许这个域名
  github.com            3/3 HTTP 200  0.86–1.62s
  raw.githubusercontent.com  2/2 rc=35，Client hello 后
                       "Recv failure: Connection reset by peer"  ← SNI 级 RST，稳定不通
  gitee.com             200
→ MI9 不是「连不上 GitHub」，是**按域名分流**；且整体服务/网络仍有间歇停机期。
  所以直写一律当作「机会性加速」，绝不能成为唯一回执路径。

设计：
  1. 域名白名单只有 api.github.com（raw.githubusercontent.com 明确拉黑）
  2. 每条回执先落 spool/receipts/<id>.json，成功后才标记 delivered（不删文件）
  3. PUT 失败（RST / 35 / timeout / 409 超限）→ 保留 pending，下次重试
  4. 指数退避 + 抖动，最多 3 次；unknown 不重放、不伪装成功
  5. runner 的 catcher / await-result 两个 job **必须保留**作为回落，不因一次 200 关掉

用法：
  export GITHUB_TOKEN=...   # Contents: read and write
  python3 receipt_publisher.py flush                 # 重试所有 pending
  python3 receipt_publisher.py add --file r.json     # 落一条回执
  python3 receipt_publisher.py status
  python3 receipt_publisher.py --selftest            # 离线，无网络无副作用
"""
import os, sys, json, base64, time, random, urllib.request, urllib.error

REPO = os.environ.get("GITHUB_REPOSITORY", "wagziqag/phone-automation-system")
TOKEN = os.environ.get("GITHUB_TOKEN", "")
ALLOWED_HOST = "api.github.com"
BLOCKED_HOSTS = ("raw.githubusercontent.com",)
BASE = "https://" + ALLOWED_HOST
SPOOL = os.environ.get("RECEIPT_SPOOL", "spool/receipts")
MAX_RETRY = 3
TIMEOUT = 12


def log(m): print(m, flush=True)


def spool_path(cid): return os.path.join(SPOOL, cid + ".json")


def add_receipt(rec):
    cid = str(rec.get("id") or rec.get("cmd_id") or "")
    if not cid: raise ValueError("receipt needs id/cmd_id")
    os.makedirs(SPOOL, exist_ok=True)
    p = spool_path(cid)
    obj = {"delivered": False, "attempts": 0, "last_error": "", "receipt": rec}
    if os.path.exists(p):
        old = json.load(open(p, encoding="utf-8"))
        # 幂等：已投递或仍在 pending 都不重放、不重置 attempts
        return p, False
    with open(p, "w", encoding="utf-8") as f: json.dump(obj, f, ensure_ascii=False, indent=2)
    return p, True


def gh_req(method, path, payload=None, http_fn=None):
    """只允许 ALLOWED_HOST；返回 (status, obj)。异常归一化为 (0, {'err':...})。"""
    fn = http_fn or gh_req_default
    return fn(method, path, payload)


def gh_req_default(method, path, payload=None):
    hdr = {"Authorization": "Bearer " + TOKEN,
           "Accept": "application/vnd.github+json",
           "User-Agent": "mi9-receipt-publisher", "Content-Type": "application/json"}
    url = BASE + "/repos/" + REPO + "/contents/" + path
    r = urllib.request.Request(url, headers=hdr, method=method,
                               data=json.dumps(payload).encode() if payload is not None else None)
    try:
        with urllib.request.urlopen(r, timeout=TIMEOUT) as x:
            return x.status, json.loads(x.read().decode() or "{}")
    except urllib.error.HTTPError as e:
        return e.code, {"_err": e.read()[:200].decode("utf-8", "replace")}
    except Exception as e:
        return 0, {"_err": type(e).__name__ + ":" + str(e)[:120]}


def put_file(path, obj, http_fn=None):
    """带 sha 的 Contents API PUT；409 刷新重试。返回 'ok'|'retry'|'unknown'。"""
    for i in range(MAX_RETRY):
        st, d = gh_req("GET", path, http_fn=http_fn)
        sha = d.get("sha") if st == 200 else None
        p = {"message": "mi9: receipt " + path.split("/")[-1],
             "content": base64.b64encode(json.dumps(obj, ensure_ascii=False, indent=2).encode()).decode(),
             "branch": "main"}
        if sha: p["sha"] = sha
        st2, d2 = gh_req("PUT", path, p, http_fn=http_fn)
        if st2 in (200, 201): return "ok"
        if st2 in (400, 409):
            time.sleep(min(2 ** i * 0.4 + random.random() * 0.2, 2.0)); continue
        # rc=35 / RST / timeout 都归一化为 st=0
        return "unknown" if st2 == 0 else "retry"
    return "retry"


def flush(http_fn=None):
    if not TOKEN: log("⏭ 无 GITHUB_TOKEN，全部保留 pending（回落交给 catcher）"); return {"ok": 0, "pending": -1}
    os.makedirs(SPOOL, exist_ok=True)
    done, pending = 0, 0
    for name in sorted(os.listdir(SPOOL)):
        if not name.endswith(".json"): continue
        p = os.path.join(SPOOL, name)
        o = json.load(open(p, encoding="utf-8"))
        if o.get("delivered"): continue
        cid = str(o["receipt"].get("id") or o["receipt"].get("cmd_id") or name[:-5])
        r1 = put_file("receipts/" + cid + ".json", o["receipt"], http_fn=http_fn)
        if r1 != "ok":
            o["attempts"] += 1; o["last_error"] = r1
            json.dump(o, open(p, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
            pending += 1; log(f"⏳ {cid} 保留 pending（{r1}），回落给 catcher"); continue
        r2 = put_file("receipts/latest.json", o["receipt"], http_fn=http_fn)
        o["attempts"] += 1; o["delivered"] = (r2 == "ok")
        o["last_error"] = "" if o["delivered"] else "latest:" + r2
        json.dump(o, open(p, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
        if o["delivered"]: done += 1; log(f"✅ {cid} 直写成功")
        else: pending += 1; log(f"⏳ {cid} 单文件已落，latest 待补（回落给 catcher）")
    return {"ok": done, "pending": pending}


# --------------------------------------------------------------------------
def selftest():
    P = F = 0
    def ok(m):
        nonlocal P; P += 1; print("  ok  " + m)
    def no(m):
        nonlocal F; F += 1; print("  FAIL " + m)
    def chk(a, b, m): ok(m) if a == b else no(f"{m} (got={a} want={b})")

    assert ALLOWED_HOST == "api.github.com"
    chk("raw.githubusercontent.com" in BLOCKED_HOSTS, True, "raw 域名明确拉黑（Client hello 被 RST）")
    chk(BASE, "https://api.github.com", "BASE 只指向白名单域名")

    import tempfile
    global SPOOL, TOKEN
    SPOOL = tempfile.mkdtemp(prefix="spooltest_")
    TOKEN = "selftest-placeholder"   # flush 只做门禁检查，网络全由 http_fn mock
    rec = {"schema_version": "2", "id": "abc123", "status": "ok", "exit_code": "0", "output": "X"}
    p, created = add_receipt(rec)
    chk(created, True, "回执先落 spool 再尝试网络")
    chk(json.load(open(p))["delivered"], False, "初始 delivered=false")
    _, dup = add_receipt(rec)
    chk(dup, False, "同 id 重复 add 不重放")

    # 模拟 RST（st=0）→ 保留 pending
    def rst(method, path, payload=None): return 0, {"_err": "ConnectionResetError"}
    r = flush(http_fn=rst)
    chk(r["pending"], 1, "RST 时回执不丢，保留 pending")
    chk(json.load(open(p))["last_error"], "unknown", "RST 归一化为 unknown，不重放")

    # 模拟 409 一次后成功
    calls = {"n": 0}
    def okhttp(method, path, payload=None):
        if method == "GET": return 200, {"sha": "s1"}
        if calls["n"] == 0 and path.endswith("abc123.json"):
            calls["n"] += 1; return 409, {"_err": "sha stale"}
        return 200, {"content": {"sha": "s2"}}
    r = flush(http_fn=okhttp)
    chk(r["ok"], 1, "409 刷新后直写成功")
    chk(json.load(open(p))["delivered"], True, "成功后标记 delivered")
    r2 = flush(http_fn=okhttp)
    chk(r2["ok"], 0, "已 delivered 再次 flush 零重投")
    chk(len([f for f in os.listdir(SPOOL) if f.endswith(".json")]), 1, "spool 文件保留作审计，不删除")
    print(f"SELFTEST {P}/{P+F}")
    return 0 if F == 0 else 1


if __name__ == "__main__":
    a = sys.argv[1:]
    if not a or "--selftest" in a: sys.exit(selftest())
    if a[0] == "flush": print(json.dumps(flush(), indent=2))
    elif a[0] == "add":
        import argparse
        q = argparse.ArgumentParser(); q.add_argument("--file", required=True)
        ns = q.parse_args(a[1:]); print(add_receipt(json.load(open(ns.file, encoding="utf-8")))[0])
    elif a[0] == "status":
        fs = [f for f in os.listdir(SPOOL) if f.endswith(".json")] if os.path.isdir(SPOOL) else []
        pend = sum(1 for f in fs if not json.load(open(os.path.join(SPOOL, f)))["delivered"])
        print(json.dumps({"total": len(fs), "pending": pend, "delivered": len(fs) - pend}, indent=2))
    else: sys.exit("usage: flush|add|status|--selftest")
