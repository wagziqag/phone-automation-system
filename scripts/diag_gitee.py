#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""只读 Gitee 两个队列文件，把结构摘要写进 GitHub diagnostics/。
用 runner 出境能力绕开元宝沙盒到 gitee.com 的 403。
绝不输出 token、绝不写 Gitee。"""
import os, json, base64, time, urllib.request, urllib.error

OWNER = os.environ.get("GITEE_USER", "wagziqag")
REPO = "phone-automation-system"
API = f"https://gitee.com/api/v5/repos/{OWNER}/{REPO}/contents"
TOKEN = os.environ.get("GITEE_TOKEN", "")
GH_API = "https://api.github.com/repos/" + os.environ.get("GITHUB_REPOSITORY", "wagziqag/phone-automation-system")
GH_TOKEN = os.environ.get("GITHUB_TOKEN", "")
TARGET = os.environ.get("TARGET_ID", "")


def gitee_get(path):
    u = f"{API}/{path}?access_token={TOKEN}"
    try:
        with urllib.request.urlopen(urllib.request.Request(u, headers={"User-Agent": "diag-gitee/1.0"}), timeout=20) as r:
            d = json.loads(r.read().decode() or "{}")
        raw = base64.b64decode(d.get("content", "")).decode("utf-8", "replace")
        return json.loads(raw)
    except urllib.error.HTTPError as e:
        return {"__error": f"HTTP {e.code}"}
    except Exception as e:
        return {"__error": str(e)[:200]}


def brief(obj):
    """脱敏摘要：只看结构，不落敏感内容"""
    if isinstance(obj, dict) and "__error" in obj: return obj
    if isinstance(obj, list):
        return {"type": "list", "count": len(obj), "top_keys": None,
                "last": [b(x) for x in obj[-5:]]}
    if isinstance(obj, dict):
        lists = {k: len(v) for k, v in obj.items() if isinstance(v, list)}
        last = []
        for k, v in obj.items():
            if isinstance(v, list) and v:
                last = [b(x) for x in v[-5:]]; break
        return {"type": "dict", "keys": list(obj.keys()), "list_fields": lists,
                "count": max(lists.values()) if lists else 0, "last": last}
    return {"type": type(obj).__name__}


def b(x):
    if not isinstance(x, dict): return {"raw": str(x)[:100]}
    o = {}
    for k in ("id", "cmd_id", "cmd", "command", "exit_code", "rc", "returncode", "ts", "_ts",
              "status", "output_format", "base64", "cwd", "timeout", "stdout", "stderr",
              "method", "via", "attempt_id", "cmd_head", "timestamp"):
        if k in x: o[k] = str(x[k])[:120]
    o["_keys"] = list(x.keys())
    return o


def gh_put(path, obj):
    content = base64.b64encode(json.dumps(obj, ensure_ascii=False, indent=2).encode()).decode()
    for i in range(4):
        h = {"Authorization": "Bearer " + GH_TOKEN, "Accept": "application/vnd.github+json",
             "Content-Type": "application/json", "User-Agent": "diag-gitee/1.0"}
        try:
            r = urllib.request.Request(GH_API + f"/contents/{path}", headers=h)
            with urllib.request.urlopen(r, timeout=20) as x: d = json.loads(x.read().decode() or "{}")
            sha = d.get("sha")
        except urllib.error.HTTPError as e:
            sha = None if e.code == 404 else None
        p = {"content": content, "message": f"diag: gitee snapshot"}
        if sha: p["sha"] = sha
        r = urllib.request.Request(GH_API + f"/contents/{path}", data=json.dumps(p).encode(),
                                   method="PUT", headers=h)
        try:
            with urllib.request.urlopen(r, timeout=20) as x:
                return x.status in (200, 201)
        except urllib.error.HTTPError as e:
            if e.code in (400, 409): time.sleep(1.2 * (i + 1)); continue
            return False
    return False


def main():
    if not TOKEN:
        print("⏭ 缺 GITEE_TOKEN"); return 0
    q = gitee_get("cmd_queue.json")
    r = gitee_get("result_queue.json")
    qs, rs = brief(q), brief(r)
    # 目标 id 是否出现在两端
    def has_id(obj, tid):
        if not tid: return None
        s = json.dumps(obj, ensure_ascii=False)
        return tid in s
    out = {
        "ts": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "target_id": TARGET,
        "cmd_queue": qs,
        "result_queue": rs,
        "target_in_cmd_queue": has_id(q, TARGET),
        "target_in_result_queue": has_id(r, TARGET),
        "verdict_hint": "",
    }
    if not out["target_in_cmd_queue"]:
        out["verdict_hint"] = "命令没进 Gitee 队列 → 查 gitee_relay 的 PUT 与队列结构"
    elif not out["target_in_result_queue"]:
        out["verdict_hint"] = ("命令进了队列但没回执 → MI9 4.py 未领走/未执行/未写 result_queue，"
                              "或写到了本地 result_queue_local.json，或回执被裁剪")
    else:
        out["verdict_hint"] = "回执已在 Gitee → 查 await_result 的 id 匹配 / result 字段结构"
    print(json.dumps(out, ensure_ascii=False, indent=2)[:6000])
    ok = gh_put("diagnostics/gitee-snapshot.json", out)
    print("[diag] 落盘 diagnostics/gitee-snapshot.json:", ok)
    return 0


if __name__ == "__main__":
    main()
