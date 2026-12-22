#!/usr/bin/env python3
"""GitHub Actions 侧：把命令追加到 Gitee 的 runner_queue.json（兜底链路生产者）。"""
import base64, json, os, sys, time, urllib.request, uuid

TOKEN = os.environ["GITEE_TOKEN"]
OWNER = os.environ.get("GITEE_USER", "wagziqag")
REPO = "phone-automation-system"
BASE = f"https://gitee.com/api/v5/repos/{OWNER}/{REPO}/contents"
PATH = "runner_queue.json"


def _req(url, data=None, method="GET"):
    body = json.dumps(data).encode() if data is not None else None
    req = urllib.request.Request(url, data=body, method=method,
                                 headers={"Content-Type": "application/json"})
    return urllib.request.urlopen(req, timeout=30).read().decode("utf-8", "replace")


def get_file():
    try:
        j = json.loads(_req(f"{BASE}/{PATH}?access_token={TOKEN}&ref=master"))
        return json.loads(base64.b64decode(j["content"]).decode("utf-8", "replace")), j["sha"]
    except Exception:
        return {"queue": []}, None


def main():
    cmd = os.environ.get("CMD") or " ".join(sys.argv[1:])
    timeout = int(os.environ.get("TMO", "120"))
    if not cmd.strip():
        print("no command"); return 2
    data, sha = get_file()
    cid = uuid.uuid4().hex[:12]
    data.setdefault("queue", []).append({
        "cmd_id": cid, "command": cmd, "timeout": timeout,
        "lane": "runner", "source": "github-actions",
        "created_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
    })
    body = {"access_token": TOKEN, "content": base64.b64encode(
        json.dumps(data, ensure_ascii=False).encode()).decode(),
        "message": f"runner enqueue {cid}", "branch": "master"}
    if sha:
        body["sha"] = sha
    _req(f"{BASE}/{PATH}", body, "PUT" if sha else "POST")
    print(f"enqueued {cid}: {cmd[:80]}")
    return 0


sys.exit(main())
