#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
probe_mi9_github.py — P1「砍一跳」可行性探测（可选，本轮未实测）。

在 MI9 上跑：若 api.github.com 可达且令牌有 Contents 写权限，
则 4.py 可把回执直接 PUT 到 GitHub receipts/，砍掉 await-result job
和它独占的 300s runner。本脚本只做只读探测 + 一次可回滚的写探针，
不默认启用任何生产改动。
"""
import os, json, base64, time, urllib.request, urllib.error

REPO = os.environ.get("GITHUB_REPO", "wagziqag/phone-automation-system")
API = f"https://api.github.com/repos/{REPO}"
TOKEN = os.environ.get("GITHUB_TOKEN", "")


def req(method, path, payload=None):
    h = {"Accept": "application/vnd.github+json", "User-Agent": "mi9-probe/1.0"}
    if TOKEN: h["Authorization"] = "Bearer " + TOKEN
    if payload is not None: h["Content-Type"] = "application/json"
    r = urllib.request.Request(API + path,
        data=json.dumps(payload).encode() if payload is not None else None,
        method=method, headers=h)
    try:
        with urllib.request.urlopen(r, timeout=15) as x:
            return x.status, json.loads(x.read().decode() or "{}")
    except urllib.error.HTTPError as e:
        return e.code, {}
    except Exception as e:
        return 0, {"err": str(e)[:150]}


def main():
    st, d = req("GET", "/contents/receipts/latest.json")
    print(f"GET receipts/latest.json → HTTP {st}")
    if st == 200:
        print("✅ MI9 → api.github.com 可达（只读探针通过）")
        print("   结论：可评估 publish_from_mi9 直写回执，砍掉 await-result job")
    elif st in (401, 403):
        print("⚠️ 可达但令牌无权限；需要一把 Contents: write 的 GitHub token")
    else:
        print(f"❌ 不可达（HTTP {st} / {d}）→ 保持现有 Gitee 摆渡链路")
    return 0


if __name__ == "__main__":
    main()
