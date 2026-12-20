#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
publish_receipt.py — 把 await_result.py 拿到的 MI9 回执落盘成 GitHub 仓库文件。

这是「回执 → Gitee 中转 → GitHub 中转 → 元宝」的最后一跳：
  await_result.py 在 runner 上从 Gitee result_queue.json 命中 id
      → GITHUB_OUTPUT 传出 exit_code / output_b64
      → 本脚本写 receipts/<id>.json 与 receipts/latest.json
      → 元宝用 yuanbao_client.py latest 读一个 GitHub 文件即可，不必读会过期的 run 日志

env: GITHUB_TOKEN(github.token), GITHUB_REPOSITORY, RELAY_ID,
     RESULT_EXIT_CODE, RESULT_OUTPUT_B64
退出码: 0 = 成功或跳过（绝不因缺回执判 fail）
"""
import os, sys, json, base64, time, urllib.request, urllib.error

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
                 "User-Agent": "publish-receipt/1.0"})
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
        p = {"content": content, "message": f"receipt: {obj.get('id','')[:8]}"}
        if st == 200 and d.get("sha"): p["sha"] = d["sha"]
        st, d = req("PUT", f"/contents/{path}", p)
        if st in (200, 201): return True
        if st in (400, 409): time.sleep(1.2 * (attempt + 1)); continue
        log(f"❌ PUT {path} → {st}: {str(d)[:300]}"); return False
    log(f"❌ PUT {path} sha 竞争超限"); return False


def main():
    rid = os.environ.get("RELAY_ID", "")
    if not rid or not TOKEN:
        log("⏭ 缺 RELAY_ID / GITHUB_TOKEN → skip"); return 0
    b64 = os.environ.get("RESULT_OUTPUT_B64", "")
    got_output = bool(b64)
    rc = os.environ.get("RESULT_EXIT_CODE", "")
    out = ""
    if b64:
        try: out = base64.b64decode(b64).decode("utf-8", "replace")
        except Exception: out = "<decode failed>"
    rec = {
        "id": rid,
        "exit_code": rc,
        "output": out[:4000],
        "output_b64": b64,
        "received_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "status": "ok" if got_output or rc != "" else "timeout",
        "source": "gitee:result_queue.json → github:receipts",
    }
    ok1 = put(f"receipts/{rid}.json", rec)
    ok2 = put("receipts/latest.json", rec)
    log(f"✅ 回执落盘 id={rid} status={rec['status']} "
        f"(单文件={ok1}, latest={ok2})")
    s = os.environ.get("GITHUB_STEP_SUMMARY", "")
    if s:
        with open(s, "a", encoding="utf-8") as f:
            f.write(f"### 📬 回执已落 GitHub 中转\n- `receipts/{rid}.json`\n"
                    f"- `receipts/latest.json`\n- exit_code: `{rc}`\n")
    print(f"::notice title=receipt published::{rid}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
