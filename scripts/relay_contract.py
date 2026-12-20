#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
relay_contract.py — 元宝⇄GitHub⇄Gitee⇄MI9 消息总线的单一契约真源。

被 gitee_relay.py / await_result.py / publish_receipt.py / yuanbao_client.py
以及 MI9 侧 mi9/4py_patch.py 共同引用，避免"字段靠口头约定"的漂移。

★ 铁律（2026-12-20 实测）：
  Gitee cmd_queue.json 的条目只能是三字段 cmd_id / command / _ts。
  多写 cwd/env/timeout/output_format/schema_version/sig 的条目会被 4.py
  静默滞留、不报错、不回执。所以版本、TTL、签名一律放：
    - GitHub commands/*.json（发车侧）
    - Gitee receipts/<cmd_id>.json（单文件回执，4.py 补丁写）
    - GitHub receipts/ 与 dead_letter/（回程侧）
  绝不进 cmd_queue.json 条目。
"""
import os, json, hmac, hashlib, time

SCHEMA_VERSION = "2"
DEFAULT_TTL_SECONDS = 1800          # 30 分钟，超过则消费侧跳过并回 expired
DEFAULT_CWD = "/data/data/com.termux/files/home/phone-automation-system"

# 终态枚举：从原来只有 ok / timeout 扩到可诊断的六态
STATUS_OK = "ok"
STATUS_ERROR = "error"              # 执行了但 rc != 0
STATUS_TIMEOUT = "timeout"          # 等到宽限期结束仍无回执
STATUS_EXPIRED = "expired"          # 消费侧发现 _ts 超 TTL，主动跳过
STATUS_SCHEMA_ERROR = "schema_error"
STATUS_DEDUP_SKIPPED = "dedup_skipped"
TERMINAL_STATUSES = (STATUS_OK, STATUS_ERROR, STATUS_TIMEOUT,
                     STATUS_EXPIRED, STATUS_SCHEMA_ERROR, STATUS_DEDUP_SKIPPED)

# 只这三字段，顺序也固定，便于 4.py 的 cmd_hash 稳定
QUEUE_ITEM_FIELDS = ("cmd_id", "command", "_ts")


def now_iso():
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def hmac_key():
    """可选签名密钥；为空 = 验签关闭（兼容现网）。"""
    return os.environ.get("RELAY_HMAC_KEY", "")


def sign(payload: dict) -> str:
    """对规范化 JSON 做 HMAC-SHA256，返回 hex。空密钥返回空串。"""
    k = hmac_key()
    if not k:
        return ""
    raw = json.dumps(payload, sort_keys=True, separators=(",", ":"),
                     ensure_ascii=False).encode()
    return hmac.new(k.encode(), raw, hashlib.sha256).hexdigest()


def verify(payload: dict, sig: str) -> bool:
    """验签。未配密钥 → 直接放行（渐进启用，不破坏现网）。"""
    if not hmac_key():
        return True
    if not sig:
        return False
    body = {k: v for k, v in payload.items() if k != "sig"}
    return hmac.compare_digest(sign(body), sig)


def make_command(command, *, cwd=None, env=None, timeout=30,
                 output_format="text", requested_by="yuanbao"):
    """GitHub commands/*.json 的发车对象（可带版本与签名，队列条目不可带）。"""
    obj = {
        "schema_version": SCHEMA_VERSION,
        "command": command,
        "cmd": command,
        "cwd": cwd or DEFAULT_CWD,
        "env": env or {},
        "timeout": int(timeout),
        "output_format": output_format,
        "requested_by": requested_by,
        "requested_at": now_iso(),
    }
    s = sign(obj)
    if s:
        obj["sig"] = s
    return obj


def make_queue_item(cmd_id, command, ts=None):
    """★ 唯一允许构造 cmd_queue.json 条目的地方。多一个字段都不行。"""
    return {
        "cmd_id": str(cmd_id),
        "command": str(command),
        "_ts": str(ts if ts is not None else int(time.time())),
    }


def validate_queue_item(item):
    """消费侧格式校验：未知字段 → schema_error 而不是静默滞留。"""
    if not isinstance(item, dict):
        return False, "item_not_dict"
    missing = [f for f in QUEUE_ITEM_FIELDS if f not in item]
    if missing:
        return False, "missing:" + ",".join(missing)
    extra = [k for k in item if k not in QUEUE_ITEM_FIELDS]
    if extra:
        return False, "unexpected:" + ",".join(sorted(extra))
    if not item["cmd_id"] or not item["command"]:
        return False, "empty_field"
    return True, "ok"


def is_expired(item, ttl=None, now=None):
    """TTL 判断在消费侧做，用现成的 _ts，不需要改队列条目格式。"""
    ttl = int(ttl if ttl is not None else
              os.environ.get("RELAY_TTL_SECONDS", DEFAULT_TTL_SECONDS))
    now = now if now is not None else time.time()
    try:
        ts = float(item.get("_ts", 0))
    except (TypeError, ValueError):
        return True                      # 无合法时间戳视作过期，不执行
    return (now - ts) > ttl


def make_receipt(cmd_id, *, rc="", stdout="", stderr="", status=STATUS_OK,
                 reason="", schema_version=SCHEMA_VERSION, extra=None):
    """单文件回执（Gitee receipts/<cmd_id>.json 与 GitHub receipts/ 通用形状）。"""
    obj = {
        "schema_version": schema_version,
        "id": str(cmd_id),
        "cmd_id": str(cmd_id),
        "status": status,
        "exit_code": str(rc),
        "output": str(stdout)[:4000],
        "output_b64": __import__("base64").b64encode(
            str(stdout).encode("utf-8", "replace")).decode(),
        "stderr": str(stderr)[:1000],
        "reason": reason,
        "received_at": now_iso(),
        "source": "mi9:4.py → gitee:receipts/<id>.json → github:receipts",
    }
    if extra:
        obj.update(extra)
    s = sign(obj)
    if s:
        obj["sig"] = s
    return obj


def normalize_receipt(r):
    """把 4.py 方言 / 单文件方言 / 旧列表方言统一成元宝侧收据字段。"""
    if not isinstance(r, dict):
        return {"status": STATUS_SCHEMA_ERROR, "reason": "receipt_not_dict",
                "exit_code": "", "output": "", "stderr": ""}
    out = r.get("stdout", r.get("output", ""))
    if r.get("base64") or r.get("output_format") == "base64":
        try:
            out = __import__("base64").b64decode(out).decode("utf-8", "replace")
        except Exception:
            pass
    rc = str(r.get("rc", r.get("exit_code", r.get("returncode", ""))))
    status = r.get("status") or ""
    if not status:
        try:
            status = STATUS_OK if int(rc) == 0 else STATUS_ERROR
        except (TypeError, ValueError):
            status = STATUS_OK if out else STATUS_TIMEOUT
    return {
        "schema_version": r.get("schema_version", "1"),
        "id": r.get("cmd_id", r.get("id", r.get("attempt_id", ""))),
        "status": status if status in TERMINAL_STATUSES else STATUS_ERROR,
        "reason": r.get("reason", ""),
        "exit_code": rc,
        "output": str(out)[:4000],
        "output_b64": __import__("base64").b64encode(
            str(out).encode("utf-8", "replace")).decode(),
        "stderr": str(r.get("stderr", ""))[:1000],
        "received_at": r.get("received_at", r.get("timestamp", now_iso())),
        "source": r.get("source", "gitee → github:receipts"),
    }


def verify_receipt(r):
    """单文件回执验签（无密钥时放行）。"""
    if not isinstance(r, dict):
        return False
    return verify({k: v for k, v in r.items() if k != "sig"}, r.get("sig", ""))
