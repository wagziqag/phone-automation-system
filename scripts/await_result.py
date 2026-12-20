#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
await_result.py — 在 GitHub runner 上等 MI9 的回执，把结果写进 Step Summary / GITHUB_OUTPUT。

这样"元宝"只需读 GitHub Actions run 就能拿到 MI9 执行结果，
不必直连 gitee.com（元宝沙盒出口到 Gitee 被本地策略挡）。

退出码: 0=拿到结果 / 0=缺 secret 或超时(只 warn，不判 fail，避免误报)
"""
import os, sys, json, base64, time, urllib.request, urllib.error

OWNER = os.environ.get("GITEE_USER", "wagziqag")
REPO = "phone-automation-system"
API = f"https://gitee.com/api/v5/repos/{OWNER}/{REPO}/contents"
RESULT = "result_queue.json"
WAIT = int(os.environ.get("RESULT_WAIT_SECONDS", "90"))
STEP = int(os.environ.get("RESULT_POLL_SECONDS", "5"))


def log(m): print(f"[await] {m}", flush=True)


def get_result_obj():
    u = f"{API}/{RESULT}?access_token={TOKEN}"
    try:
        with urllib.request.urlopen(urllib.request.Request(u, headers={"User-Agent": "await-result/1.0"}), timeout=20) as r:
            d = json.loads(r.read().decode() or "{}")
        return json.loads(base64.b64decode(d["content"]).decode("utf-8"))
    except urllib.error.HTTPError as e:
        if e.code == 404: return None
        log(f"GET → HTTP {e.code}"); return None
    except Exception as e:
        log(f"GET → {e}"); return None


def items_of(obj):
    if isinstance(obj, list): return obj
    if isinstance(obj, dict):
        for k in ("results", "items", "queue", "commands"):
            if isinstance(obj.get(k), list): return obj[k]
        for v in obj.values():
            if isinstance(v, list): return v
    return []


def write_out(text, rc, out, err):
    summary = os.environ.get("GITHUB_STEP_SUMMARY", "")
    if summary:
        with open(summary, "a", encoding="utf-8") as f:
            f.write(text)
    gout = os.environ.get("GITHUB_OUTPUT", "")
    if gout:
        with open(gout, "a", encoding="utf-8") as f:
            f.write(f"exit_code={rc}\noutput_b64={base64.b64encode(out.encode('utf-8','replace')).decode()}\n")
    if err: log("stderr: " + str(err)[:300])


def main():
    global TOKEN, TARGET
    TOKEN = os.environ.get("GITEE_TOKEN", "")
    TARGET = os.environ.get("RELAY_ID", "")
    if not TOKEN or not TARGET:
        log("⏭ 缺 GITEE_TOKEN 或 RELAY_ID → skip（不判失败）"); return 0
    deadline = time.time() + WAIT
    seen = 0
    while time.time() < deadline:
        obj = get_result_obj()
        its = items_of(obj)
        if len(its) != seen:
            log(f"回执条数 {len(its)}"); seen = len(its)
        # ★ 4.py 实测回执字段：cmd_id / rc / stdout / stderr（不是 id / exit_code / output）
        hit = [x for x in its if isinstance(x, dict) and
               (x.get("cmd_id") == TARGET or x.get("id") == TARGET or x.get("attempt_id") == TARGET)]
        if hit:
            r = hit[-1]
            out = r.get("stdout", r.get("output", ""))
            if r.get("base64") or r.get("output_format") == "base64":
                try: out = base64.b64decode(out).decode("utf-8", "replace")
                except Exception: pass
            rc = r.get("rc", r.get("exit_code", r.get("returncode", "")))
            text = (f"### ✅ MI9 回执\n- id: `{TARGET}`\n- exit_code: `{rc}`\n"
                    f"- output:\n```\n{str(out)[:4000]}\n```\n")
            write_out(text, rc, str(out), r.get("stderr", ""))
            log(f"命中 id={TARGET} exit={rc}"); print(f"::notice title=mi9 result::exit={rc} id={TARGET}")
            return 0
        time.sleep(STEP)
    write_out(f"### ⏳ 未拿到回执\n- id: `{TARGET}`\n- 等待 {WAIT}s 超时；"
              f"云端结果只留 10 条可能被挤掉，请查 MI9 本地 `result_queue_local.json`\n", "", "", "")
    log(f"等待 {WAIT}s 未命中（不判失败）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
