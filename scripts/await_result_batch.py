#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
await_result_batch.py — 批量链路启用后暴露的缺口修补：await-result job 原本
只兜底首条 id（RELAY_ID），catcher 260s 窗口没命中时，第 2..N 条即使被 MI9
执行也永远没有回执。

行为：
  env RESULT_IDS = "id1,id2,id3"（逗号）；为空时退化为 [RELAY_ID]，
  单条链路行为完全兼容（仍写 GITHUB_OUTPUT 供 publish_receipt 使用）。
  每 5s 只读 Gitee result_queue.json（+ 单文件回执回落），
  命中一条就立刻固化 GitHub receipts/<id>.json + diagnostics/raw/<id>.json，
  此后不受 Gitee 云端 10 条裁剪影响。
  首条命中同时写 GITHUB_OUTPUT，让现有 Publish receipt step 保持兼容。

不碰：4.py / MI9 / Gitee 三字段队列 / Gitee result_queue（只读）/
      catcher 260s 与 await 180s 两个窗口 / 现有 secrets 与权限
退出码：0（命中或超时都不判 fail）
"""
import os, sys, json, base64, time, urllib.request, urllib.error
from relay_contract import (normalize_receipt, verify_receipt, SCHEMA_VERSION,
                            STATUS_SCHEMA_ERROR)

REPO_G = "phone-automation-system"
RESULT = "result_queue.json"


def log(m): print(f"[await-batch] {m}", flush=True)


class Ctx:
    def __init__(self):
        self.owner = os.environ.get("GITEE_USER", "wagziqag")
        self.token = os.environ.get("GITEE_TOKEN", "")
        self.gh_repo = os.environ.get("GITHUB_REPOSITORY", "wagziqag/phone-automation-system")
        self.gh_token = os.environ.get("GITHUB_TOKEN", "")
        self.wait = float(os.environ.get("RESULT_WAIT_SECONDS", "180"))
        self.step = float(os.environ.get("RESULT_POLL_SECONDS", "5"))
        ids = [x.strip() for x in os.environ.get("RESULT_IDS", "").split(",") if x.strip()]
        single = os.environ.get("RELAY_ID", "").strip()
        self.targets = ids or ([single] if single else [])
        self.gitee_api = f"https://gitee.com/api/v5/repos/{self.owner}/{REPO_G}/contents"
        self.gh_api = f"https://api.github.com/repos/{self.gh_repo}"


def gitee_get(c, path):
    u = f"{c.gitee_api}/{path}?access_token={c.token}"
    try:
        with urllib.request.urlopen(
                urllib.request.Request(u, headers={"User-Agent": "await-batch/1.0"}),
                timeout=20) as r:
            d = json.loads(r.read().decode() or "{}")
        return json.loads(base64.b64decode(d["content"]).decode("utf-8", "replace"))
    except urllib.error.HTTPError as e:
        if e.code != 404: log(f"GET {path} → HTTP {e.code}")
        return None
    except Exception as e:
        log(f"GET {path} → {str(e)[:120]}")
        return None


def items_of(obj):
    if isinstance(obj, list): return obj
    if isinstance(obj, dict):
        for k in ("results", "items", "queue", "commands"):
            if isinstance(obj.get(k), list): return obj[k]
        for v in obj.values():
            if isinstance(v, list): return v
    return []


def match(its, tid):
    hit = [x for x in its if isinstance(x, dict) and
           (x.get("cmd_id") == tid or x.get("id") == tid or x.get("attempt_id") == tid)]
    return hit[-1] if hit else None


def gh_req(c, method, path, payload=None):
    data = json.dumps(payload).encode() if payload is not None else None
    r = urllib.request.Request(c.gh_api + path, data=data, method=method,
        headers={"Authorization": "Bearer " + c.gh_token,
                 "Accept": "application/vnd.github+json",
                 "Content-Type": "application/json",
                 "User-Agent": "await-batch/1.0"})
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
        p = {"content": content, "message": f"await-batch: {str(obj.get('id',''))[:12]}"}
        if st == 200 and d.get("sha"): p["sha"] = d["sha"]
        st, d = gh_req(c, "PUT", f"/contents/{path}", p)
        if st in (200, 201): return True
        if st in (400, 409): time.sleep(1.2 * (i + 1)); continue
        log(f"❌ PUT {path} → {st}: {str(d)[:200]}"); return False
    return False


def emit_outputs(c, rec):
    """首条命中：写旧 publish_receipt step 需要的 GITHUB_OUTPUT，保持兼容。"""
    gout = os.environ.get("GITHUB_OUTPUT", "")
    if gout and rec:
        out = str(rec.get("output", "") or "")
        with open(gout, "a", encoding="utf-8") as f:
            f.write(f"exit_code={rec.get('exit_code','')}\n"
                    f"output_b64={base64.b64encode(out.encode('utf-8','replace')).decode()}\n"
                    f"status={rec.get('status','')}\n"
                    f"reason={rec.get('reason','')}\n"
                    f"schema_version={rec.get('schema_version', SCHEMA_VERSION)}\n")


def solidify(c, tid, raw):
    rec = normalize_receipt(raw)
    rec["source"] = "gitee:result_queue.json (await-batch) → github:receipts"
    rec["schema_version"] = SCHEMA_VERSION
    if raw.get("sig") and not verify_receipt(raw):
        rec["status"] = STATUS_SCHEMA_ERROR
        rec["reason"] = "receipt_signature_invalid"
    if not rec.get("id"): rec["id"] = tid
    ok1 = gh_put(c, f"receipts/{tid}.json", rec)
    ok_raw = gh_put(c, f"diagnostics/raw/{tid}.json", {
        "ts": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "schema_version": SCHEMA_VERSION, "cmd_id": tid,
        "source": "gitee:result_queue.json (raw, unnormalized)",
        "note": "4.py v48.1 原版回执原始字段；await-batch 兜底固化",
        "fields": raw,
    })
    gh_put(c, "receipts/latest.json", rec)
    log(f"  固化 {tid}: 单文件={ok1} raw={ok_raw} status={rec.get('status')} rc={rec.get('exit_code')}")
    return rec


def main():
    c = Ctx()
    if not c.token or not c.gh_token or not c.targets:
        log("⏭ 缺 GITEE_TOKEN / GITHUB_TOKEN / ids → skip"); return 0
    log(f"批量兜底 {len(c.targets)} 个 id: {','.join(c.targets)} | {c.wait}s / {c.step}s")
    deadline = time.time() + c.wait
    t0 = time.time(); samples = 0; caught = {}
    while time.time() < deadline:
        samples += 1
        pending = [t for t in c.targets if t not in caught]
        # 一次 GET 列表 + 逐 id 单文件回落
        its = items_of(gitee_get(c, RESULT))
        for tid in pending:
            raw = match(its, tid)
            if raw is None:
                one = gitee_get(c, f"receipts/{tid}.json")
                if isinstance(one, dict) and one.get("status") and "__error" not in one:
                    raw = one
            if raw is not None:
                caught[tid] = solidify(c, tid, raw)
                if tid == c.targets[0]: emit_outputs(c, caught[tid])
        if not [t for t in c.targets if t not in caught]:
            elapsed = time.time() - t0
            log(f"✅ 全部 {len(caught)} 条兜底命中，用时 {elapsed:.0f}s / 采样 {samples} 次")
            s = os.environ.get("GITHUB_STEP_SUMMARY", "")
            if s:
                with open(s, "a", encoding="utf-8") as f:
                    f.write(f"### ✅ await-batch 批量兜底\n- 命中 {len(caught)}/{len(c.targets)}\n"
                            f"- ids: `{','.join(caught)}`\n- 采样 {samples} 次 / {elapsed:.0f}s\n")
            return 0
        if samples % 6 == 0:
            log(f"已采样 {samples} 次 / {time.time()-t0:.0f}s，命中 {len(caught)}/{len(c.targets)}")
        time.sleep(c.step)
    elapsed = time.time() - t0
    pending = [t for t in c.targets if t not in caught]
    log(f"⏳ 等待 {c.wait}s 结束，命中 {len(caught)}/{len(c.targets)}，未命中 {pending}（不判 fail）")
    # 首条超时：保留旧链路的死信语义（GITHUB_OUTPUT 写 timeout，publish_receipt 落 dead_letter）
    if c.targets[0] in pending:
        emit_outputs(c, {"status": "timeout", "reason": "receipt_missing_or_trimmed",
                         "exit_code": "", "output": "", "schema_version": SCHEMA_VERSION})
    s = os.environ.get("GITHUB_STEP_SUMMARY", "")
    if s:
        with open(s, "a", encoding="utf-8") as f:
            f.write(f"### ⏳ await-batch 窗口结束\n- 命中 {len(caught)}/{len(c.targets)}\n"
                    f"- 未命中: `{','.join(pending) or '(none)'}`\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
