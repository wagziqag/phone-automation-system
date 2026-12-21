#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
relay_catcher_batch.py — 批量链路的即时回执捕获层（单条完全兼容）。

相对 scripts/relay_catcher.py 的唯一增量：
  env CATCH_IDS = "id1,id2,id3"（逗号列表）
  一次采样 GET Gitee result_queue.json，对列表里每个未命中 id 分别匹配，
  命中一条就立刻固化 receipts/<id>.json + diagnostics/raw/<id>.json。
  CATCH_IDS 为空时退化为 [RELAY_ID]，行为与旧 catcher 一字不差。

不碰：4.py / MI9 / Gitee 队列条目（三字段铁律）/ Gitee result_queue（只读）
     / 现有 secrets 与权限 / catcher 260s 与 await-result 180s 两个兜底通道

env: GITEE_TOKEN, GITEE_USER, RELAY_ID, CATCH_IDS, GITHUB_TOKEN,
     GITHUB_REPOSITORY, CATCH_WAIT_SECONDS(260), CATCH_POLL_SECONDS(2)
"""
import os, sys, json, base64, time, urllib.request, urllib.error
from relay_contract import (normalize_receipt, verify_receipt, SCHEMA_VERSION,
                            STATUS_SCHEMA_ERROR)

REPO_G = "phone-automation-system"
RESULT = "result_queue.json"


def log(m): print(f"[catcher-batch] {m}", flush=True)


class Ctx:
    def __init__(self):
        self.owner = os.environ.get("GITEE_USER", "wagziqag")
        self.token = os.environ.get("GITEE_TOKEN", "")
        self.gh_repo = os.environ.get("GITHUB_REPOSITORY", "wagziqag/phone-automation-system")
        self.gh_token = os.environ.get("GITHUB_TOKEN", "")
        self.wait = float(os.environ.get("CATCH_WAIT_SECONDS", "260"))
        self.step = float(os.environ.get("CATCH_POLL_SECONDS", "2"))
        ids = [x.strip() for x in os.environ.get("CATCH_IDS", "").split(",") if x.strip()]
        single = os.environ.get("RELAY_ID", "").strip()
        self.targets = ids or ([single] if single else [])
        self.gitee_api = f"https://gitee.com/api/v5/repos/{self.owner}/{REPO_G}/contents"
        self.gh_api = f"https://api.github.com/repos/{self.gh_repo}"


def items_of(obj):
    if isinstance(obj, list): return obj
    if isinstance(obj, dict):
        for k in ("results", "items", "queue", "commands"):
            if isinstance(obj.get(k), list): return obj[k]
        for v in obj.values():
            if isinstance(v, list): return v
    return []


def gitee_get(c):
    u = f"{c.gitee_api}/{RESULT}?access_token={c.token}"
    try:
        with urllib.request.urlopen(
                urllib.request.Request(u, headers={"User-Agent": "relay-catcher-batch/1.0"}),
                timeout=15) as r:
            d = json.loads(r.read().decode() or "{}")
        return json.loads(base64.b64decode(d["content"]).decode("utf-8", "replace"))
    except urllib.error.HTTPError as e:
        if e.code not in (404, 304): log(f"GET → HTTP {e.code}")
        return None
    except Exception as e:
        log(f"GET → {str(e)[:120]}")
        return None


def match_for(its, tid):
    hit = [x for x in its if isinstance(x, dict) and
           (x.get("cmd_id") == tid or x.get("id") == tid or x.get("attempt_id") == tid)]
    return hit[-1] if hit else None


def normalize(raw, tid):
    rec = normalize_receipt(raw)
    rec["source"] = "gitee:result_queue.json (caught live, batch) → github:receipts"
    rec["schema_version"] = SCHEMA_VERSION
    if raw.get("sig") and not verify_receipt(raw):
        rec["status"] = STATUS_SCHEMA_ERROR
        rec["reason"] = "receipt_signature_invalid"
    if not rec.get("id"): rec["id"] = tid
    return rec


def gh_req(c, method, path, payload=None):
    data = json.dumps(payload).encode() if payload is not None else None
    r = urllib.request.Request(c.gh_api + path, data=data, method=method,
        headers={"Authorization": "Bearer " + c.gh_token,
                 "Accept": "application/vnd.github+json",
                 "Content-Type": "application/json",
                 "User-Agent": "relay-catcher-batch/1.0"})
    try:
        with urllib.request.urlopen(r, timeout=25) as x:
            return x.status, json.loads(x.read().decode() or "{}")
    except urllib.error.HTTPError as e:
        try: b = json.loads(e.read().decode() or "{}")
        except Exception: b = {}
        return e.code, b


def gh_put(c, path, obj):
    content = base64.b64encode(json.dumps(obj, ensure_ascii=False, indent=2).encode()).decode()
    for i in range(4):
        st, d = gh_req(c, "GET", f"/contents/{path}")
        p = {"content": content, "message": f"catcher-batch: {str(obj.get('id',''))[:12]}"}
        if st == 200 and d.get("sha"): p["sha"] = d["sha"]
        st, d = gh_req(c, "PUT", f"/contents/{path}", p)
        if st in (200, 201): return True
        if st in (400, 409): time.sleep(1.2 * (i + 1)); continue
        log(f"❌ PUT {path} → {st}: {str(d)[:200]}"); return False
    return False


def solidify(c, tid, raw):
    rec = normalize(raw, tid)
    ok1 = gh_put(c, f"receipts/{tid}.json", rec)
    ok_raw = gh_put(c, f"diagnostics/raw/{tid}.json", {
        "ts": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "schema_version": SCHEMA_VERSION, "cmd_id": tid,
        "source": "gitee:result_queue.json (raw, unnormalized)",
        "note": "4.py v48.1 原版回执原始字段；批量 catcher 固化",
        "fields": raw,
    })
    log(f"  固化 {tid}: 单文件={ok1} raw={ok_raw} status={rec.get('status')} rc={rec.get('exit_code')}")
    return rec, ok1 and ok_raw


def emit_outputs(c, all_caught, last_rec=None, samples=0, elapsed=0, caught_ids=(), pending=()):
    gout = os.environ.get("GITHUB_OUTPUT", "")
    if gout:
        with open(gout, "a", encoding="utf-8") as f:
            f.write(f"caught={'true' if all_caught else 'false'}\n")
            f.write(f"caught_count={len(caught_ids)}\n")
            if last_rec:
                f.write(f"status={last_rec.get('status','')}\n")
                f.write(f"exit_code={last_rec.get('exit_code','')}\n")
    s = os.environ.get("GITHUB_STEP_SUMMARY", "")
    if s:
        with open(s, "a", encoding="utf-8") as f:
            f.write(f"### 🎯 批量即时捕获\n- ids: `{','.join(c.targets)}`\n"
                    f"- 命中 {len(caught_ids)}/{len(c.targets)}: `{','.join(caught_ids) or '(none)'}`\n"
                    f"- 采样 {samples} 次 / {elapsed:.0f}s / 间隔 {c.step}s\n")
            if pending: f.write(f"- 未命中（交 await-result 兜底首条）: `{','.join(pending)}`\n")


def write_diag(c, samples, elapsed, caught_ids, pending, last_rec, last_count, raw_ok):
    d = {
        "ts": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "target_id": c.targets[0] if c.targets else "",
        "targets": c.targets, "caught_ids": caught_ids, "pending_ids": pending,
        "schema_version": "2", "mode": "github-side-catcher-batch (4.py untouched)",
        "poll_seconds": c.step, "wait_seconds": c.wait,
        "samples": samples, "elapsed_s": round(elapsed, 1),
        "caught": not pending, "last_result_count": last_count,
        "status": last_rec.get("status") if last_rec else None,
        "reason": last_rec.get("reason") if last_rec else "catch_window_elapsed",
        "raw_written": raw_ok,
    }
    gh_put(c, "diagnostics/catcher.json", d)


def main():
    c = Ctx()
    if not c.token or not c.gh_token or not c.targets:
        log("⏭ 缺 GITEE_TOKEN / GITHUB_TOKEN / ids → skip"); emit_outputs(c, False); return 0
    log(f"启动批量即时捕获 {len(c.targets)} 个 id: {','.join(c.targets)} | {c.wait}s / {c.step}s")
    deadline = time.time() + c.wait
    t0 = time.time(); samples = 0; last_count = 0
    caught = {}; raw_ok = True
    while time.time() < deadline:
        samples += 1
        its = items_of(gitee_get(c))
        last_count = len(its)
        pending = [t for t in c.targets if t not in caught]
        for tid in pending:
            raw = match_for(its, tid)
            if raw is not None:
                rec, ok = solidify(c, tid, raw)
                caught[tid] = rec
                raw_ok = raw_ok and ok
        if not [t for t in c.targets if t not in caught]:
            # 全部命中：latest.json 写最后一条命中的回执
            last = caught[c.targets[-1]]
            gh_put(c, "receipts/latest.json", last)
            elapsed = time.time() - t0
            log(f"✅ 全部 {len(caught)} 条命中，用时 {elapsed:.0f}s / 采样 {samples} 次")
            emit_outputs(c, True, last, samples, elapsed, list(caught), [])
            write_diag(c, samples, elapsed, list(caught), [], last, last_count, raw_ok)
            return 0
        if samples % 15 == 0:
            log(f"已采样 {samples} 次 / {time.time()-t0:.0f}s，命中 {len(caught)}/{len(c.targets)}，云端回执 {last_count} 条")
        time.sleep(c.step)
    elapsed = time.time() - t0
    pending = [t for t in c.targets if t not in caught]
    if caught: gh_put(c, "receipts/latest.json", caught[list(caught)[-1]])
    log(f"⏳ 窗口 {c.wait}s 结束，命中 {len(caught)}/{len(c.targets)}，未命中 {pending}（不判 fail）")
    emit_outputs(c, False, None, samples, elapsed, list(caught), pending)
    write_diag(c, samples, elapsed, list(caught), pending, None, last_count, raw_ok)
    return 0


if __name__ == "__main__":
    sys.exit(main())
