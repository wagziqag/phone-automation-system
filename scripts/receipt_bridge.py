#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
receipt_bridge.py — 落地顺序第 5 步的 MI9 侧实现：把 4.py 原版本地回执
桥接到 receipt_publisher.py 的 spool，由后者机会性直写 GitHub receipts/。

★ 不改 4.py、不写 Gitee、不内嵌任何密钥。
  GITHUB_TOKEN 只从 MI9 本地文件或环境变量读（由人在 ZeroTermux 终端放置），
  缺失时全部保留 pending，回落交给 GitHub 侧 catcher / await-batch。
  ★ 绝不能把 PAT 明文写进经 Gitee 队列的命令 —— 那会把凭据落进 Gitee 仓库文件。

用法：
  python3 receipt_bridge.py --selftest          # 离线，无副作用
  python3 receipt_bridge.py scan --dry-run       # 只找文件、只报数，不写 spool
  python3 receipt_bridge.py sync                 # 扫本地回执→spool→flush（有 token 才直写）
  python3 receipt_bridge.py status
"""
import os, sys, json, time, glob

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
try:
    import receipt_publisher as pub
except ImportError:
    pub = None

HOME = os.environ.get("HOME", "/data/data/com.termux/files/home")
BASE = os.path.join(HOME, "phone-automation-system")
NAMES = ("result_queue_local.json", "result_queue.json")
MAX_WALK_DEPTH = 4
STALE_DAYS = 7          # 超过 7 天未改动的本地快照视为陈旧，不参与直写
TOKEN_FILES = (os.path.join(BASE, ".gh_token"),
               os.path.join(HOME, ".config", "yuanbao_relay", "gh_token"))


def log(m): print(m, flush=True)


def find_files():
    """多候选 + 受限深度 walk，绝不扫 / 或 /sdcard 全盘。"""
    out = []
    for d in (BASE, os.path.join(BASE, "var"), os.path.join(BASE, "state"), HOME):
        for n in NAMES:
            p = os.path.join(d, n)
            if os.path.isfile(p):
                age = time.time() - os.path.getmtime(p)
                if age <= STALE_DAYS * 86400: out.append(p)
                else: log(f"[stale] {p} 已 {age/86400:.0f} 天未更新，跳过")
    # 兜底：只在 $HOME 下浅层找，排除大目录
    skip = {".cache", ".gradle", ".cargo", "node_modules", ".git"}
    for root, dirs, files in os.walk(HOME):
        depth = root[len(HOME):].count(os.sep)
        if depth >= MAX_WALK_DEPTH:
            dirs[:] = []; continue
        dirs[:] = [d for d in dirs if d not in skip]
        for n in NAMES:
            if n in files:
                p = os.path.join(root, n)
                if p not in out and time.time() - os.path.getmtime(p) <= STALE_DAYS * 86400:
                    out.append(p)
        if len(out) >= 8: break
    return out


def items_of(obj):
    if isinstance(obj, list): return obj
    if isinstance(obj, dict):
        for k in ("results", "items", "queue", "commands", "local_results"):
            if isinstance(obj.get(k), list): return obj[k]
        for v in obj.values():
            if isinstance(v, list): return v
    return []


def normalize(raw):
    """4.py 方言 → 元宝侧收据方言；强制 schema_version=2 消口径分裂。"""
    cid = str(raw.get("cmd_id") or raw.get("id") or raw.get("attempt_id") or "")
    if not cid: return None
    rc = raw.get("rc", raw.get("exit_code", ""))
    try: rc = int(rc)
    except Exception: rc = -1
    return {
        "schema_version": "2",
        "id": cid,
        "status": raw.get("status") or ("ok" if rc == 0 else "error"),
        "reason": raw.get("reason", "") or "",
        "exit_code": str(rc),
        "output": str(raw.get("stdout", raw.get("output", "")) or "")[:4000],
        "stderr": str(raw.get("stderr", "") or "")[:1000],
        "received_at": raw.get("timestamp") or time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "source": "mi9:4.py local result → receipt_bridge → github:receipts",
        "via": raw.get("via", "local-bridge"),
        "method": raw.get("method", "auto"),
    }


def collect():
    """返回 (归一化收据列表, 命中文件列表)；按 cmd_id 去重，最新优先。"""
    seen, recs, files = set(), [], []
    for p in find_files():
        try:
            obj = json.load(open(p, encoding="utf-8", errors="replace"))
        except Exception as e:
            log(f"[skip] {p}: {type(e).__name__}"); continue
        its = items_of(obj)
        hit = 0
        for x in its:
            if not isinstance(x, dict): continue
            r = normalize(x)
            if r and r["id"] not in seen:
                seen.add(r["id"]); recs.append(r); hit += 1
        files.append((p, len(its), hit))
    return recs, files


def token_present():
    """只判存在，绝不打印值。"""
    if os.environ.get("GITHUB_TOKEN"): return "env"
    for p in TOKEN_FILES:
        if os.path.isfile(p): return "file:" + p
    return ""


def load_token():
    """把本地凭据文件读进进程内存（只判存在，绝不打印值）。
    用途：人在 ZeroTermux 终端手工放 token，绕过 Gitee 队列明文。"""
    if os.environ.get("GITHUB_TOKEN"): return True
    for p in TOKEN_FILES:
        if os.path.isfile(p):
            try:
                v = open(p, encoding="utf-8").read().strip()
                if v:
                    os.environ["GITHUB_TOKEN"] = v
                    if pub is not None: pub.TOKEN = v
                    return True
            except Exception: pass
    return False


def on_github(cid):
    """直写前先查 GitHub 已有回执：catcher/await 已固化的绝不覆盖。"""
    if pub is None or not os.environ.get("GITHUB_TOKEN"): return False
    try:
        st, _ = pub.gh_req("GET", "receipts/" + cid + ".json")
        return st == 200
    except Exception:
        return False


def sync(dry_run=False):
    recs, files = collect()
    for p, n, hit in files: log(f"[file] {p} 条目={n} 可用={hit}")
    log(f"[collect] 归一化收据 {len(recs)} 条；凭据={token_present() or '未放置（保留 pending，回落 catcher）'}")
    if dry_run:
        log("[dry-run] 未写 spool、未联网"); return {"found": len(recs), "created": 0, "flush": None}
    if pub is None: log("[error] receipt_publisher.py 不在同目录"); return {"found": len(recs), "created": 0, "flush": None}
    load_token()
    created = 0; skipped = 0
    for r in recs:
        if on_github(r["id"]):
            skipped += 1; log(f"[exists] {r['id']} GitHub 已有回执，跳过不覆盖"); continue
        try:
            _, c = pub.add_receipt(r)
            created += 1 if c else 0
        except Exception as e:
            log(f"[skip] {r['id']}: {type(e).__name__}")
    flushed = pub.flush()
    log(f"[sync] spool 新增={created} 已存在跳过={skipped} "
        f"直写成功={flushed.get('ok')} pending={flushed.get('pending')}")
    return {"found": len(recs), "created": created, "skipped_existing": skipped, "flush": flushed}


# ---------------------------------------------------------------- selftest
def selftest():
    import tempfile
    P = F = 0
    def chk(a, b, m):
        nonlocal P, F
        if a == b: P += 1; print("  ok  " + m)
        else: F += 1; print(f"  FAIL {m} (got={a} want={b})")

    raw = {"cmd_id": "abc123456789", "rc": "0", "stdout": "HELLO", "stderr": "",
           "via": "relay", "method": "auto", "timestamp": "2026-12-21T00:00:00Z"}
    r = normalize(raw)
    chk(r["id"], "abc123456789", "cmd_id 映射为 id")
    chk(r["status"], "ok", "rc=0 → ok")
    chk(r["schema_version"], "2", "强制 schema_version=2（消口径分裂）")
    chk(r["output"], "HELLO", "stdout 映射为 output")
    chk(normalize({"rc": 0}) is None, True, "无 cmd_id 的条目被忽略")
    chk(normalize({"cmd_id": "x", "rc": "2"})["status"], "error", "rc≠0 → error")
    chk(items_of({"results": [1, 2]})[0], 1, "识别 results 容器")
    chk(items_of({"queue": [3]})[0], 3, "识别 queue 容器")
    chk(items_of({}) == [], True, "空对象不炸")

    # 落盘→采集→归一化 全链路，用临时 HOME
    global HOME, BASE
    old = (HOME, BASE)
    d = tempfile.mkdtemp(prefix="bridge_")
    HOME = d; BASE = os.path.join(d, "phone-automation-system")
    os.makedirs(BASE)
    json.dump({"results": [raw, {"cmd_id": "dup", "rc": "1", "stdout": "E"}]},
              open(os.path.join(BASE, "result_queue_local.json"), "w", encoding="utf-8"))
    recs, files = collect()
    chk(len(recs), 2, "从本地文件采到 2 条")
    chk(len(files), 1, "命中 1 个文件")
    chk(len({x["id"] for x in recs}), 2, "按 cmd_id 去重")
    # 同名同 id 多文件不重复
    json.dump({"results": [raw]}, open(os.path.join(d, "result_queue_local.json"), "w", encoding="utf-8"))
    recs2, _ = collect()
    chk(len(recs2), 2, "多文件同 cmd_id 仍只保留一份")
    # 陈旧快照必须被排除（真机 Oct 28 旧 result_queue.json 实测）
    stale = os.path.join(BASE, "result_queue.json")
    json.dump({"results": [{"cmd_id": "old1", "rc": 0, "stdout": "OLD"}]},
              open(stale, "w", encoding="utf-8"))
    os.utime(stale, (time.time() - 60 * 86400, time.time() - 60 * 86400))
    recs3, files3 = collect()
    chk(all("old1" != x["id"] for x in recs3), True, "60 天前的陈旧快照不参与采集")
    chk(any(x[0] == stale for x in files3), False, "陈旧文件不进入命中列表")
    HOME, BASE = old
    chk(len(token_present()) >= 0, True, "凭据探测不抛异常、不打印值")
    # 无凭据时 on_github 不联网、一律 False
    chk(on_github("whatever"), False, "无凭据时跳过 GitHub 存在性检查")
    print(f"SELFTEST {P}/{P+F}")
    return 0 if F == 0 else 1


if __name__ == "__main__":
    a = sys.argv[1:]
    if not a or "--selftest" in a: sys.exit(selftest())
    if a[0] == "scan": print(json.dumps({"files": [x[0] for x in collect()[1]]}, indent=2))
    elif a[0] == "sync":
        dry = "--dry-run" in a
        if "scan" in a: dry = True
        print(json.dumps(sync(dry), indent=2))
    elif a[0] == "status":
        print(json.dumps({"token": token_present(), "files": find_files(),
                          "publisher": pub is not None}, indent=2))
    else: sys.exit("usage: scan|sync [--dry-run]|status|--selftest")
