#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
4py_patch.py — MI9 / ZeroTermux 侧「补全」补丁模块（独立文件，不改动 4.py 本体）。

解决的问题（对应上一轮分析的 P0 缺口）：
  1. ack        : 除写 result_queue.json 外，额外写单文件回执 receipts/<cmd_id>.json
                  → 绕开云端只留 10 条被裁剪，await_result 优先读它
  2. TTL        : 消费前用 _ts 判断超期 → 回 expired，不执行、不留滞
  3. 死信正面化 : schema_error / dedup_skipped / expired 也写回执，不再静默滞留
  4. 签名       : 配 RELAY_HMAC_KEY 后回执自动签名，runner 侧验签

★ 不假设 4.py 的任何内部函数名。INSTALL.md 里给「三处粘贴点」，
  把下面三个函数调进去即可，4.py v38 其余逻辑原封不动。
"""
import os, json, base64, time, hmac, hashlib, urllib.request, urllib.error

OWNER = os.environ.get("GITEE_USER", "wagziqag")
REPO = "phone-automation-system"
API = f"https://gitee.com/api/v5/repos/{OWNER}/{REPO}/contents"
TOKEN = os.environ.get("GITEE_TOKEN", "")
SCHEMA_VERSION = "2"
QUEUE_ITEM_FIELDS = ("cmd_id", "command", "_ts")
TTL = int(os.environ.get("RELAY_TTL_SECONDS", "1800"))
HMAC_KEY = os.environ.get("RELAY_HMAC_KEY", "")


def _sign(obj):
    if not HMAC_KEY: return ""
    raw = json.dumps(obj, sort_keys=True, separators=(",", ":"),
                     ensure_ascii=False).encode()
    return hmac.new(HMAC_KEY.encode(), raw, hashlib.sha256).hexdigest()


def _req(method, path, payload=None):
    data = json.dumps(payload).encode() if payload is not None else None
    r = urllib.request.Request(f"{API}/{path}?access_token={TOKEN}", data=data,
        method=method, headers={"Content-Type": "application/json",
                                "User-Agent": "mi9-receipt-patch/2.0"})
    try:
        with urllib.request.urlopen(r, timeout=25) as x:
            return x.status, json.loads(x.read().decode() or "{}")
    except urllib.error.HTTPError as e:
        try: b = json.loads(e.read().decode() or "{}")
        except Exception: b = {}
        return e.code, b


def put_file(path, obj):
    """带 sha 的乐观锁 PUT，400/409 刷新重试。"""
    content = base64.b64encode(json.dumps(obj, ensure_ascii=False, indent=2).encode()).decode()
    for i in range(4):
        st, d = _req("GET", path)
        p = {"content": content, "message": f"mi9 receipt: {obj.get('id','')[:12]}"}
        if st == 200 and d.get("sha"): p["sha"] = d["sha"]
        st, d = _req("PUT", path, p)
        if st in (200, 201): return True
        if st in (400, 409): time.sleep(1.2 * (i + 1)); continue
        print(f"[patch] ❌ PUT {path} → {st}: {str(d)[:200]}"); return False
    return False


def make_receipt(cmd_id, *, rc="", stdout="", stderr="", status="ok", reason=""):
    o = {
        "schema_version": SCHEMA_VERSION,
        "id": str(cmd_id), "cmd_id": str(cmd_id),
        "status": status, "exit_code": str(rc),
        "output": str(stdout)[:4000],
        "output_b64": base64.b64encode(str(stdout).encode("utf-8", "replace")).decode(),
        "stderr": str(stderr)[:1000], "reason": reason,
        "received_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "source": "mi9:4.py → gitee:receipts/<id>.json → github:receipts",
    }
    s = _sign(o)
    if s: o["sig"] = s
    return o


# ── 粘贴点 1：消费前检查（放在 4.py 取到队列条目、准备执行之前）─────────
def check_item(item):
    """返回 (是否应执行, 状态, 原因)。不合法/超期一律写负回执，不再静默滞留。"""
    cid = str(item.get("cmd_id", "")) if isinstance(item, dict) else ""
    if not isinstance(item, dict):
        return False, "schema_error", "item_not_dict"
    missing = [f for f in QUEUE_ITEM_FIELDS if f not in item]
    if missing: return False, "schema_error", "missing:" + ",".join(missing)
    extra = [k for k in item if k not in QUEUE_ITEM_FIELDS]
    if extra: return False, "schema_error", "unexpected:" + ",".join(sorted(extra))
    try: ts = float(item.get("_ts", 0))
    except (TypeError, ValueError): return False, "expired", "bad_timestamp"
    if (time.time() - ts) > TTL:
        return False, "expired", f"age>{TTL}s"
    return True, "ok", ""


# ── 粘贴点 2：执行完成后（放在写 result_queue.json 的语句旁边）───────────
def emit(cmd_id, *, rc="", stdout="", stderr="", status=None, reason=""):
    """写单文件回执；status 缺省按 rc 推 ok / error。返回是否成功。"""
    st = status or ("ok" if str(rc) in ("0", "", "None") else "error")
    return put_file(f"receipts/{cmd_id}.json",
                    make_receipt(cmd_id, rc=rc, stdout=stdout, stderr=stderr,
                                 status=st, reason=reason))


# ── 粘贴点 3：不执行分支（check_item 返回 False 时调用）─────────────────
def emit_negative(cmd_id, status, reason):
    return emit(cmd_id, status=status, reason=reason,
                stdout="", stderr=reason, rc="")


if __name__ == "__main__":
    # 自测：只在本地构造对象，不联网（真机跑前先 python3 4py_patch.py 看输出）
    good = {"cmd_id": "abcdef123456", "command": "echo hi", "_ts": str(int(time.time()))}
    print("good   →", check_item(good))
    print("extra  →", check_item(dict(good, timeout=30)))
    print("old    →", check_item(dict(good, _ts=str(int(time.time()) - 99999))))
    print("receipt→", json.dumps(make_receipt("abcdef123456", rc="0",
                                              stdout="hi\n"), ensure_ascii=False, indent=2)[:600])
