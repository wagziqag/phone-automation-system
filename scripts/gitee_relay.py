#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
gitee_relay.py — GitHub Actions → Gitee cmd_queue.json 精确追加一条命令。

设计约束（不可改）:
  1. 绝不 git push --force；只改 cmd_queue.json 一个文件
  2. 缺 secrets → 打印 skip + exit 0，绝不失败、绝不写
  3. PUT 必带 sha；400/409 → 重新 GET 刷新 sha 重试（4.py 并发写同一文件）
  4. 命令体与 4.py v38 / 4s.py 兼容：cmd+command 双字段、cwd/env/timeout/output_format
  5. id=uuid 幂等键，写进 $GITHUB_STEP_SUMMARY 供回执比对
"""
import os, sys, json, base64, time, uuid, urllib.request, urllib.error
from relay_contract import (SCHEMA_VERSION, make_queue_item, verify,
                            validate_queue_item)

OWNER = os.environ.get("GITEE_USER", "wagziqag")
REPO = "phone-automation-system"
API = f"https://gitee.com/api/v5/repos/{OWNER}/{REPO}/contents"
QUEUE = "cmd_queue.json"
TOKEN = os.environ.get("GITEE_TOKEN", "")
MAX_RETRY = 4
DEFAULT_CWD = "/data/data/com.termux/files/home/phone-automation-system"


def log(m): print(f"[relay] {m}", flush=True)


def url(path):
    return f"{API}/{path}?access_token={TOKEN}"


def req(method, path, payload=None):
    data = json.dumps(payload).encode() if payload is not None else None
    r = urllib.request.Request(url(path), data=data, method=method,
                               headers={"Content-Type": "application/json",
                                        "User-Agent": "github-relay/1.0"})
    try:
        with urllib.request.urlopen(r, timeout=25) as resp:
            return resp.status, json.loads(resp.read().decode() or "{}")
    except urllib.error.HTTPError as e:
        body = e.read().decode(errors="replace")
        try: body = json.loads(body)
        except Exception: pass
        return e.code, body


def get_queue():
    """返回 (对象, sha)。404 → 空壳；list → 包装 dict（对齐 4.py 自动修复）。"""
    st, d = req("GET", QUEUE)
    if st == 404:
        log("队列不存在，将创建空壳")
        return {"commands": [], "updated": ""}, None
    if st != 200:
        raise RuntimeError(f"GET queue → {st}: {str(d)[:300]}")
    obj = json.loads(base64.b64decode(d["content"]).decode("utf-8"))
    if isinstance(obj, list):
        log("队列是 list，包装成 dict（对齐 4.py list→dict 自愈）")
        obj = {"commands": obj, "updated": "", "_auto_fixed": True}
    return obj, d.get("sha")


def find_list(obj):
    if isinstance(obj, list): return obj
    if isinstance(obj, dict):
        for k in ("commands", "cmds", "queue", "items", "tasks", "results"):
            if isinstance(obj.get(k), list): return obj[k]
        for v in obj.values():
            if isinstance(v, list): return v
    raise RuntimeError("识别不了队列容器，未做任何写入（请把 4.py 的解析结构贴出来）")


def commit_command():
    """push 事件：用 GitHub API 查本次 commit 改动的 commands/*.json。

    ★ 实测坑：Contents API PUT 产生的 push event，event.json 里
      commits[].added 为空数组，靠 EVENT_PATH 永远找不到文件，会回落到
      dispatch 默认的 'echo relay-ok'。改用 commit files API 才可靠。
    """
    tok = os.environ.get("GITHUB_TOKEN", "")
    sha = os.environ.get("GITHUB_SHA", "")
    repo = os.environ.get("GITHUB_REPOSITORY", "wagziqag/phone-automation-system")
    ws = os.environ.get("GITHUB_WORKSPACE", ".")
    if not tok or not sha:
        return None
    try:
        r = urllib.request.Request(
            f"https://api.github.com/repos/{repo}/commits/{sha}",
            headers={"Authorization": "Bearer " + tok,
                     "Accept": "application/vnd.github+json",
                     "User-Agent": "github-relay/1.0"})
        with urllib.request.urlopen(r, timeout=20) as x:
            d = json.loads(x.read().decode() or "{}")
        names = [f["filename"] for f in d.get("files", [])
                 if f["filename"].startswith("commands/")
                 and f["filename"].endswith(".json")
                 and f.get("status") in ("added", "modified")]
        log(f"commit {sha[:7]} 命中命令文件: {names}")
        for f in names:
            path = os.path.join(ws, f)
            if os.path.exists(path):
                o = json.load(open(path, encoding="utf-8"))
                if o.get("command") or o.get("cmd"):
                    return o
    except Exception as e:
        log(f"commit files 查询失败: {e}")
    return None


def load_command():
    """dispatch 用输入；push 事件必须优先读 commands/*.json。"""
    evname = os.environ.get("EVENT_NAME", "")
    ep = os.environ.get("EVENT_PATH", "")
    # push 路径优先：commit API → event.json → INPUT_COMMAND
    if evname != "workflow_dispatch":
        c = commit_command()
        if c:
            return c
    if evname != "workflow_dispatch" and ep and os.path.exists(ep):
        ev = json.load(open(ep, encoding="utf-8"))
        names = [f for c in ev.get("commits", [])
                 for f in (c.get("added", []) + c.get("modified", []))
                 if f.startswith("commands/") and f.endswith(".json")]
        for f in names:
            p = os.path.join(os.environ.get("GITHUB_WORKSPACE", "."), f)
            if os.path.exists(p):
                d = json.load(open(p, encoding="utf-8"))
                if d.get("command") or d.get("cmd"):
                    return d
    cmd = os.environ.get("INPUT_COMMAND", "").strip()
    if cmd:
        return {"command": cmd, "timeout": int(os.environ.get("INPUT_TIMEOUT") or 30)}
    return {"command": "echo relay-ok", "timeout": 30}


def guarded_command():
    """发车闸门：版本检查 + 可选 HMAC 验签，失败直接拒绝摆渡。"""
    spec = load_command()
    ver = str(spec.get("schema_version", "1"))
    if ver != SCHEMA_VERSION:
        log(f"⚠️ schema_version={ver} != {SCHEMA_VERSION}（兼容模式放行）")
    if spec.get("sig"):
        if not verify({k: v for k, v in spec.items() if k != "sig"}, spec["sig"]):
            log("❌ 发车签名校验失败 → 拒绝摆渡")
            return None
        log("✅ 发车签名校验通过")
    return spec


def main():
    if not TOKEN or not OWNER:
        log("⏭ GITEE_TOKEN / GITEE_USER 未配置 → skip（exit 0，不写任何东西）")
        return 0
    spec = guarded_command()
    if spec is None:
        print("::error title=relay::command signature rejected")
        return 1
    # ★ 字段契约对齐 4.py v38 实际格式（Gitee 快照实测）：
    #   队列顶层 {"queue":[...]}，条目 cmd_id(12位hex)/command/_ts
    #   回执条目 cmd_id/rc/stdout/stderr
    cid = uuid.uuid4().hex[:12]
    # ★ 唯一允许的构造入口：三字段，多一个都会让 4.py 静默滞留
    c = make_queue_item(cid, spec.get("command") or spec.get("cmd"))
    ok, why = validate_queue_item(c)
    if not ok:
        log(f"❌ 队列条目契约自检失败: {why}")
        return 1
    if not c["command"]:
        log("❌ 命令为空，拒绝写入"); return 1
    # base64 / cwd / env / timeout 等 4s.py 扩展字段一律不写（实测 4.py 不认）

    for attempt in range(MAX_RETRY):
        try:
            obj, sha = get_queue()
            lst = find_list(obj)
            # 幂等：同 id 已存在就不重复追加
            if any(isinstance(x, dict) and x.get("cmd_id") == c["cmd_id"] for x in lst):
                log("cmd_id 已存在，跳过重复投递"); break
            lst.append(c)
            if isinstance(obj, dict): obj["updated"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
            payload = {
                "content": base64.b64encode(
                    json.dumps(obj, ensure_ascii=False, indent=2).encode()).decode(),
                "message": f"relay: {c['cmd_id']}",
            }
            if sha: payload["sha"] = sha
            st, d = req("PUT", QUEUE, payload)
            if st in (200, 201):
                log(f"✅ 已追加 cmd_id={c['cmd_id']} command={c['command']!r} 队列共 {len(lst)} 条")
                break
            if st in (400, 409):
                log(f"HTTP {st} → 刷新 sha 重试 ({attempt+1}/{MAX_RETRY})")
                time.sleep(1.5 * (attempt + 1)); continue
            raise RuntimeError(f"PUT → {st}: {str(d)[:300]}")
        except RuntimeError as e:
            log(f"❌ {e}"); return 1
    else:
        log("❌ sha 竞争超过重试上限，未写入（不破坏队列）"); return 1

    summary = os.environ.get("GITHUB_STEP_SUMMARY", "")
    if summary:
        with open(summary, "a", encoding="utf-8") as f:
            f.write(f"### 已投递\n- cmd_id: `{c['cmd_id']}`\n- command: `{c['command']}`\n"
                    f"- 回执查 `result_queue.json`，云端只留 10 条，"
                    f"被挤掉查本地 `result_queue_local.json`\n")
    print(f"::notice title=relay id::{c['cmd_id']}")
    gout = os.environ.get("GITHUB_OUTPUT", "")
    if gout:
        with open(gout, "a", encoding="utf-8") as f:
            f.write(f"id={c['cmd_id']}\n")
            f.write(f"schema_version={SCHEMA_VERSION}\n")
            f.write(f"command={c['command']}\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
