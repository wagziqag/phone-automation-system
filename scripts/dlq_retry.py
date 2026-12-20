#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
dlq_retry.py — 死信重投（GitHub 侧，不改 4.py / 不动 MI9 运行态）。

缺口：旧死信 dead_letter/<id>.json 只存归一化收据，没有命令原文，
      timeout 之后只能人工猜"当初发了啥"，无法重投。
修复：publish_receipt 现在把 RESULT_COMMAND 写进死信；本脚本据此
      重新生成一份合规 commands/*.json → push 触发 relay → 正常闭环。

安全：默认只预览，--confirm 才真写。重投会生成**新 cmd_id**，
      不复用旧 id，避免与 4.py 的 cmd_hash 去重撞车。

env: GITHUB_TOKEN (或 GH_TOKEN), GITHUB_REPOSITORY
用法:
  python3 scripts/dlq_retry.py --list
  python3 scripts/dlq_retry.py --id <id>              # 预览
  python3 scripts/dlq_retry.py --id <id> --confirm    # 真重投
"""
import os, sys, json, base64, time, uuid, urllib.request, urllib.error, argparse
from relay_contract import make_command, SCHEMA_VERSION

REPO = os.environ.get("GITHUB_REPOSITORY", "wagziqag/phone-automation-system")
TOKEN = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN", "")
API = f"https://api.github.com/repos/{REPO}"


def req(method, path, payload=None):
    data = json.dumps(payload).encode() if payload is not None else None
    r = urllib.request.Request(API + path, data=data, method=method,
        headers={"Authorization": "Bearer " + TOKEN,
                 "Accept": "application/vnd.github+json",
                 "Content-Type": "application/json",
                 "User-Agent": "dlq-retry/1.0"})
    try:
        with urllib.request.urlopen(r, timeout=30) as x:
            return x.status, json.loads(x.read().decode() or "{}")
    except urllib.error.HTTPError as e:
        try: b = json.loads(e.read().decode() or "{}")
        except Exception: b = {}
        return e.code, b


def get_file(path):
    st, d = req("GET", f"/contents/{path}")
    if st != 200: return None
    try: return json.loads(base64.b64decode(d["content"]).decode())
    except Exception: return None


def put_file(path, obj, msg):
    content = base64.b64encode(json.dumps(obj, ensure_ascii=False, indent=2).encode()).decode()
    for i in range(4):
        st, d = req("GET", f"/contents/{path}")
        p = {"content": content, "message": msg}
        if st == 200 and d.get("sha"): p["sha"] = d["sha"]
        st, d = req("PUT", f"/contents/{path}", p)
        if st in (200, 201): return True
        if st in (400, 409): time.sleep(1.2 * (i + 1)); continue
        print(f"❌ PUT {path} → {st}: {str(d)[:200]}"); return False
    return False


def list_dlq():
    st, d = req("GET", "/contents/dead_letter")
    if not isinstance(d, list):
        print("❌ 读不到 dead_letter/"); return 1
    ids = [x["name"][:-5] for x in d if x["name"].endswith(".json")
           and x["name"] not in ("index.json",)]
    print(f"死信 {len(ids)} 条：")
    for i in ids:
        r = get_file(f"dead_letter/{i}.json") or {}
        c = r.get("command", "")
        print(f"  {i}  status={r.get('status')}  reason={r.get('reason')}  "
              f"command={'<缺失>' if not c else c[:70]}")
        if c: print(f"     重投: python3 scripts/dlq_retry.py --id {i} --confirm")
    return 0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--list", action="store_true")
    ap.add_argument("--id")
    ap.add_argument("--confirm", action="store_true")
    a = ap.parse_args()
    if a.list or not a.id:
        return list_dlq()
    if not TOKEN:
        print("❌ 缺 GITHUB_TOKEN"); return 1
    dead = get_file(f"dead_letter/{a.id}.json")
    if not dead:
        print(f"❌ 死信 {a.id} 不存在"); return 1
    cmd = (dead.get("command") or "").strip()
    if not cmd:
        print(f"⚠️ 旧死信无命令原文，无法自动重投。")
        print(f"   人工补齐: 编辑 dead_letter/{a.id}.json 加 \"command\" 字段再试")
        return 2
    spec = make_command(cmd, requested_by="dlq-retry")
    spec["retry_of"] = a.id
    spec["request_id"] = str(uuid.uuid4())
    path = f"commands/retry-{a.id[:8]}.json"
    print(f"死信 {a.id} → 命令原文: {cmd[:200]}")
    print(f"将写: {path}  (schema_version={SCHEMA_VERSION}, 新 cmd_id 由 relay 生成)")
    if not a.confirm:
        print("⏸ 预览模式，未写入。确认后加 --confirm"); return 0
    if not put_file(path, spec, f"dlq retry: {a.id} → {cmd[:50]}"):
        return 1
    print("✅ 已重投 → push 触发 Relay command to Gitee")
    print("   查回执: python3 scripts/yuanbao_client.py latest")
    return 0


if __name__ == "__main__":
    sys.exit(main())
