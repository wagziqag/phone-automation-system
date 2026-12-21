#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
batch_client.py — 元宝侧批量发车 / 批量等回执。

解决问题：现网每条命令 = 一个 commands/*.json commit = 一次 push = 一次
workflow run（runner 冷启动 ~3s × N）。批量发车把 N 条命令放进**同一个
commit**，实测 726582d7：3 文件 → 1 个 run（50722260401）。

★ 与现网 yuanbao_client.py send 完全兼容：发车文件仍是 make_command 同款
  schema_version=2 对象；workflow 的 push.paths 仍是 'commands/*.json'。
★ 不写 Gitee、不碰 4.py、不改 workflow（除非启用路线 B 的批量 relay）。

用法：
  python3 batch_client.py send-batch --command "echo A" --command "echo B"
  python3 batch_client.py wait-batch --ids id1,id2 --timeout 300
  python3 batch_client.py selftest        # 离线，无网络无副作用
"""
import os, sys, json, base64, time, uuid, urllib.request, urllib.error

REPO = os.environ.get("GITHUB_REPOSITORY", "wagziqag/phone-automation-system")
TOKEN = os.environ.get("GITHUB_TOKEN", "")
DEFAULT_CWD = "/data/data/com.termux/files/home/phone-automation-system"
GH = "https://api.github.com"


def api(method, path, data=None, api_fn=None):
    fn = api_fn or api
    hdr = {"Authorization": "Bearer " + TOKEN,
           "Accept": "application/vnd.github+json",
           "User-Agent": "yb-batch-client", "Content-Type": "application/json"}
    r = urllib.request.Request(GH + "/repos/" + REPO + "/" + path,
                               headers=hdr, method=method,
                               data=json.dumps(data).encode() if data is not None else None)
    with urllib.request.urlopen(r, timeout=40) as x:
        return json.loads(x.read().decode() or "{}")


def make_command(cmd, timeout=30):
    return {"schema_version": "2", "command": cmd, "cmd": cmd,
            "cwd": DEFAULT_CWD, "env": {}, "timeout": int(timeout),
            "output_format": "text", "requested_by": "yuanbao",
            "requested_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}


def send_batch(commands, timeout=30, api_fn=None, batch_id=None):
    """一个 commit 放 N 个 commands/*.json → 一个 push event → 一个 run。"""
    f = api_fn or api
    if not commands: raise ValueError("empty batch")
    bid = batch_id or uuid.uuid4().hex[:8]
    ref = f("GET", "git/ref/heads/main")
    base = ref["object"]["sha"]
    tree = f("GET", "git/commits/" + base)["tree"]["sha"]
    entries, files = [], []
    for i, c in enumerate(commands, 1):
        name = f"commands/yuanbao-{bid}-{i}.json"
        b = f("POST", "git/blobs", {"content": base64.b64encode(
            json.dumps(make_command(c, timeout), indent=2).encode()).decode(),
            "encoding": "base64"})
        entries.append({"path": name, "mode": "100644", "type": "blob", "sha": b["sha"]})
        files.append(name)
    nt = f("POST", "git/trees", {"base_tree": tree, "tree": entries})
    nc = f("POST", "git/commits", {"message": f"yuanbao: batch {bid} ({len(files)} cmds)",
                                   "tree": nt["sha"], "parents": [base]})
    f("PATCH", "git/refs/heads/main", {"sha": nc["sha"]})
    return {"batch_id": bid, "commit": nc["sha"], "files": files,
            "count": len(files), "runs_expected": 1}


def wait_batch(ids, timeout=300, poll=5, api_fn=None):
    """按 id 逐个读 GitHub receipts/<id>.json；返回 {id: receipt|None}。"""
    import base64 as _b
    f = api_fn or api
    out = {}
    deadline = time.time() + timeout
    pending = list(ids)
    while pending:
        for rid in list(pending):
            try:
                d = f("GET", "contents/receipts/" + rid + ".json")
                out[rid] = json.loads(_b.b64decode(d["content"]).decode())
                pending.remove(rid)
            except Exception:
                pass
        if not pending or time.time() >= deadline: break
        time.sleep(poll)
    for rid in pending: out[rid] = None
    return out


# --------------------------------------------------------------------------
def selftest():
    P = F = 0
    def ok(m):
        nonlocal P; P += 1; print("  ok  " + m)
    def no(m):
        nonlocal F; F += 1; print("  FAIL " + m)
    def chk(a, b, m): ok(m) if a == b else no(f"{m} (got={a} want={b})")

    calls = []
    def fake(method, path, data=None):
        calls.append((method, path, data))
        if (method, path) == ("GET", "git/ref/heads/main"): return {"object": {"sha": "BASE"}}
        if (method, path) == ("GET", "git/commits/BASE"): return {"tree": {"sha": "TREE"}}
        if (method, path) == ("POST", "git/blobs"): return {"sha": "B" + str(len(calls))}
        if (method, path) == ("POST", "git/trees"): return {"sha": "NEWTREE"}
        if (method, path) == ("POST", "git/commits"): return {"sha": "NEWCOMMIT"}
        if (method, path) == ("PATCH", "git/refs/heads/main"): return {"object": {"sha": "NEWCOMMIT"}}
        raise AssertionError((method, path))

    r = send_batch(["echo A", "echo B", "echo C"], api_fn=fake, batch_id="abc12345")
    chk(r["runs_expected"], 1, "3 条命令只期望 1 个 push / 1 个 run")
    chk(r["count"], 3, "生成 3 个 commands/*.json")
    chk(len(r["files"]), 3, "文件列表 3 项")
    chk(len([c for c in calls if c[0] == "POST" and c[1] == "git/commits"]), 1,
        "只创建 1 个 commit")
    chk(len([c for c in calls if c[0] == "PATCH"]), 1, "只更新 1 次 main ref")
    chk(calls[-2][2]["tree"], "NEWTREE", "commit 指向含 3 文件的新 tree")
    tree_payload = [c[2] for c in calls if c[1] == "git/trees"][0]
    chk(tree_payload["base_tree"], "TREE", "base_tree 不丢已有文件（不破坏仓库）")
    chk(len(tree_payload["tree"]), 3, "tree 恰好 3 个条目")
    chk(all(e["path"].startswith("commands/") for e in tree_payload["tree"]), True,
        "全部落在 workflow 监听的 commands/*.json")
    blob = [c[2] for c in calls if c[1] == "git/blobs"][0]
    obj = json.loads(base64.b64decode(blob["content"]).decode())
    chk(obj["schema_version"], "2", "发车对象 schema_version=2（与现网一致）")
    chk(obj["command"] == obj["cmd"], True, "command / cmd 双字段齐全")

    rec = {"status": "ok", "exit_code": "0", "output": "A"}
    def fake2(method, path, data=None):
        if path == "contents/receipts/x.json": return {"content": base64.b64encode(json.dumps(rec).encode()).decode()}
        raise Exception("404")
    out = wait_batch(["x", "y"], timeout=0, poll=0, api_fn=fake2)
    chk(out["x"]["status"], "ok", "wait-batch 命中已有回执")
    chk(out["y"], None, "缺失回执标 None，不伪装成功")
    print(f"SELFTEST {P}/{P+F}")
    return 0 if F == 0 else 1


if __name__ == "__main__":
    a = sys.argv[1:]
    if not a or a[0] == "selftest": sys.exit(selftest())
    if a[0] == "send-batch":
        import argparse
        p = argparse.ArgumentParser()
        p.add_argument("--command", action="append", required=True)
        p.add_argument("--timeout", type=int, default=30)
        p.add_argument("--batch-id")
        ns = p.parse_args(a[1:])
        if not TOKEN: sys.exit("需要 GITHUB_TOKEN")
        print(json.dumps(send_batch(ns.command, ns.timeout, batch_id=ns.batch_id), indent=2))
    elif a[0] == "wait-batch":
        import argparse
        p = argparse.ArgumentParser()
        p.add_argument("--ids", required=True)
        p.add_argument("--timeout", type=int, default=300)
        ns = p.parse_args(a[1:])
        if not TOKEN: sys.exit("需要 GITHUB_TOKEN")
        print(json.dumps(wait_batch(ns.ids.split(","), ns.timeout), indent=2))
    else: sys.exit("usage: send-batch|wait-batch|selftest")
