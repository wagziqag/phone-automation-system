#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
publish_receipt.py — 把 await_result 的归一化回执落盘成 GitHub 仓库文件。

v2 补全：
  1. 接收 status / reason / schema_version，不再用「output 是否为空」猜状态
  2. timeout 额外写 dead_letter/<id>.json（死信队列），可事后排查/重投
  3. receipts/<id>.json 与 latest.json 形状保持向后兼容（元宝 latest 照旧读）

env: GITHUB_TOKEN(github.token), GITHUB_REPOSITORY, RELAY_ID,
     RESULT_EXIT_CODE, RESULT_OUTPUT_B64, RESULT_STATUS, RESULT_REASON,
     RESULT_SCHEMA_VERSION, RESULT_COMMAND
退出码: 0 = 成功或跳过（绝不因缺回执判 fail）
"""
import os, sys, json, base64, time, urllib.request, urllib.error
from relay_contract import (STATUS_TIMEOUT, STATUS_OK, SCHEMA_VERSION,
                            TERMINAL_STATUSES)

REPO = os.environ.get("GITHUB_REPOSITORY", "wagziqag/phone-automation-system")
API = f"https://api.github.com/repos/{REPO}"
TOKEN = os.environ.get("GITHUB_TOKEN", "")


def log(m): print(f"[publish] {m}", flush=True)


def req(method, path, payload=None):
    data = json.dumps(payload).encode() if payload is not None else None
    r = urllib.request.Request(API + path, data=data, method=method,
        headers={"Authorization": "Bearer " + TOKEN,
                 "Accept": "application/vnd.github+json",
                 "Content-Type": "application/json",
                 "User-Agent": "publish-receipt/2.0"})
    try:
        with urllib.request.urlopen(r, timeout=25) as resp:
            return resp.status, json.loads(resp.read().decode() or "{}")
    except urllib.error.HTTPError as e:
        try: b = json.loads(e.read().decode() or "{}")
        except Exception: b = {}
        return e.code, b


def put(path, obj):
    content = base64.b64encode(json.dumps(obj, ensure_ascii=False, indent=2).encode()).decode()
    for attempt in range(4):
        st, d = req("GET", f"/contents/{path}")
        p = {"content": content, "message": f"receipt: {obj.get('id','')[:12]}"}
        if st == 200 and d.get("sha"): p["sha"] = d["sha"]
        st, d = req("PUT", f"/contents/{path}", p)
        if st in (200, 201): return True
        if st in (400, 409): time.sleep(1.2 * (attempt + 1)); continue
        log(f"❌ PUT {path} → {st}: {str(d)[:300]}"); return False
    log(f"❌ PUT {path} sha 竞争超限"); return False


def main():
    global TOKEN, API, REPO
    TOKEN = os.environ.get("GITHUB_TOKEN", "") or TOKEN
    REPO = os.environ.get("GITHUB_REPOSITORY", REPO)
    API = f"https://api.github.com/repos/{REPO}"
    rid = os.environ.get("RELAY_ID", "")
    if not rid or not TOKEN:
        log("⏭ 缺 RELAY_ID / GITHUB_TOKEN → skip"); return 0
    b64 = os.environ.get("RESULT_OUTPUT_B64", "")
    rc = os.environ.get("RESULT_EXIT_CODE", "")
    st = os.environ.get("RESULT_STATUS", "") or (
        STATUS_OK if (b64 or rc != "") else STATUS_TIMEOUT)
    if st not in TERMINAL_STATUSES: st = STATUS_TIMEOUT
    reason = os.environ.get("RESULT_REASON", "")
    command = os.environ.get("RESULT_COMMAND", "")
    if st == STATUS_TIMEOUT and not reason:
        reason = "receipt_missing_or_trimmed"
    out = ""
    if b64:
        try: out = base64.b64decode(b64).decode("utf-8", "replace")
        except Exception: out = "<decode failed>"
    rec = {
        "schema_version": os.environ.get("RESULT_SCHEMA_VERSION", SCHEMA_VERSION),
        "id": rid,
        "exit_code": rc,
        "output": out[:4000],
        "output_b64": b64,
        "status": st,
        "reason": reason,
        "received_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "source": "mi9:4.py → gitee → github:receipts",
    }
    ok1 = put(f"receipts/{rid}.json", rec)
    ok2 = put("receipts/latest.json", rec)
    # 死信：超时单独留档，便于事后重投/审计，不覆盖正常回执
    ok3 = True
    if st == STATUS_TIMEOUT:
        dead = dict(rec)
        dead["dead_lettered_at"] = rec["received_at"]
        # 缺口修复：死信过去没有命令原文，无法重投，只能人工猜
        dead["command"] = command
        dead["retry"] = ("python3 scripts/dlq_retry.py --id " + rid + " --confirm"
                         if command else "命令原文缺失（旧死信），需人工补 command 后重投")
        # 死信索引：dlq 列表不用遍历目录
        put("dead_letter/index.json", {
            "schema_version": "2",
            "updated_at": rec["received_at"],
            "last_id": rid,
            "note": "死信索引；完整内容见 dead_letter/<id>.json",
        })
        dead["hint"] = ("GitHub 侧 relay_catcher.py 已在投递瞬间高频捕获（4.py 未修改）；"
                        "仍超时则查 diagnostics/catcher.json、MI9 result_queue_local.json "
                        "与 diagnostics/gitee-snapshot.json，确认 4.py 是否在线、"
                        "回执是否被 10 条窗口裁剪后重投")
        ok3 = put(f"dead_letter/{rid}.json", dead)
    log(f"✅ 回执落盘 id={rid} status={st} reason={reason} "
        f"(单文件={ok1}, latest={ok2}, 死信={ok3 if st==STATUS_TIMEOUT else 'n/a'})")
    s = os.environ.get("GITHUB_STEP_SUMMARY", "")
    if s:
        with open(s, "a", encoding="utf-8") as f:
            f.write(f"### 📬 回执已落 GitHub 中转\n- `receipts/{rid}.json`\n"
                    f"- `receipts/latest.json`\n- status: `{st}`\n"
                    f"- reason: `{reason}`\n- exit_code: `{rc}`\n")
            if st == STATUS_TIMEOUT:
                f.write(f"- ⚠️ 死信：`dead_letter/{rid}.json`\n")
    print(f"::notice title=receipt published::{rid} {st}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
