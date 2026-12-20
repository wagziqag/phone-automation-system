#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""把 Actions runner → gitee.com 的只读探测结果写进 GitHub 仓库，供元宝侧读取。
不写 Gitee、不触发 workflow（目标路径不在 commands/ 下）。"""
import os, json, base64, time, urllib.request, urllib.error

REPO = os.environ.get("GITHUB_REPOSITORY", "wagziqag/phone-automation-system")
API = f"https://api.github.com/repos/{REPO}"
TOKEN = os.environ.get("GITHUB_TOKEN", "")
PATH = "diagnostics/runner-probe.json"


def req(method, path, payload=None):
    d = json.dumps(payload).encode() if payload is not None else None
    r = urllib.request.Request(API + path, data=d, method=method,
        headers={"Authorization": "Bearer " + TOKEN,
                 "Accept": "application/vnd.github+json",
                 "Content-Type": "application/json",
                 "User-Agent": "runner-probe/1.0"})
    try:
        with urllib.request.urlopen(r, timeout=20) as x:
            return x.status, json.loads(x.read().decode() or "{}")
    except urllib.error.HTTPError as e:
        try: b = json.loads(e.read().decode() or "{}")
        except Exception: b = {}
        return e.code, b


def main():
    code = os.environ.get("PROBE_HTTP", "000")
    rec = {
        "http": code,
        "verdict": "reachable" if code in ("200", "401", "403", "404") else "blocked",
        "note": "401/200 => runner 出境可达，配好 secrets 即可投递；000 => 出境被挡，需走 LAN/Webhook/MCP 旁路",
        "run_id": os.environ.get("GITHUB_RUN_ID", ""),
        "ts": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
    }
    content = base64.b64encode(json.dumps(rec, ensure_ascii=False, indent=2).encode()).decode()
    for i in range(4):
        st, d = req("GET", f"/contents/{PATH}")
        p = {"content": content, "message": f"probe: runner→gitee HTTP {code}"}
        if st == 200 and d.get("sha"): p["sha"] = d["sha"]
        st, d = req("PUT", f"/contents/{PATH}", p)
        if st in (200, 201):
            print(f"[probe] 落盘 {PATH}: {rec}"); return 0
        if st in (400, 409): time.sleep(1.2 * (i + 1)); continue
        print(f"[probe] PUT → {st}: {str(d)[:200]}"); return 0
    print("[probe] sha 竞争超限，未落盘"); return 0


if __name__ == "__main__":
    main()
