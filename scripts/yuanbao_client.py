#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
yuanbao_client.py — 元宝侧闭环客户端（只碰 GitHub，不碰 Gitee）。

解决两件事：
  去程「元宝 → GitHub 中转」: send 写 commands/<uuid>.json，push 事件触发 relay workflow
  回程「GitHub 中转 → 元宝」: latest / wait 读 receipts/ 下的回执文件

为什么只走 GitHub：元宝沙盒出口到 gitee.com 是 403 policy_default_denied，
而 api.github.com 可达且 LX04 已有 Contents: read and write，不需要 workflow 权限。

用法:
  export GITHUB_TOKEN=github_pat_...
  python3 yuanbao_client.py send --command "echo hello" [--timeout 30] [--cwd ...]
  python3 yuanbao_client.py latest
  python3 yuanbao_client.py wait --id <relay-id> [--timeout 180]
  python3 yuanbao_client.py status
"""
import os, sys, json, base64, time, uuid, argparse, urllib.request, urllib.error
from relay_contract import make_command, SCHEMA_VERSION

REPO = os.environ.get("GITHUB_REPO", "wagziqag/phone-automation-system")
API = f"https://api.github.com/repos/{REPO}"
TOKEN = os.environ.get("GITHUB_TOKEN", "")
DEFAULT_CWD = "/data/data/com.termux/files/home/phone-automation-system"


def req(method, path, payload=None):
    if not TOKEN:
        sys.exit("❌ 需要 GITHUB_TOKEN（Contents: read and write 即可）")
    data = json.dumps(payload).encode() if payload is not None else None
    r = urllib.request.Request(API + path, data=data, method=method,
        headers={"Authorization": "Bearer " + TOKEN,
                 "Accept": "application/vnd.github+json",
                 "Content-Type": "application/json",
                 "User-Agent": "yuanbao-relay-client/1.0"})
    try:
        with urllib.request.urlopen(r, timeout=30) as resp:
            return resp.status, json.loads(resp.read().decode() or "{}")
    except urllib.error.HTTPError as e:
        try: b = json.loads(e.read().decode() or "{}")
        except Exception: b = {}
        return e.code, b


def put_file(path, obj, msg):
    """Contents API PUT，带 sha；400/409 刷新重试。"""
    content = base64.b64encode(json.dumps(obj, ensure_ascii=False, indent=2).encode()).decode()
    for attempt in range(4):
        st, d = req("GET", f"/contents/{path}")
        sha = d.get("sha") if st == 200 else None
        p = {"content": content, "message": msg}
        if sha: p["sha"] = sha
        st, d = req("PUT", f"/contents/{path}", p)
        if st in (200, 201): return True
        if st in (400, 409):
            time.sleep(1.2 * (attempt + 1)); continue
        print(f"❌ PUT {path} → {st}: {str(d)[:300]}", file=sys.stderr); return False
    print(f"❌ PUT {path} sha 竞争超限", file=sys.stderr); return False


def get_file(path):
    st, d = req("GET", f"/contents/{path}")
    if st == 404: return None
    if st != 200: return None
    try: return json.loads(base64.b64decode(d["content"]).decode("utf-8"))
    except Exception: return None


def do_send(a):
    uid = str(uuid.uuid4())
    path = f"commands/yuanbao-{uid[:8]}.json"
    # 发车对象走单一契约真源：带 schema_version，配置了 RELAY_HMAC_KEY 时自动签名
    spec = make_command(a.command, cwd=a.cwd, env={}, timeout=a.timeout,
                        output_format=a.output_format, requested_by="yuanbao")
    spec["request_id"] = uid
    # request_id 加在签名之后，避免与 runner 侧签名体不一致
    if not put_file(path, spec, f"yuanbao: {a.command[:60]}"):
        return 1
    print("✅ 已投递到 GitHub 中转")
    print(f"   文件 = {path}")
    print(f"   request_id = {uid}  schema_version = {SCHEMA_VERSION}")
    print("   → push 事件触发 Relay command to Gitee（Gitee 侧由 gitee_relay.py 生成真正的 relay id）")
    print("   → 回执落到 receipts/latest.json 后，用 latest / wait 读取")
    print("\n下一步：")
    print("  python3 yuanbao_client.py latest")
    print("  python3 yuanbao_client.py wait --id <run 的 Step Summary 里的 relay id>")
    return 0


def show(r):
    if not r: return
    if r.get("output_b64"):
        try: r["output"] = base64.b64decode(r["output_b64"]).decode("utf-8", "replace")
        except Exception: pass
    print(json.dumps(r, ensure_ascii=False, indent=2)[:6000])


def do_latest(_):
    r = get_file("receipts/latest.json")
    if not r:
        print("⏳ receipts/latest.json 还没有回执（可能 secrets 未配或 MI9 尚未执行）")
        return 0
    show(r); return 0


def do_wait(a):
    deadline = time.time() + a.timeout
    path = f"receipts/{a.id}.json"
    while time.time() < deadline:
        r = get_file(path)
        if r:
            print(f"✅ 命中 {path}"); show(r); return 0
        time.sleep(a.poll)
    print(f"⏳ 等待 {a.timeout}s 未拿到 {path}")
    print("   排查：Actions secrets 是否配置 / MI9 4.py 是否在跑 / Gitee result_queue.json 是否被裁剪")
    return 2


def do_dlq(_):
    st, d = req("GET", "/contents/dead_letter")
    if st != 200 or not isinstance(d, list):
        print("✅ 死信队列为空（或目录尚未创建）"); return 0
    names = [x["name"] for x in d if x["name"].endswith(".json")]
    print(f"☠️ 死信 {len(names)} 条:")
    for n in names:
        r = get_file(f"dead_letter/{n}")
        if r: print(f"  - {n}  status={r.get('status')} reason={r.get('reason')} "
                    f"at={r.get('dead_lettered_at')}")
    return 0


def do_status(_):
    st, w = req("GET", "/actions/workflows")
    print("workflows:", [(x["name"], x["state"]) for x in w.get("workflows", [])] if st == 200 else f"HTTP {st}")
    st, r = req("GET", "/actions/runs?per_page=3")
    if st == 200:
        for x in r.get("workflow_runs", []):
            print("  run", x["id"], x["event"], x["head_sha"][:7], x["status"], x["conclusion"])
    latest = get_file("receipts/latest.json")
    print("latest receipt:", (latest or {}).get("id", "无"))
    return 0


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("send"); s.add_argument("--command", required=True)
    s.add_argument("--cwd"); s.add_argument("--timeout", type=int, default=30)
    s.add_argument("--output-format", default="text"); s.set_defaults(fn=do_send)
    l = sub.add_parser("latest"); l.set_defaults(fn=do_latest)
    w = sub.add_parser("wait"); w.add_argument("--id", required=True)
    w.add_argument("--timeout", type=int, default=180); w.add_argument("--poll", type=int, default=5)
    w.set_defaults(fn=do_wait)
    t = sub.add_parser("status"); t.set_defaults(fn=do_status)
    d = sub.add_parser("dlq"); d.set_defaults(fn=do_dlq)
    a = ap.parse_args(); sys.exit(a.fn(a))


if __name__ == "__main__":
    main()
