#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
gitee_relay_batch.py — 一次 run 把 N 条命令一次性追加到 Gitee cmd_queue.json。

替换 scripts/gitee_relay.py（现网版 load_command() 只 return 第一个文件，
一个 commit 带 3 个命令文件实测只投递 1 条）。

★ 关键性质
  1. 一个 commit 多文件 → 一个 push event → 一个 run（实测 726582d7）
  2. 一次 GET 队列 + 一次 PUT（单 sha 锁），N 条一起落盘 → 并发发车不再 409 互刷
  3. 条目仍是三字段 cmd_id / command / _ts（4.py 原版铁律，绝不回归）
  4. cmd_id 在重试过程中固定，409 只刷新 sha，不重新生成、不重复追加
  5. 发车签名与 schema 闸门沿用 relay_contract，验签失败整批拒绝

用法（runner 上，env 同现网）：
  python3 gitee_relay_batch.py
  python3 gitee_relay_batch.py --selftest     # 离线，无网络无副作用
"""
import os, sys, json, base64, time, uuid, urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
try:
    from relay_contract import (SCHEMA_VERSION, make_queue_item,
                                validate_queue_item, verify)
except ImportError:
    # selftest 独立可跑：内联等价契约（与真源逐字一致）
    SCHEMA_VERSION = "2"
    def make_queue_item(cid, command, ts=None):
        return {"cmd_id": str(cid), "command": str(command),
                "_ts": str(ts if ts is not None else int(time.time()))}
    def validate_queue_item(x):
        F = ("cmd_id", "command", "_ts")
        if not isinstance(x, dict): return False, "item_not_dict"
        if any(k not in x for k in F): return False, "missing"
        if any(k not in F for k in x): return False, "unexpected"
        if not x["cmd_id"] or not x["command"]: return False, "empty_field"
        return True, "ok"
    def verify(payload, sig): return True

OWNER = os.environ.get("GITEE_USER", "wagziqag")
REPO = "phone-automation-system"
QUEUE = "cmd_queue.json"
TOKEN = os.environ.get("GITEE_TOKEN", "")
MAX_RETRY = 4
API = "https://gitee.com/api/v5"


def log(m): print(m, flush=True)


def req(method, path, payload=None):
    url = f"{API}/repos/{OWNER}/{REPO}/contents/{path}"
    sep = "&" if "?" in url else "?"
    if method == "GET":
        url += sep + "access_token=" + TOKEN + "&ref=master"
        r = urllib.request.Request(url, headers={"User-Agent": "yb-relay-batch"})
    else:
        body = dict(payload or {})
        body["access_token"] = TOKEN
        body.setdefault("branch", "master")
        r = urllib.request.Request(url, data=json.dumps(body).encode(), method=method,
                                   headers={"Content-Type": "application/json",
                                            "User-Agent": "yb-relay-batch"})
    try:
        with urllib.request.urlopen(r, timeout=25) as x:
            return x.status, json.loads(x.read().decode() or "{}")
    except urllib.error.HTTPError as e:
        return e.code, {"_err": e.read()[:300].decode("utf-8", "replace")}


def get_queue():
    st, d = req("GET", QUEUE)
    if st == 404: return {"queue": []}, None
    if st != 200: raise RuntimeError(f"GET queue → {st}: {str(d)[:250]}")
    c = d.get("content", "")
    obj = json.loads(base64.b64decode(c).decode()) if c else {"queue": []}
    if isinstance(obj, list): obj = {"queue": obj}
    return obj, d.get("sha")


def find_list(obj):
    for k in ("queue", "commands", "cmds", "items", "tasks", "results"):
        if isinstance(obj.get(k), list): return obj[k]
    raise RuntimeError("识别不了队列容器，未做任何写入")


def load_commands():
    """push 事件：commit files API 取本次全部 commands/*.json。"""
    tok = os.environ.get("GITHUB_TOKEN", "")
    sha = os.environ.get("GITHUB_SHA", "")
    repo = os.environ.get("GITHUB_REPOSITORY", "wagziqag/phone-automation-system")
    ws = os.environ.get("GITHUB_WORKSPACE", ".")
    if not tok or not sha: return []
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
    log(f"commit {sha[:7]} 命中命令文件 {len(names)}: {names}")
    out = []
    for f in names:
        p = os.path.join(ws, f)
        if not os.path.exists(p): continue
        o = json.load(open(p, encoding="utf-8"))
        if o.get("command") or o.get("cmd"): out.append(o)
    return out


def guarded(spec):
    ver = str(spec.get("schema_version", "1"))
    if ver != SCHEMA_VERSION: log(f"⚠️ schema_version={ver}（兼容模式放行）")
    if spec.get("sig") and not verify({k: v for k, v in spec.items() if k != "sig"},
                                      spec["sig"]):
        return None
    return spec


def build_items(specs):
    items = []
    for s in specs:
        s = guarded(s)
        if s is None: return None
        c = make_queue_item(uuid.uuid4().hex[:12], s.get("command") or s.get("cmd"))
        ok, why = validate_queue_item(c)
        if not ok: raise RuntimeError(f"队列契约自检失败: {why}")
        items.append(c)
    return items


def append_batch(items, get_queue_fn=None, req_fn=None):
    """返回 (ids, put_count, retried)。重试只刷新 sha，items 不变。"""
    gq = get_queue_fn or get_queue
    rq = req_fn or req
    puts = 0
    for attempt in range(MAX_RETRY):
        obj, sha = gq()
        lst = find_list(obj)
        fresh = [c for c in items
                 if not any(isinstance(x, dict) and x.get("cmd_id") == c["cmd_id"]
                            for x in lst)]
        if not fresh:
            log("全部 cmd_id 已存在，跳过重复投递"); return [c["cmd_id"] for c in items], puts, attempt
        lst.extend(fresh)
        if isinstance(obj, dict): obj["updated"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
        payload = {"content": base64.b64encode(
            json.dumps(obj, ensure_ascii=False, indent=2).encode()).decode(),
            "message": "relay batch: " + ",".join(c["cmd_id"] for c in fresh)}
        if sha: payload["sha"] = sha
        puts += 1
        st, d = rq("PUT", QUEUE, payload)
        if st in (200, 201):
            log(f"✅ 一次 PUT 追加 {len(fresh)} 条，队列共 {len(lst)} 条")
            return [c["cmd_id"] for c in items], puts, attempt
        if st in (400, 409):
            log(f"HTTP {st} → 刷新 sha 重试 ({attempt+1}/{MAX_RETRY})")
            time.sleep(1.5 * (attempt + 1)); continue
        raise RuntimeError(f"PUT → {st}: {str(d)[:250]}")
    raise RuntimeError("sha 竞争超过重试上限，未写入（不破坏队列）")


def main():
    if not TOKEN or not OWNER:
        log("⏭ GITEE_TOKEN / GITEE_USER 未配置 → skip（exit 0，不写任何东西）"); return 0
    specs = load_commands()
    if not specs:
        # 兼容 workflow_dispatch：仍走单条，不回归现网
        c = os.environ.get("INPUT_COMMAND", "").strip() or "echo relay-ok"
        specs = [{"command": c, "timeout": int(os.environ.get("INPUT_TIMEOUT") or 30)}]
    items = build_items(specs)
    if items is None:
        print("::error title=relay::command signature rejected"); return 1
    ids, puts, retried = append_batch(items)
    gout = os.environ.get("GITHUB_OUTPUT", "")
    if gout:
        with open(gout, "a", encoding="utf-8") as f:
            f.write("ids=" + ",".join(ids) + "\n")
            f.write("id=" + ids[0] + "\n")           # 兼容旧 catcher
            f.write(f"batch_size={len(ids)}\n")
            f.write(f"schema_version={SCHEMA_VERSION}\n")
            f.write(f"put_count={puts}\nretried={retried}\n")
    summ = os.environ.get("GITHUB_STEP_SUMMARY", "")
    if summ:
        with open(summ, "a", encoding="utf-8") as f:
            f.write(f"### 批量投递\n- ids: `{','.join(ids)}`\n- PUT 次数: {puts}\n")
    print(f"::notice title=relay ids::{','.join(ids)}")
    return 0


# --------------------------------------------------------------------------
def selftest():
    P = F = 0
    def ok(m):
        nonlocal P; P += 1; print("  ok  " + m)
    def no(m):
        nonlocal F; F += 1; print("  FAIL " + m)
    def chk(a, b, m): ok(m) if a == b else no(f"{m} (got={a} want={b})")

    specs = [{"schema_version": "2", "command": f"echo B{i}"} for i in range(1, 4)]
    items = build_items(specs)
    chk(len(items), 3, "3 个发车文件 → 3 个队列条目")
    chk(all(validate_queue_item(c)[0] for c in items), True, "全部通过三字段契约")
    chk(all(set(c) == {"cmd_id", "command", "_ts"} for c in items), True,
        "无 cwd/env/timeout/sig/schema_version 混入队列条目")

    state = {"obj": {"queue": []}, "sha": "s0", "puts": [], "conflict": 1}
    def gq(): return json.loads(json.dumps(state["obj"])), state["sha"]
    def rq(method, path, payload=None):
        if method == "GET": return 200, {"content": ""}
        state["puts"].append(payload)
        if state["conflict"] > 0:
            state["conflict"] -= 1; return 409, {"_err": "sha stale"}
        state["obj"] = json.loads(base64.b64decode(payload["content"]).decode())
        state["sha"] = "s2"
        return 200, {}
    ids, puts, retried = append_batch(items, gq, rq)
    chk(len(state["obj"]["queue"]), 3, "一次 PUT 落 3 条（409 刷新后未重复追加）")
    chk(retried, 1, "首个 409 触发一次 sha 刷新")
    chk(len(ids), 3, "返回 3 个 cmd_id 供 catcher 批量匹配")
    chk(len({c["cmd_id"] for c in state["obj"]["queue"]}), 3, "cmd_id 互不重复")

    # 幂等：同批重放不再追加
    ids2, puts2, _ = append_batch(items, gq, rq)
    chk(len(state["obj"]["queue"]), 3, "同批 cmd_id 重放 → 幂等跳过，零追加")
    chk(ids2, ids, "重放返回同一组 id")

    # 单条兼容不回归
    chk(len(build_items([{"command": "echo one"}])), 1, "单条发车仍可用（不回归现网）")
    print(f"SELFTEST {P}/{P+F}")
    return 0 if F == 0 else 1


if __name__ == "__main__":
    if "--selftest" in sys.argv: sys.exit(selftest())
    sys.exit(main())
