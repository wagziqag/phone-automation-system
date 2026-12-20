#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
relay_catcher.py — 不修改 4.py 的兼容层：GitHub runner 侧「即时回执捕获」。

问题（4.py v48.1 原版行为，实测确认）:
  append_result → 本地 result_queue_local.json(留 20 条)
      → _backup_worker_loop 合并到 Gitee result_queue.json 并裁到 10 条
  没有任何单文件回执、没有 ack-before-delete。
  云端 10 条 + 本地 20 条 ≈ 20 条命令的窗口（实测 15-25s/条 ≈ 5-8 分钟）。
  旧架构里 await-result 是**另一个 job**，relay 完成后才启动（实测差 34s），
  且 5s 轮询；窗口边界上目标回执已被后续命令挤掉 → timeout 死信。

兼容做法（全在 GitHub 侧，MI9 一个字节不动）:
  relay job 把命令追加进 Gitee 队列后，**同一个 job 内立即**以 2s 间隔
  高频只读 GET Gitee result_queue.json；目标 cmd_id 一出现就归一化并
  固化到 GitHub receipts/<id>.json + receipts/latest.json。
  此后 GitHub 文件不再受 Gitee 裁剪影响，元宝 latest/wait 直接读。

不碰的东西:
  - 4.py / MI9 / ZeroTermux
  - Gitee cmd_queue.json 条目（三字段铁律）
  - Gitee result_queue.json（全程只读）
  - 现有 secrets 与权限（github.token 已有 contents: write）

env: GITEE_TOKEN, GITEE_USER, RELAY_ID, GITHUB_TOKEN, GITHUB_REPOSITORY,
     CATCH_WAIT_SECONDS(默认 260), CATCH_POLL_SECONDS(默认 2)
