#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
await_result.py — 在 GitHub runner 上等 MI9 回执，归一化后写 GITHUB_OUTPUT。

v2 补全（相对 v1）：
  1. 优先读 Gitee receipts/<cmd_id>.json 单文件 → 绕开 result_queue.json 只留 10 条被裁剪
  2. 回落 result_queue.json 列表（保留现网已打通的路径，绝不回归）
  3. 单文件回执可选 HMAC 验签；验签失败 → schema_error 而非当成成功
  4. status / reason / schema_version 一并输出，让元宝侧区分"执行失败"与"没执行"
  5. 超时输出 status=timeout + reason，由 publish_receipt 落 dead_letter/

退出码: 0=拿到结果 / 0=缺 secret 或超时(只 warn，不判 fail，避免误报)
"""
import os, sys, json, base64, time, urllib.request, urllib.error
from relay_contract import (normalize_receipt, verify_receipt, STATUS_TIMEOUT,
                            STATUS_SCHEMA_ERROR, SCHEMA_VERSION)

OWNER = os.environ.get("GITEE_USER", "wagziqag")
REPO = "phone-automation-system"
API = f"https://gitee.com/api/v5/repos/{OWNER}/{REPO}/contents"
RESULT = "result_queue.json"
WAIT = int(os.environ.get("RESULT_WAIT_SECONDS", "300"))
STEP = int(os.environ.get("RESULT_POLL_SECONDS", "5"))
TOKEN = ""
TARGET = ""


def log(m): print(f"[await] {m}", flush=True)


def gitee_get(path):
    """只读 GET Gitee contents 文件，返回解析后的对象；404 → None。"""
    u = f"{API}/{path}?access_token={TOKEN}"
    try:
        with urllib.request.urlopen(
                urllib.request.Request(u, headers={"User-Agent": "await-result/2.0"}),
                timeout=20) as r:
            d = json.loads(r.read().decode() or "{}")
        return json.loads(base64.b64decode(d["content"]).decode("utf-8", "replace"))
    except urllib.error.HTTPError as e:
        if e.code != 404:
            log(f"GET {path} → HTTP {e.code}")
        return None
    except Exception as e:
        log(f"GET {path} → {str(e)[:120]}")
        return None


def items_of(obj):
    if isinstance(obj, list): return obj
    if isinstance(obj, dict):
        for k in ("results", "items", "queue", "commands"):
            if isinstance(obj.get(k), list): return obj[k]
        for v in obj.values():
            if isinstance(v, list): return v
    return []


def look_once():
    """一次观测：单文件优先，回落列表。返回 normalize 后的收据或 None。"""
    # ① 单文件回执（4.py 补丁写，永不被 10 条上限裁剪）
    one = gitee_get(f"receipts/{TARGET}.json")
    # 防御：某些 Contents API 对缺失路径返回非标准 dict，需校验回执特征
    if isinstance(one, dict) and ("__error" in one or not one.get("status")):
        one = None
    if isinstance(one, dict):
        if not verify_receipt(one):
            r = normalize_receipt(one)
            r.update({"status": STATUS_SCHEMA_ERROR,
                      "reason": "receipt_signature_invalid"})
            log("❌ 单文件回执验签失败"); return r
        log(f"✅ 命中单文件回执 receipts/{TARGET}.json")
        return normalize_receipt(one)
    # ② 回落：result_queue.json 列表（现网路径）
    its = items_of(gitee_get(RESULT))
    hit = [x for x in its if isinstance(x, dict) and
           (x.get("cmd_id") == TARGET or x.get("id") == TARGET
            or x.get("attempt_id") == TARGET)]
    if hit:
        log(f"✅ 命中列表回执 result_queue.json")
        return normalize_receipt(hit[-1])
    return None


def write_out(rec):
    """把归一化收据写进 Step Summary + GITHUB_OUTPUT。"""
    out = rec.get("output", "")
    rc = rec.get("exit_code", "")
    st = rec.get("status", STATUS_TIMEOUT)
    reason = rec.get("reason", "")
    ok = st != STATUS_TIMEOUT
    if ok:
        text = (f"### ✅ MI9 回执\n- id: `{TARGET}`\n- status: `{st}`\n"
                f"- exit_code: `{rc}`\n- reason: `{reason}`\n"
                f"- output:\n```\n{str(out)[:4000]}\n```\n")
    else:
        text = (f"### ⏳ 未拿到回执\n- id: `{TARGET}`\n- 等待 {WAIT}s 超时"
                f"（catcher 已先行捕获 {os.environ.get('CATCH_WAIT_SECONDS','260')}s）\n"
                f"- 可能原因：回执被 10 条上限裁剪 / 命令滞留 / MI9 未在线\n"
                f"- 查 `diagnostics/catcher.json` 与 `dead_letter/`\n")
    summary = os.environ.get("GITHUB_STEP_SUMMARY", "")
    if summary:
        with open(summary, "a", encoding="utf-8") as f: f.write(text)
    gout = os.environ.get("GITHUB_OUTPUT", "")
    if gout:
        b64 = base64.b64encode(out.encode("utf-8", "replace")).decode()
        with open(gout, "a", encoding="utf-8") as f:
            f.write(f"exit_code={rc}\noutput_b64={b64}\n"
                    f"status={st}\nreason={reason}\n"
                    f"schema_version={rec.get('schema_version', SCHEMA_VERSION)}\n")
    if rec.get("stderr"): log("stderr: " + str(rec["stderr"])[:300])
    return ok


def main():
    global TOKEN, TARGET
    TOKEN = os.environ.get("GITEE_TOKEN", "")
    TARGET = os.environ.get("RELAY_ID", "")
    if not TOKEN or not TARGET:
        log("⏭ 缺 GITEE_TOKEN 或 RELAY_ID → skip（不判失败）"); return 0
    deadline = time.time() + WAIT
    seen = 0
    while time.time() < deadline:
        rec = look_once()
        if rec:
            write_out(rec)
            log(f"命中 id={TARGET} status={rec.get('status')} exit={rec.get('exit_code')}")
            print(f"::notice title=mi9 result::{rec.get('status')} id={TARGET}")
            return 0
        obj = gitee_get(RESULT)
        n = len(items_of(obj))
        if n != seen:
            log(f"回执条数 {n}（单文件 receipts/{TARGET}.json 尚未出现）"); seen = n
        time.sleep(STEP)
    write_out({"status": STATUS_TIMEOUT, "reason": "receipt_missing_or_trimmed",
               "exit_code": "", "output": "", "schema_version": SCHEMA_VERSION})
    log(f"等待 {WAIT}s 未命中（不判失败，死信留档）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