退出码: 0 = 命中或超时都不判 fail（超时交给 await-result job 兜底）
"""
import os, sys, json, base64, time, urllib.request, urllib.error
from relay_contract import (normalize_receipt, verify_receipt, SCHEMA_VERSION,
                            STATUS_SCHEMA_ERROR)

OWNER = os.environ.get("GITEE_USER", "wagziqag")
REPO_G = "phone-automation-system"
GITEE_API = f"https://gitee.com/api/v5/repos/{OWNER}/{REPO_G}/contents"
RESULT = "result_queue.json"
TOKEN = os.environ.get("GITEE_TOKEN", "")
TARGET = os.environ.get("RELAY_ID", "")
WAIT = float(os.environ.get("CATCH_WAIT_SECONDS", "260"))
STEP = float(os.environ.get("CATCH_POLL_SECONDS", "2"))

GH_REPO = os.environ.get("GITHUB_REPOSITORY", "wagziqag/phone-automation-system")
GH_API = f"https://api.github.com/repos/{GH_REPO}"
GH_TOKEN = os.environ.get("GITHUB_TOKEN", "")


def log(m): print(f"[catcher] {m}", flush=True)


def gitee_get():
    """只读 GET Gitee result_queue.json，返回解析对象；任何异常返回 None。"""
    u = f"{GITEE_API}/{RESULT}?access_token={TOKEN}"
    try:
        with urllib.request.urlopen(
                urllib.request.Request(u, headers={"User-Agent": "relay-catcher/1.0"}),
                timeout=15) as r:
            d = json.loads(r.read().decode() or "{}")
        return json.loads(base64.b64decode(d["content"]).decode("utf-8", "replace"))
    except urllib.error.HTTPError as e:
        if e.code not in (404, 304):
            log(f"GET → HTTP {e.code}")
        return None
    except Exception as e:
        log(f"GET → {str(e)[:120]}")
        return None


def items_of(obj):
    if isinstance(obj, list): return obj
    if isinstance(obj, dict):
        for k in ("results", "items", "queue", "commands"):
            if isinstance(obj.get(k), list): return obj[k]
        for v in obj.values():
            if isinstance(v, list): return v
    return []


_LAST_RAW = None


def look():
    """一次采样：返回归一化收据或 None；命中时把原始条目留在 _LAST_RAW。"""
    its = items_of(gitee_get())
    hit = [x for x in its if isinstance(x, dict) and
           (x.get("cmd_id") == TARGET or x.get("id") == TARGET
            or x.get("attempt_id") == TARGET)]
    if not hit:
        return None, len(its)
    global _LAST_RAW
    raw = hit[-1]
    _LAST_RAW = raw
    rec = normalize_receipt(raw)          # 4.py 方言 rc/stdout → 元宝侧
    rec["source"] = "gitee:result_queue.json (caught live) → github:receipts"
    # 4.py 原版回执无 schema_version，normalize 默认给 "1"；
    # 但这条收据是 catcher 按 v2 契约固化的，统一标记 v2 避免诊断口径分裂
    rec["schema_version"] = SCHEMA_VERSION
    # 单文件回执若带 sig 才验签；4.py 原版不带 sig，verify 在无密钥时放行
    if raw.get("sig") and not verify_receipt(raw):
        rec["status"] = STATUS_SCHEMA_ERROR
        rec["reason"] = "receipt_signature_invalid"
    return rec, len(its)


def gh_req(method, path, payload=None):
    data = json.dumps(payload).encode() if payload is not None else None
    r = urllib.request.Request(GH_API + path, data=data, method=method,
        headers={"Authorization": "Bearer " + GH_TOKEN,
                 "Accept": "application/vnd.github+json",
                 "Content-Type": "application/json",
                 "User-Agent": "relay-catcher/1.0"})
    try:
        with urllib.request.urlopen(r, timeout=25) as x:
            return x.status, json.loads(x.read().decode() or "{}")
    except urllib.error.HTTPError as e:
        try: b = json.loads(e.read().decode() or "{}")
        except Exception: b = {}
        return e.code, b


def gh_put(path, obj):
    """带 sha 的 Contents API PUT，400/409 刷新重试（与 publish_receipt 同构）。"""
    content = base64.b64encode(json.dumps(obj, ensure_ascii=False, indent=2).encode()).decode()
    for i in range(4):
        st, d = gh_req("GET", f"/contents/{path}")
        p = {"content": content, "message": f"catcher: {obj.get('id','')[:12]}"}
        if st == 200 and d.get("sha"): p["sha"] = d["sha"]
        st, d = gh_req("PUT", f"/contents/{path}", p)
        if st in (200, 201): return True
        if st in (400, 409): time.sleep(1.2 * (i + 1)); continue
        log(f"❌ PUT {path} → {st}: {str(d)[:200]}"); return False
    return False


def emit_outputs(caught, rec=None, samples=0, elapsed=0):
    gout = os.environ.get("GITHUB_OUTPUT", "")
    if gout:
        with open(gout, "a", encoding="utf-8") as f:
            f.write(f"caught={'true' if caught else 'false'}\n")
            if rec:
                f.write(f"status={rec.get('status','')}\n")
                f.write(f"exit_code={rec.get('exit_code','')}\n")
    s = os.environ.get("GITHUB_STEP_SUMMARY", "")
    if s:
        with open(s, "a", encoding="utf-8") as f:
            if caught:
                f.write(f"### 🎯 即时捕获命中\n- id: `{TARGET}`\n"
                        f"- status: `{rec.get('status')}` rc: `{rec.get('exit_code')}`\n"
                        f"- 采样 {samples} 次 / {elapsed:.0f}s / 间隔 {STEP}s\n"
                        f"- 已固化 `receipts/{TARGET}.json` + `receipts/latest.json`\n"
                        f"- 此后不受 Gitee 10 条裁剪影响\n"
                        f"- output:\n```\n{str(rec.get('output',''))[:2000]}\n```\n")
            else:
                f.write(f"### ⏳ 捕获窗口未命中\n- id: `{TARGET}`\n"
                        f"- 采样 {samples} 次 / {WAIT}s → 交 `await-result` job 兜底\n")


def write_diag(samples, elapsed, caught, rec, first_seen, last_count, raw_written=False):
    """落一份只读诊断，便于以后调窗口，不触发 push 回环。"""
    d = {
        "ts": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "target_id": TARGET, "schema_version": "2",
        "mode": "github-side-catcher (4.py untouched)",
        "poll_seconds": STEP, "wait_seconds": WAIT,
        "samples": samples, "elapsed_s": round(elapsed, 1),
        "caught": caught, "last_result_count": last_count,
        "hit_at_sample": first_seen,
        "status": rec.get("status") if rec else None,
        "reason": rec.get("reason") if rec else "catch_window_elapsed",
        "raw_written": raw_written,
    }
    gh_put("diagnostics/catcher.json", d)


def main():
    global GH_TOKEN, GH_API, GH_REPO, TOKEN, TARGET, WAIT, STEP
    # runner env 注入时序可能晚于模块 import，统一在 main 内重读一次
    TOKEN = os.environ.get("GITEE_TOKEN", "") or TOKEN
    TARGET = os.environ.get("RELAY_ID", "") or TARGET
    WAIT = float(os.environ.get("CATCH_WAIT_SECONDS", WAIT))
    STEP = float(os.environ.get("CATCH_POLL_SECONDS", STEP))
    GH_TOKEN = os.environ.get("GITHUB_TOKEN", "") or GH_TOKEN
    GH_REPO = os.environ.get("GITHUB_REPOSITORY", GH_REPO)
    GH_API = f"https://api.github.com/repos/{GH_REPO}"
    OWNER = os.environ.get("GITEE_USER", "wagziqag")
    global GITEE_API
    GITEE_API = f"https://gitee.com/api/v5/repos/{OWNER}/{REPO_G}/contents"
    if not TOKEN or not TARGET or not GH_TOKEN:
        log("⏭ 缺 GITEE_TOKEN / RELAY_ID / GITHUB_TOKEN → skip"); 
        emit_outputs(False); return 0
    log(f"启动即时捕获 id={TARGET} | {WAIT}s / {STEP}s 轮询 | 4.py 未修改")
    deadline = time.time() + WAIT
    t0 = time.time()
    samples = 0
    first_seen = None
    last_count = 0
    while time.time() < deadline:
        samples += 1
        rec, n = look()
        last_count = n
        if rec:
            first_seen = samples
            elapsed = time.time() - t0
            log(f"✅ 第 {samples} 次采样命中 status={rec.get('status')} "
                f"rc={rec.get('exit_code')} 用时 {elapsed:.0f}s")
            ok1 = gh_put(f"receipts/{TARGET}.json", rec)
            ok2 = gh_put("receipts/latest.json", rec)
            # 缺口修复：normalize 只保留 10 个字段，MI9 原始 13+ 字段
            # (elapsed_ms / fence_seen / cmd_sha256 / cmd_head / via / method)
            # 过去全部丢失，排障只能靠猜。这里原样固化，不触发 push 回环。
            ok_raw = False
            if _LAST_RAW is not None:
                ok_raw = gh_put(f"diagnostics/raw/{TARGET}.json", {
                    "ts": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                    "schema_version": SCHEMA_VERSION,
                    "cmd_id": TARGET,
                    "source": "gitee:result_queue.json (raw, unnormalized)",
                    "note": "4.py v48.1 原版回执原始字段；与 receipts/ 归一化件对照排障",
                    "fields": _LAST_RAW,
                })
            log(f"固化到 GitHub: 单文件={ok1} latest={ok2} raw={ok_raw}")
            emit_outputs(True, rec, samples, elapsed)
            write_diag(samples, elapsed, True, rec, first_seen, n, ok_raw)
            return 0
        if samples % 15 == 0:
            log(f"已采样 {samples} 次 / {time.time()-t0:.0f}s，云端回执 {n} 条")
        time.sleep(STEP)
    elapsed = time.time() - t0
    log(f"⏳ 捕获窗口 {WAIT}s 结束，未命中（不判 fail，交 await-result 兜底）")
    emit_outputs(False, samples=samples, elapsed=elapsed)
    write_diag(samples, elapsed, False, None, None, last_count)
    return 0


if __name__ == "__main__":
    sys.exit(main())
