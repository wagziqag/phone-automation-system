#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
gitee_phone_control.py — 手机远程控制一体化工具 v44 (精简版)
整合: 4.py (Gitee队列+MCP+局域网+去重+交互菜单) + 4s.py (中转/cwd/env/base64) + 记忆系统
核心: Gitee 队列轮询执行 + 结果回传(云端10条) + 中转文件修复 + AutoBuild 自动编译 + 单文件自包含
"""
import os, sys, json, base64, time, subprocess, hashlib, re, logging, uuid, hmac
import threading, http.server, socketserver, argparse, queue, select, traceback
import urllib.request, urllib.error, random
from datetime import datetime, timedelta, timezone
from typing import Optional, Any, List, Dict
from types import SimpleNamespace


def _utcnow_naive():
    return datetime.now(timezone.utc).replace(tzinfo=None)


# ==================== 日志 ====================
logger = logging.getLogger("poller")
logger.setLevel(logging.INFO)
_h = logging.StreamHandler(sys.stdout)
_h.setFormatter(logging.Formatter('%(asctime)s [%(levelname)s] %(message)s'))
logger.addHandler(_h)

# ==================== 配置 ====================
TOKEN = os.environ.get("GITEE_TOKEN", "")
OWNER = os.environ.get("GITEE_USER", "wagziqag")
REPO = "phone-automation-system"
API_BASE = f"https://gitee.com/api/v5/repos/{OWNER}/{REPO}/contents"
_USE_ACCESS_TOKEN_PARAM = os.environ.get("GITEE_USE_TOKEN_PARAM", "true").lower() == "true"
PROJECT_DIR = os.environ.get("PHONE_PROJECT_DIR", "/data/data/com.termux/files/home/phone-automation-system")
HOME_DIR = "/data/data/com.termux/files/home"
TRANSIT_DIR = os.environ.get("TRANSIT_DIR", "transit")
TRANSIT_TTL_HOURS = int(os.environ.get("TRANSIT_TTL_HOURS", "12"))
MEMORY_DIR = os.environ.get("MEMORY_DIR", os.path.join(HOME_DIR, ".memory"))
MEMORY_MAX_RESULTS_CLOUD = 10
MEMORY_COMPARE_WINDOW = 6
MEMORY_SNAPSHOT_INTERVAL = 300
MEMORY_CHECKPOINT_INTERVAL = 30
WEBHOOK_HOST = "0.0.0.0"
WEBHOOK_PORT = int(os.environ.get("WEBHOOK_PORT", "9879"))
LAN_SERVER_PORT = int(os.environ.get("LAN_SERVER_PORT", "9880"))
MCP_SSH_HOST = os.environ.get("MCP_SSH_HOST", "u0_aXXX@192.168.1.100")
MCP_SSH_PORT = os.environ.get("MCP_SSH_PORT", "8022")
MCP_CMD = os.environ.get("MCP_CMD", "python /data/data/com.termux/files/home/phone-automation-system/mcp_server.py")

PROCESSED_FILE = os.path.join(HOME_DIR, ".poller_processed.json")
PERSISTENT_PROCESSED_FILE = os.path.join(HOME_DIR, "processed_persistent.json")
LOCAL_RESULT_FILE = os.path.join(HOME_DIR, "result_queue_local.json")
EXECUTION_LOG_FILE = os.path.join(HOME_DIR, "execution_log.json")
EXECUTION_LOG_BRIEF_FILE = os.path.join(HOME_DIR, "execution_log_brief.json")
TRANSIT_PROCESSED_FILE = os.path.join(HOME_DIR, ".transit_processed.json")
LOCK_FILE = os.path.join(HOME_DIR, ".poller.lock")
LOG_FILE = os.path.join(PROJECT_DIR, "poller.log")
EXECUTION_LOG_MAX = 5000

LAN_TARGET_IP = os.environ.get("LAN_TARGET_IP", "")
AUTO_PUSH_LAN = os.environ.get("AUTO_PUSH_LAN", "false").lower() == "true"
MIN_INTERVAL = 3.0
MAX_INTERVAL = 60.0
POLL_INTERVAL = 5.0
VERSION = "v48.1"
MAX_RETRIES = 3
MAX_CMD_TIMEOUT = int(os.environ.get("MAX_CMD_TIMEOUT", "1200"))
MAX_RESULTS = 50
KEEP_LATEST = 20
MAX_PROCESSED = 2000
OUTPUT_MAX_LEN = 4000
OUTPUT_MAX = 500000
STDERR_MAX = 5000
MAX_CONSECUTIVE_FAILURES = int(os.environ.get("MAX_CONSECUTIVE_FAILURES", "3"))
AUTO_REPAIR_RESULTS = os.environ.get("AUTO_REPAIR_RESULTS", "true").lower() == "true"
GITEE_BACKUP_ENABLED = os.environ.get("GITEE_BACKUP_ENABLED", "true").lower() == "true"
LAN_AUTH_TOKEN = os.environ.get("LAN_AUTH_TOKEN", "")
LAN_ALLOWED_IPS = set(ip.strip() for ip in os.environ.get("LAN_ALLOWED_IPS", "").split(",") if ip.strip())
# v48: token 支持文件回退，避免 keeper/systemd 未继承 env 时鉴权空转成完全放行
LAN_TOKEN_FILE = os.environ.get("LAN_TOKEN_FILE", os.path.expanduser("~/.marvis_lan_token"))
if not LAN_AUTH_TOKEN:
    try:
        with open(LAN_TOKEN_FILE) as _tf:
            LAN_AUTH_TOKEN = _tf.read().strip()
    except Exception:
        pass
LAN_REQUIRE_AUTH = os.environ.get("LAN_REQUIRE_AUTH", "true").lower() not in ("0", "false", "no", "off")
LAN_DEDUP_DEFAULT = os.environ.get("LAN_DEDUP", "false").lower() == "true"
QUEUE_PATH = "cmd_queue.json"
RESULT_PATH = "result_queue.json"
# ===== relay completion v2 (inline, arbiter-aware) begin =====
RECEIPT_DIR = "receipts"
RECEIPT_TTL_SECONDS = int(os.environ.get("RELAY_TTL_SECONDS", "1800"))
RELAY_HMAC_KEY = os.environ.get("RELAY_HMAC_KEY", "")
RELAY_SCHEMA_VERSION = "2"
RELAY_ACK_MAX_ATTEMPTS = 3
_receipt_queue = queue.Queue(maxsize=200)
_relay_acked = set()
_relay_acked_lock = threading.Lock()
_receipt_attempts = {}
# ===== relay completion v2 (inline) constants end =====

try:
    import requests
    from requests.adapters import HTTPAdapter
    from urllib3.util.retry import Retry
    HAS_REQUESTS = True
except ImportError:
    requests = None
    HAS_REQUESTS = False

try:
    os.makedirs(os.path.dirname(LOG_FILE) or ".", exist_ok=True)
    _fh = logging.FileHandler(LOG_FILE)
    _fh.setFormatter(logging.Formatter('%(asctime)s [%(levelname)s] %(message)s'))
    logger.addHandler(_fh)
except Exception:
    pass


def log(msg):
    print(f'[{time.strftime("%H:%M:%S")}] {msg}', flush=True)


# ==================== 去重管理中心 ====================
class DedupConfig:
    MODES = ("on", "off", "auto")

    def __init__(self):
        self.global_mode = os.environ.get("DEDUP_MODE", "on").lower()
        if self.global_mode not in self.MODES:
            self.global_mode = "on"
        self.granularity = os.environ.get("DEDUP_GRANULARITY", "strict").lower()
        if self.granularity not in ("strict", "loose"):
            self.granularity = "strict"
        self._overrides = {
            "gitee_queue": self._env_bool("GITEE_QUEUE_DEDUP", None),
            "lan_receive": self._env_bool("LAN_RECEIVE_DEDUP", None),
            "exec_log": self._env_bool("EXEC_LOG_DEDUP", None),
            "push_record": self._env_bool("PUSH_RECORD_DEDUP", None),
            "transit": self._env_bool("TRANSIT_DEDUP", None),
        }

    def _env_bool(self, key, default):
        val = os.environ.get(key, "").lower()
        if val in ("1", "true", "yes", "on"):
            return True
        if val in ("0", "false", "no", "off"):
            return False
        return default

    def is_on(self, category="global"):
        if category in self._overrides and self._overrides[category] is not None:
            return self._overrides[category]
        if self.global_mode == "on":
            return True
        if self.global_mode == "off":
            return False
        return category == "gitee_queue"

    def set_mode(self, mode):
        if mode in self.MODES:
            self.global_mode = mode
            logger.info(f"去重全局模式 -> {mode}")

    def set_granularity(self, gran):
        if gran in ("strict", "loose"):
            self.granularity = gran
            logger.info(f"去重粒度 -> {gran}")

    def set_category(self, category, state):
        if category not in self._overrides:
            logger.warning(f"未知类别: {category}")
            return
        if state in ("on", "true", "1"):
            self._overrides[category] = True
        elif state in ("off", "false", "0"):
            self._overrides[category] = False
        else:
            self._overrides[category] = None
        logger.info(f"{category} 去重 -> {self._overrides[category]}")

    def status(self):
        return {
            "global_mode": self.global_mode, "granularity": self.granularity,
            "gitee_queue": "on" if self.is_on("gitee_queue") else "off",
            "lan_receive": "on" if self.is_on("lan_receive") else "off",
            "exec_log": "on" if self.is_on("exec_log") else "off",
            "push_record": "on" if self.is_on("push_record") else "off",
            "transit": "on" if self.is_on("transit") else "off",
        }

    def cmd_hash(self, cmd):
        cmd = cmd or {}
        if self.granularity == "loose":
            key = str(cmd.get("command", cmd.get("cmd", ""))).strip()
        else:
            c = cmd.copy()
            if "cmd" in c and "command" not in c:
                c["command"] = c.pop("cmd")
            key = json.dumps(c, sort_keys=True, ensure_ascii=False)
        return hashlib.md5(key.encode()).hexdigest()


dedup_config = DedupConfig()

# ==================== HTTP 后端适配 (requests 优先 / urllib 降级) ====================
_session = None
_result_failure_count = 0


def get_session():
    global _session
    if not HAS_REQUESTS:
        return None
    if _session is None:
        _session = requests.Session()
        if TOKEN:
            _session.headers.update({"Authorization": f"token {TOKEN}"})
        _session.mount("https://", HTTPAdapter(
            pool_connections=5, pool_maxsize=10,
            max_retries=Retry(total=2, backoff_factor=0.3, status_forcelist=[429, 500, 502, 503])))
    return _session


def _build_url(path):
    url = f"{API_BASE}/{path}"
    if TOKEN and _USE_ACCESS_TOKEN_PARAM:
        sep = "&" if "?" in url else "?"
        url = f"{url}{sep}access_token={TOKEN}"
    return url


def exponential_backoff(attempt, base=2.0, max_delay=60.0):
    exp = min(base * (2 ** attempt), max_delay)
    return exp * (0.75 + random.random() * 0.5)


def _make_resp(r, url, etag=False):
    """统一 urllib 响应包装为类 requests 对象"""
    class _Resp:
        status_code = r.status
        text = r.read().decode('utf-8', errors='replace')
        headers = {}

        def json(self):
            return json.loads(self.text) if self.text else {}

        def raise_for_status(self):
            if self.status_code >= 400:
                raise urllib.error.HTTPError(url, self.status_code, self.text, {}, None)

    resp = _Resp()
    if etag:
        for k, v in r.headers.items():
            resp.headers[k] = v
            if k.lower() == 'etag':
                resp.headers['ETag'] = v
    return resp


def _api_get(url, headers):
    if HAS_REQUESTS:
        return get_session().get(url, headers=headers, timeout=10)
    try:
        return _make_resp(urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=10), url, etag=True)
    except urllib.error.HTTPError as he:
        if he.code == 304:
            class _Resp304:
                status_code = 304
                text = ""
                headers = {}

                def json(self):
                    return {}

                def raise_for_status(self):
                    return None
            return _Resp304()
        raise


def _api_put(url, payload):
    if HAS_REQUESTS:
        return get_session().put(url, json=payload, timeout=10)
    data = json.dumps(payload).encode()
    req = urllib.request.Request(url, data=data, headers={'Content-Type': 'application/json'}, method='PUT')
    return _make_resp(urllib.request.urlopen(req, timeout=15), url)


def _api_post(url, payload):
    """Gitee 创建文件: POST /contents/{path}（文件不存在时使用，避免 PUT 400）。"""
    if HAS_REQUESTS:
        return get_session().post(url, json=payload, timeout=15)
    data = json.dumps(payload).encode()
    req = urllib.request.Request(url, data=data, headers={'Content-Type': 'application/json'}, method='POST')
    return _make_resp(urllib.request.urlopen(req, timeout=15), url)


def _api_delete(url, payload=None):
    if HAS_REQUESTS:
        return get_session().delete(url, params=payload or {}, timeout=10)
    if payload:
        data = json.dumps(payload).encode()
        req = urllib.request.Request(url, data=data, headers={'Content-Type': 'application/json'}, method='DELETE')
    else:
        req = urllib.request.Request(url, method='DELETE')
    if TOKEN:
        req.add_header('Authorization', f'token {TOKEN}')
    return _make_resp(urllib.request.urlopen(req, timeout=10), url)


def api_get_file(path, etag=None):
    """获取 Gitee 文件内容，返回 (data, sha, etag)。兼容 list 格式并自动修复。"""
    global _result_failure_count
    url = _build_url(path)
    headers = {}
    if etag:
        headers["If-None-Match"] = etag
    for attempt in range(MAX_RETRIES):
        try:
            resp = _api_get(url, headers)
            if resp.status_code == 304:
                return None, None, etag
            if resp.status_code == 404:
                _result_failure_count = 0
                raise FileNotFoundError(f"{path} not found")
            if resp.status_code == 405:
                raise ValueError(f"GET {path}: 405 Method Not Allowed")
            if resp.status_code == 400:
                _result_failure_count += 1
                if AUTO_REPAIR_RESULTS and _result_failure_count >= MAX_CONSECUTIVE_FAILURES:
                    try:
                        _repair_file_auto(path, f"400_error on {path}")
                    except Exception:
                        pass
                raise ValueError(f"GET {path}: 400 Bad Request")
            resp.raise_for_status()
            data = resp.json()
            if isinstance(data, list):
                if not data:
                    _result_failure_count = 0
                    raise FileNotFoundError(f"{path} not found (empty list)")
                logger.warning(f"{path} 是 list({len(data)}项)，自动包装为 dict")
                wrapped = {"results": data, "updated": "", "_auto_fixed": True}
                try:
                    api_put_file(path, wrapped, None, f"auto-fix: list->dict ({len(data)} items)")
                except Exception as fe:
                    logger.warning(f"修复写回失败: {fe}")
                return wrapped, None, resp.headers.get("ETag")
            content = _decode_content(data)
            _result_failure_count = 0
            return content, data.get("sha"), resp.headers.get("ETag")
        except (urllib.error.URLError, urllib.error.HTTPError, OSError) as e:
            if hasattr(e, 'code') and e.code == 404:
                _result_failure_count = 0
                raise FileNotFoundError(f"{path} not found")
            logger.warning(f"GET {path} attempt {attempt+1} failed: {e}")
            if attempt < MAX_RETRIES - 1:
                time.sleep(exponential_backoff(attempt))
        except (ValueError, FileNotFoundError):
            raise
        except Exception as e:
            logger.warning(f"GET {path} attempt {attempt+1} unexpected: {e}")
            if attempt < MAX_RETRIES - 1:
                time.sleep(exponential_backoff(attempt))
    _result_failure_count += 1
    raise ConnectionError(f"GET {path} failed after {MAX_RETRIES} retries")


def api_put_file(path, content, sha=None, msg=""):
    """写入 Gitee 文件。content 必须是 dict（list 自动包装）。"""
    global _result_failure_count
    if not isinstance(content, dict):
        if isinstance(content, list):
            logger.warning(f"PUT {path}: list->dict 自动包装")
            content = {"results": content, "updated": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}
        else:
            raise ValueError(f"PUT {path}: content must be dict")
    url = _build_url(path)
    payload = {"content": base64.b64encode(json.dumps(content, ensure_ascii=False, indent=2).encode()).decode(),
               "message": msg}
    if sha is not None:
        payload["sha"] = sha
    last_error = None
    for attempt in range(MAX_RETRIES):
        try:
            resp = _api_put(url, payload)
            if resp.status_code in (400, 409):
                try:
                    _, new_sha, _ = api_get_file(path)
                    if new_sha:
                        payload["sha"] = new_sha
                        resp = _api_put(url, payload)
                    else:
                        resp = _api_post(url, payload)
                except FileNotFoundError:
                    resp = _api_post(url, payload)
                except Exception:
                    pass
            if resp.status_code == 405:
                raise ValueError(f"PUT {path}: 405 Method Not Allowed")
            if resp.status_code == 400:
                _result_failure_count += 1
                if AUTO_REPAIR_RESULTS and _result_failure_count >= MAX_CONSECUTIVE_FAILURES:
                    try:
                        _repair_file_auto(path, f"400_put on {path}")
                    except Exception:
                        pass
                raise ValueError(f"PUT {path}: 400 Bad Request")
            resp.raise_for_status()
            _result_failure_count = 0
            return
        except urllib.error.HTTPError as e:
            if e.code == 400 and sha is None:
                try:
                    _, new_sha, _ = api_get_file(path)
                    if new_sha:
                        payload["sha"] = new_sha
                        resp = _api_put(url, payload)
                        resp.raise_for_status()
                        _result_failure_count = 0
                        return
                except Exception:
                    pass
                try:
                    resp = _api_post(url, payload)
                    resp.raise_for_status()
                    _result_failure_count = 0
                    return
                except Exception as pe:
                    last_error = pe
                    logger.warning(f"PUT {path} POST-create fallback failed: {pe}")
            else:
                last_error = e
                logger.warning(f"PUT {path} attempt {attempt+1} failed: {e}")
            if attempt < MAX_RETRIES - 1:
                time.sleep(exponential_backoff(attempt))
        except (urllib.error.URLError, OSError) as e:
            last_error = e
            logger.warning(f"PUT {path} attempt {attempt+1} failed: {e}")
            if attempt < MAX_RETRIES - 1:
                time.sleep(exponential_backoff(attempt))
        except ValueError:
            raise
    _result_failure_count += 1
    raise ConnectionError(f"PUT {path} failed: {last_error}")


def api_delete_file(path, sha, msg="delete"):
    url = _build_url(path)
    payload = {"message": msg, "sha": sha}
    if TOKEN:
        payload["access_token"] = TOKEN
    for attempt in range(MAX_RETRIES):
        try:
            resp = _api_delete(url, payload if TOKEN else None)
            if resp.status_code in (200, 404):
                return
            resp.raise_for_status()
            return
        except Exception as e:
            logger.warning(f"DELETE {path} attempt {attempt+1}: {e}")
            if attempt < MAX_RETRIES - 1:
                time.sleep(exponential_backoff(attempt))
    logger.warning(f"DELETE {path} 最终失败")


def _decode_content(data):
    if not isinstance(data, dict):
        return {}
    raw_b64 = data.get("content", "")
    if not raw_b64:
        return {}
    try:
        decoded = base64.b64decode(raw_b64).decode("utf-8", errors="replace")
        if decoded.strip() == "":
            return {}
        return json.loads(decoded)
    except (json.JSONDecodeError, ValueError) as e:
        logger.warning(f"内容JSON解析失败 ({e})，视为空")
        return {}


def _repair_file_auto(path, reason=""):
    global _result_failure_count
    logger.warning(f"触发自动修复 {path} ({reason})")
    try:
        old_content = None
        old_sha = None
        try:
            old_content, old_sha, _ = api_get_file(path)
        except Exception:
            pass
        if old_content is not None:
            try:
                backup_path = os.path.join(HOME_DIR, f".repair_backup_{path.replace('/', '_')}.json")
                with open(backup_path, "w") as f:
                    json.dump(old_content, f, ensure_ascii=False, indent=2)
                logger.info(f"自动修复前已备份旧数据 -> {backup_path}")
            except Exception as be:
                logger.warning(f"备份失败: {be}")
        empty = {"results": [], "updated": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}
        api_put_file(path, empty, old_sha, f"auto-repair: {reason}")
        logger.info(f"{path} 已自动修复")
        _result_failure_count = 0
    except Exception as e:
        logger.error(f"自动修复 {path} 失败: {e}")
        _result_failure_count = 0


# ==================== 记忆系统 ====================
class MemoryStore:
    """持久化记忆: 快照(snapshot) + 检查点(checkpoint) + 事件流(events)，支持断点续传与失败对比。"""
    SCHEMA_VERSION = "1.0"

    def __init__(self, memory_dir=MEMORY_DIR):
        self.memory_dir = memory_dir
        self.snapshot_file = os.path.join(memory_dir, "snapshot.json")
        self.checkpoint_file = os.path.join(memory_dir, "checkpoint.json")
        self.events_file = os.path.join(memory_dir, "events.log")
        self._lock = threading.Lock()
        self._last_snapshot = time.time()
        self._last_checkpoint = time.time()
        self._last_ckpt_text = ""
        self._stats = {"total_executed": 0, "total_success": 0, "total_failed": 0,
                       "total_timeout": 0, "last_failure_reason": "", "last_failure_time": "",
                       "consecutive_failures": 0,
                       "session_start": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}
        self._init_files()

    def _init_files(self):
        os.makedirs(self.memory_dir, exist_ok=True)
        if not os.path.exists(self.events_file):
            try:
                open(self.events_file, "w").close()
            except Exception:
                pass

    def load(self) -> dict:
        with self._lock:
            snapshot = self._load_snapshot()
            checkpoint = self._load_checkpoint()
            if checkpoint:
                snapshot.update(checkpoint)
            since = snapshot.get("_last_event_id", 0)
            events = self._replay_events(since)
            for evt in events:
                self._apply_event(snapshot, evt)
            if "stats" in snapshot:
                self._stats.update(snapshot["stats"])
            logger.info(f"记忆恢复: 来源={'snapshot+events' if events else 'snapshot'} | 事件回放={len(events)}条")
            return snapshot

    def _load_snapshot(self) -> dict:
        try:
            with open(self.snapshot_file) as f:
                data = json.load(f)
            if data.get("_schema_version") != self.SCHEMA_VERSION:
                logger.warning("快照版本不匹配")
            return data
        except (FileNotFoundError, json.JSONDecodeError):
            return {"_schema_version": self.SCHEMA_VERSION, "results": [], "_last_event_id": 0}

    def _load_checkpoint(self) -> dict:
        try:
            with open(self.checkpoint_file) as f:
                return json.load(f)
        except (FileNotFoundError, json.JSONDecodeError):
            return {}

    def _replay_events(self, since_id: int) -> list:
        events = []
        try:
            with open(self.events_file) as f:
                for line in f:
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        evt = json.loads(line)
                        if evt.get("id", 0) > since_id:
                            events.append(evt)
                    except json.JSONDecodeError:
                        continue
        except FileNotFoundError:
            pass
        return events

    def _apply_event(self, snapshot, evt):
        etype = evt.get("type")
        if etype == "result":
            result = evt.get("data", {})
            snapshot.setdefault("results", [])
            snapshot["results"].append(result)
            if len(snapshot["results"]) > MEMORY_MAX_RESULTS_CLOUD:
                snapshot["results"] = snapshot["results"][-MEMORY_MAX_RESULTS_CLOUD:]
            rc = result.get("rc", 0)
            self._stats["total_executed"] += 1
            if rc == 0:
                self._stats["total_success"] += 1
                self._stats["consecutive_failures"] = 0
            elif rc == -1:
                self._stats["total_timeout"] += 1
                self._stats["consecutive_failures"] += 1
                self._stats["last_failure_reason"] = "timeout"
            else:
                self._stats["total_failed"] += 1
                self._stats["consecutive_failures"] += 1
                self._stats["last_failure_reason"] = str(result.get("stderr", ""))[:100]
            self._stats["last_failure_time"] = result.get("timestamp", "")
        elif etype == "command_processed":
            snapshot.setdefault("processed_ids", set())
            snapshot["processed_ids"].add(evt.get("cmd_id", ""))
        elif etype == "transit_applied":
            snapshot.setdefault("transit_applied", [])
            snapshot["transit_applied"].append(evt.get("filename", ""))

    def record_result(self, result: dict):
        evt = {"id": int(time.time() * 1000), "ts": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
               "type": "result", "data": result}
        self._append_event(evt)
        self._apply_event({"results": []}, evt)
        self._maybe_checkpoint()

    def record_command_processed(self, cmd_id: str):
        self._append_event({"id": int(time.time() * 1000), "ts": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                            "type": "command_processed", "cmd_id": cmd_id})

    def record_transit_applied(self, filename: str, target: str):
        self._append_event({"id": int(time.time() * 1000), "ts": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                            "type": "transit_applied", "filename": filename, "target": target})

    def _append_event(self, evt):
        with self._lock:
            try:
                with open(self.events_file, "a") as f:
                    f.write(json.dumps(evt) + "\n")
            except Exception as e:
                logger.warning(f"写入事件失败: {e}")

    def _maybe_checkpoint(self):
        now = time.time()
        if now - self._last_checkpoint >= MEMORY_CHECKPOINT_INTERVAL:
            self.save_checkpoint()
        if now - self._last_snapshot >= MEMORY_SNAPSHOT_INTERVAL:
            self.save_snapshot()

    def _atomic_write(self, path, obj):
        tmp = path + ".tmp"
        os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
        with open(tmp, "w") as f:
            json.dump(obj, f, indent=2)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)

    def save_checkpoint(self):
        with self._lock:
            self._last_checkpoint = time.time()
            ckpt = {"stats": dict(self._stats), "timestamp": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}
            ckpt_text = json.dumps({"stats": ckpt["stats"]}, indent=2, sort_keys=True)
            try:
                self._atomic_write(self.checkpoint_file, ckpt)
                if ckpt_text != self._last_ckpt_text:
                    self._last_ckpt_text = ckpt_text
                    logger.info("检查点已保存")
            except Exception as e:
                logger.warning(f"检查点保存失败: {e}")
                try:
                    with open(self.checkpoint_file, "w") as f:
                        json.dump(ckpt, f, indent=2)
                except Exception as e2:
                    logger.warning(f"检查点降级写入也失败: {e2}")

    def save_snapshot(self):
        with self._lock:
            self._last_snapshot = time.time()
            snap = {"_schema_version": self.SCHEMA_VERSION, "stats": dict(self._stats),
                    "results": self._load_recent_results(),
                    "timestamp": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}
            try:
                self._atomic_write(self.snapshot_file, snap)
                logger.info(f"快照已保存 ({len(snap['results'])}条结果)")
            except Exception as e:
                logger.warning(f"快照保存失败: {e}")
                try:
                    with open(self.snapshot_file, "w") as f:
                        json.dump(snap, f, indent=2)
                except Exception as e2:
                    logger.warning(f"快照降级写入也失败: {e2}")

    def _load_recent_results(self):
        try:
            local = _load_local_results()
            return local.get("results", [])[-MEMORY_MAX_RESULTS_CLOUD:]
        except Exception:
            return []

    def get_stats(self) -> dict:
        return dict(self._stats)

    def get_recent_failures(self, window=MEMORY_COMPARE_WINDOW) -> list:
        try:
            results = _load_local_results().get("results", [])
            return [r for r in results if r.get("rc", 0) != 0][-window:]
        except Exception:
            return []

    def compare_with_queue(self, queue: list) -> dict:
        results_by_id = {str(r.get("cmd_id", ""))[:12]: r for r in _load_local_results().get("results", [])}
        pending, succeeded, failed, timed_out = [], [], [], []
        for item in queue:
            cid = _get_item_id(item)[:12]
            r = results_by_id.get(cid)
            if r is None:
                pending.append(item)
            elif r.get("rc", 0) == 0:
                succeeded.append(item)
            elif r.get("rc", 0) == -1:
                timed_out.append(item)
            else:
                failed.append(item)
        return {"pending": pending, "succeeded": succeeded, "failed": failed, "timed_out": timed_out,
                "failure_rate": (len(failed) + len(timed_out)) / max(len(queue), 1) * 100}

    def clear(self):
        for f in [self.snapshot_file, self.checkpoint_file, self.events_file]:
            try:
                if os.path.exists(f):
                    os.remove(f)
            except OSError:
                pass
        self._stats = {"total_executed": 0, "total_success": 0, "total_failed": 0, "total_timeout": 0,
                       "last_failure_reason": "", "last_failure_time": "", "consecutive_failures": 0,
                       "session_start": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}
        self._init_files()
        logger.info("记忆已清空")


memory_store = MemoryStore()

# ==================== 中转文件管理 ====================
class TransitManager:
    """云端中转: 电脑端上传修复文件 -> 手机端下载解码写入目标路径 (过期自动清理)。"""

    def __init__(self, transit_dir=TRANSIT_DIR, ttl_hours=TRANSIT_TTL_HOURS):
        self.transit_dir = transit_dir
        self.ttl_hours = ttl_hours
        self._processed = set()
        self._load_processed()

    def _transit_path(self, filename):
        return f"{self.transit_dir}/{filename}"

    def _load_processed(self):
        try:
            with open(TRANSIT_PROCESSED_FILE) as f:
                self._processed = set(json.load(f).get("ids", []))
        except Exception:
            self._processed = set()

    def _save_processed(self):
        try:
            os.makedirs(os.path.dirname(TRANSIT_PROCESSED_FILE) or ".", exist_ok=True)
            tmp = TRANSIT_PROCESSED_FILE + ".tmp"
            with open(tmp, "w") as f:
                json.dump({"ids": list(self._processed)[-500:]}, f)
            os.replace(tmp, TRANSIT_PROCESSED_FILE)
        except Exception:
            pass

    def upload_file(self, local_path, target_path_on_phone, filename=None, description=""):
        """电脑端: 上传本地文件到 Gitee 中转文件夹。"""
        if not os.path.exists(local_path):
            raise FileNotFoundError(f"本地文件不存在: {local_path}")
        if filename is None:
            filename = os.path.basename(local_path)
        with open(local_path, "rb") as f:
            raw = f.read()
        is_binary = not _is_text(raw)
        now = _utcnow_naive()
        transit_data = {
            "type": "transit_file", "version": "1.0", "filename": filename,
            "target_path": target_path_on_phone,
            "uploaded_at": now.strftime("%Y-%m-%dT%H:%M:%SZ"),
            "expires_at": (now + timedelta(hours=self.ttl_hours)).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "ttl_hours": self.ttl_hours, "size": len(raw), "is_binary": is_binary,
            "description": description,
            "transit_id": hashlib.md5(f"{filename}:{time.time()}".encode()).hexdigest()[:16],
            "content_base64": base64.b64encode(raw).decode(),
        }
        transit_filename = f"{transit_data['transit_id']}_{filename}"
        transit_path = self._transit_path(transit_filename)
        try:
            _, sha, _ = api_get_file(transit_path)
        except FileNotFoundError:
            sha = None
        api_put_file(transit_path, transit_data, sha, f"transit upload: {filename} ({len(raw)}B)")
        logger.info(f"中转上传: {filename} ({len(raw)}B) -> {transit_path} (目标: {target_path_on_phone})")
        return transit_data

    def upload_content(self, content_str, target_path_on_phone, filename, description=""):
        tmp_path = os.path.join(HOME_DIR, f".transit_tmp_{uuid.uuid4().hex[:8]}")
        try:
            with open(tmp_path, "w", encoding="utf-8") as f:
                f.write(content_str)
            return self.upload_file(tmp_path, target_path_on_phone, filename, description)
        finally:
            try:
                os.remove(tmp_path)
            except OSError:
                pass

    def list_transit_files(self):
        try:
            resp = _api_get(_build_url(self.transit_dir), {})
            if resp.status_code == 404:
                return []
            resp.raise_for_status()
            data = resp.json()
            if isinstance(data, dict):
                return []
            return [{"name": item.get("name", ""), "path": item.get("path", ""),
                     "size": item.get("size", 0), "sha": item.get("sha", "")}
                    for item in data if isinstance(item, dict) and item.get("type") == "file"]
        except Exception as e:
            logger.warning(f"列出中转文件失败: {e}")
            return []

    def download_transit_file(self, transit_filename):
        try:
            data, sha, _ = api_get_file(self._transit_path(transit_filename))
            return data, sha
        except Exception as e:
            logger.error(f"下载中转文件失败 {transit_filename}: {e}")
            return None, None

    def process_transit_files(self):
        """手机端: 检查并处理所有中转文件 (发现->过期检查->备份->写入->删除Gitee文件)。"""
        results = []
        files = self.list_transit_files()
        if not files:
            return results
        logger.info(f"发现 {len(files)} 个中转文件")
        for f_info in files:
            fname = f_info.get("name", "") if isinstance(f_info, dict) else (f_info if isinstance(f_info, str) else "")
            sha = f_info.get("sha", "") if isinstance(f_info, dict) else ""
            if not fname or fname in self._processed:
                continue
            data, sha_dl = self.download_transit_file(fname)
            if sha_dl:
                sha = sha_dl
            if not data or not isinstance(data, dict):
                logger.warning(f"下载失败/数据无效，保留待重试: {fname}")
                continue
            expires = data.get("expires_at", "")
            if expires:
                try:
                    if _utcnow_naive() > datetime.strptime(expires, "%Y-%m-%dT%H:%M:%SZ"):
                        logger.info(f"跳过过期中转文件: {fname}")
                        self._delete_transit_file(fname, sha)
                        continue
                except ValueError:
                    pass
            target_path = data.get("target_path", "")
            filename = data.get("filename", fname)
            is_binary = data.get("is_binary", False)
            description = data.get("description", "")
            if not target_path:
                logger.warning(f"中转文件缺少 target_path: {fname}")
                continue
            target_path = os.path.expanduser(target_path)
            try:
                raw = base64.b64decode(data.get("content_base64", ""))
            except Exception as e:
                logger.error(f"Base64 解码失败 {fname}: {e}")
                self._delete_transit_file(fname, sha)
                continue
            if not raw:
                logger.error(f"中转文件内容为空，拒绝写入: {fname}")
                self._delete_transit_file(fname, sha)
                continue
            os.makedirs(os.path.dirname(target_path) or ".", exist_ok=True)
            if os.path.exists(target_path):
                try:
                    import shutil
                    shutil.copy2(target_path, target_path + ".bak")
                    logger.info(f"已备份原文件: {target_path}.bak")
                except Exception as e:
                    logger.error(f"备份失败，中止写入 {target_path}: {e}")
                    results.append({"filename": filename, "target_path": target_path,
                                    "status": "backup_failed", "error": str(e)})
                    continue
            try:
                with open(target_path, "wb") as f:
                    f.write(raw)
                logger.info(f"中转文件已写入: {filename} -> {target_path} ({len(raw)}B)")
                if description:
                    logger.info(f"  {description}")
                results.append({"filename": filename, "target_path": target_path, "size": len(raw),
                                "status": "success", "is_binary": is_binary})
                try:
                    memory_store.record_transit_applied(filename, target_path)
                except Exception as e:
                    logger.warning(f"记录记忆失败: {e}")
            except Exception as e:
                logger.error(f"写入失败 {target_path}: {e}")
                results.append({"filename": filename, "target_path": target_path,
                                "status": "write_failed", "error": str(e)})
                continue
            if self._delete_transit_file(fname, sha):
                self._processed.add(fname)
                self._save_processed()
            else:
                logger.warning(f"中转文件删除失败，保留待重试: {fname}")
            try:
                if os.path.realpath(target_path) == os.path.realpath(__file__):
                    logger.warning("已更新 4.py 自身，请重启 poller 使修复生效!")
            except Exception:
                pass
        return results

    def _delete_transit_file(self, filename, sha):
        try:
            api_delete_file(self._transit_path(filename), sha, f"transit consumed: {filename}")
            logger.info(f"中转文件已清理: {filename}")
            return True
        except Exception as e:
            logger.warning(f"清理中转文件失败 {filename}: {e}")
            return False

    def clean_expired(self):
        files = self.list_transit_files()
        if not files:
            logger.info("中转文件夹为空")
            return 0
        cleaned = 0
        now = _utcnow_naive()
        for f_info in files:
            fname = f_info.get("name", "") if isinstance(f_info, dict) else (f_info if isinstance(f_info, str) else "")
            sha = f_info.get("sha", "") if isinstance(f_info, dict) else ""
            if not fname:
                continue
            data, _ = self.download_transit_file(fname)
            if not isinstance(data, dict):
                continue
            should_delete = False
            expires = data.get("expires_at", "")
            if expires:
                try:
                    if now > datetime.strptime(expires, "%Y-%m-%dT%H:%M:%SZ"):
                        should_delete = True
                except ValueError:
                    pass
            else:
                uploaded = data.get("uploaded_at", "")
                if uploaded:
                    try:
                        if now - datetime.strptime(uploaded, "%Y-%m-%dT%H:%M:%SZ") > timedelta(hours=self.ttl_hours):
                            should_delete = True
                    except ValueError:
                        pass
            if should_delete:
                self._delete_transit_file(fname, sha)
                cleaned += 1
        logger.info(f"清理完成: 删除 {cleaned}/{len(files)} 个过期文件")
        return cleaned


transit_mgr = TransitManager()


def _is_text(data_bytes):
    try:
        data_bytes.decode('utf-8')
        return True
    except UnicodeDecodeError:
        return False


# ==================== 单实例锁 ====================
def _acquire_lock():
    if os.path.exists(LOCK_FILE):
        try:
            with open(LOCK_FILE) as f:
                old_pid = int(f.read().strip())
            try:
                os.kill(old_pid, 0)
                logger.error(f"另一个 poller 已在运行 (PID={old_pid})")
                logger.error(f"如需强制启动: rm {LOCK_FILE}")
                return False
            except ProcessLookupError:
                logger.warning(f"残留锁文件 (PID={old_pid})，已清理")
                try:
                    os.remove(LOCK_FILE)
                except OSError:
                    pass
            except ValueError:
                logger.warning("锁文件内容无效，已清理")
                try:
                    os.remove(LOCK_FILE)
                except OSError:
                    pass
        except PermissionError:
            pass
    try:
        os.makedirs(os.path.dirname(LOCK_FILE) or ".", exist_ok=True)
        with open(LOCK_FILE, "w") as f:
            f.write(str(os.getpid()))
    except OSError as e:
        logger.warning(f"无法写入锁文件: {e}")
    return True


def _release_lock():
    try:
        os.remove(LOCK_FILE)
    except OSError:
        pass


# ==================== Watcher ====================
class GiteeWatcher:
    """v48.1: 变更判定以 sha/内容签名为准。

    v47.4 仅凭响应头 ETag 判变更，而 Gitee contents API 的 JSON 响应常常不带 ETag，
    一旦 new_etag 恒为 None，if new_etag and ... 永不成立 —— watcher 永远返回 None，
    主循环退化到"每 10s 空转一次"，队列积压而 processed 不动。改为：
      1) 首次调用必然返回内容（启动即消化积压）；
      2) 之后 sha 变化即返回；sha 缺失时用内容哈希兜底；
      3) ETag 仍用于 If-None-Match 省流量，但不再是唯一判据。
    """

    def __init__(self, path):
        self.path = path
        self.etag = None
        self.sig = None
        self.last_content = None
        self._consecutive_errors = 0
        self._suppress_until = 0
        self.polls = 0
        self.last_poll_ts = 0.0

    def wait_for_change(self, timeout=30.0, poll_interval=0.5):
        if time.time() < self._suppress_until:
            time.sleep(min(poll_interval, 1.0))
            return None
        deadline = time.time() + timeout
        while time.time() < deadline:
            try:
                content, sha, new_etag = api_get_file(self.path, etag=self.etag)
                self._consecutive_errors = 0
                self.polls += 1
                self.last_poll_ts = time.time()
                if content is None:
                    time.sleep(poll_interval)
                    continue
                sig = sha or new_etag
                if not sig:
                    try:
                        sig = hashlib.sha1(json.dumps(content, sort_keys=True,
                                                       ensure_ascii=False).encode("utf-8")).hexdigest()[:16]
                    except Exception:
                        sig = str(time.time())
                if new_etag:
                    self.etag = new_etag
                if self.sig != sig:
                    self.sig = sig
                    self.last_content = content
                    return content
            except FileNotFoundError:
                self.last_content = None
                self._consecutive_errors = 0
                return None
            except Exception as e:
                self._consecutive_errors += 1
                logger.warning(f"watcher error: {e}")
                if self._consecutive_errors >= 3:
                    self._suppress_until = time.time() + 10
                    return None
            time.sleep(poll_interval)
        return None


# ==================== Poller 全局状态 ====================
processed = set()
lock = threading.Lock()
webhook_hits = 0
webhook_hits_lock = threading.Lock()
_cmd_worker_free = threading.Event()
_cmd_worker_free.set()
# v48: 以 inflight 时间戳替代 busy 门闩。v47.4 的 dispatch 存在 clear/set 竞态：
# worker 抢在 clear 之前完成并 set 时，Event 会永久停在 clear 状态，
# 之后所有命令都被"命令执行中，本轮跳过派发"吞掉，而心跳线程照常上报（心跳正常但 processed 不动）。
_WORKER_WATCHDOG_SECONDS = int(os.environ.get("WORKER_WATCHDOG_SECONDS", "180"))
_cmd_worker_start_ts = None
_cmd_inflight = None
_cmd_inflight_since = 0.0
_worker_watchdog_lock = threading.Lock()
_worker_rebuild_count = 0
_cmd_dispatch_skip = 0
_cmd_last_done_ts = 0.0


def _worker_restart(reason):
    """重建 cmd worker 线程，并清除 inflight 标记（旧卡死线程继续存在但不影响新线程消费）。"""
    global _worker_rebuild_count, _cmd_worker_start_ts, _cmd_inflight, _cmd_inflight_since
    with _worker_watchdog_lock:
        _worker_rebuild_count += 1
        logger.error(f"watchdog: {reason}，重建 cmd worker #{_worker_rebuild_count}")
        t = threading.Thread(target=_cmd_worker_loop, daemon=True,
                             name=f"cmd-worker-rebuild-{_worker_rebuild_count}")
        t.start()
        _cmd_inflight = None
        _cmd_inflight_since = 0.0
        _cmd_worker_start_ts = None


def _worker_watchdog_check():
    """v48: inflight 超过阈值即重建 worker；积压不再阻塞派发（由队列容量限流）。"""
    if _cmd_inflight is None or not _cmd_inflight_since:
        return
    busy = time.time() - _cmd_inflight_since
    if busy > _WORKER_WATCHDOG_SECONDS:
        _worker_restart(f"命令 {_cmd_inflight} 执行 {int(busy)}s 未回执")
_cmd_pending_queue = queue.Queue(maxsize=8)
_backup_queue = queue.Queue(maxsize=50)
_last_heartbeat_ts = 0.0
_PROC_START_TS = time.time()
HEARTBEAT_INTERVAL = 60


def load_processed():
    for path in [PERSISTENT_PROCESSED_FILE, PROCESSED_FILE]:
        try:
            with open(path) as f:
                data = json.load(f)
                s = set(data if isinstance(data, list) else data.get("ids", []))
                if s:
                    logger.info(f"从 {os.path.basename(path)} 加载 {len(s)} 条去重记录")
                    return s
        except (FileNotFoundError, json.JSONDecodeError):
            continue
    return set()


def save_processed(s):
    s = set(list(s)[-MAX_PROCESSED:])
    for path in [PERSISTENT_PROCESSED_FILE, PROCESSED_FILE]:
        try:
            os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
            tmp = path + ".tmp"
            with open(tmp, "w") as f:
                json.dump(list(s), f)
            os.replace(tmp, path)
        except OSError as e:
            logger.warning(f"保存去重集合到 {path} 失败: {e}")


def clean_output(text, max_len=OUTPUT_MAX_LEN):
    return re.sub(r'\x1b\[[0-9;]*[a-zA-Z]', '', text)[:max_len]


def _resolve_method(item):
    return str(item.get("method") or item.get("channel") or "auto").lower()


def _get_item_id(item):
    if not isinstance(item, dict):
        return hashlib.md5(str(item).encode()).hexdigest()[:12]
    raw = str(item.get("cmd_id") or item.get("id") or "").strip()
    if raw:
        if re.match(r'^[0-9a-fA-F]{6,}$', raw):
            return raw[:12].lower()
        return hashlib.md5(raw.encode()).hexdigest()[:12]
    c = item.copy()
    if "cmd" in c and "command" not in c:
        c["command"] = c.pop("cmd")
    return hashlib.md5(json.dumps(c, sort_keys=True).encode()).hexdigest()[:12]


def _sanitize_queue(queue):
    cleaned = [item for item in (queue or []) if isinstance(item, dict)]
    if len(cleaned) < len(queue or []):
        logger.warning(f"队列中过滤了 {len(queue or []) - len(cleaned)} 个非字典元素")
    return cleaned


def get_queue_and_key(cmd_data):
    if isinstance(cmd_data, list):
        return cmd_data, "queue"
    if isinstance(cmd_data, dict):
        for _key in ("queue", "commands", "cmds"):
            if _key in cmd_data and isinstance(cmd_data[_key], list):
                return cmd_data[_key], _key
    return [], "queue"


def _run_via(channel, cmd, timeout):
    if channel == "rish":
        rish = os.path.join(PROJECT_DIR, "rish")
        if os.path.isfile(rish):
            return subprocess.run([rish, cmd], capture_output=True, text=True, timeout=timeout)
        return subprocess.run(["adb", "shell", cmd], capture_output=True, text=True, timeout=timeout)
    if channel == "adb":
        return subprocess.run(["adb", "shell", cmd], capture_output=True, text=True, timeout=timeout)
    return subprocess.run(cmd, shell=True, capture_output=True, text=True, timeout=timeout)


# ==================== 执行记录 ====================
_execution_log_lock = threading.Lock()


def _load_logs(path):
    if not os.path.exists(path):
        return []
    try:
        with open(path, "r") as f:
            data = json.load(f)
            return data if isinstance(data, list) else []
    except (json.JSONDecodeError, IOError):
        logger.warning(f"日志文件损坏: {path}，重建")
        try:
            os.remove(path)
        except OSError:
            pass
        return []


def _save_logs(path, logs):
    logs = logs or []
    if len(logs) > EXECUTION_LOG_MAX:
        logs = logs[-EXECUTION_LOG_MAX:]
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w") as f:
        json.dump(logs, f, indent=2)
    os.replace(tmp, path)
    return logs


def save_execution_record(command, method, rc, stdout, stderr, source="local", extra=None):
    timestamp = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    record_full = {"timestamp": timestamp, "command": command, "method": method, "rc": rc,
                   "stdout": stdout, "stderr": stderr, "source": source, "extra": extra or {}}
    record_brief = {"timestamp": timestamp, "command": command[:100], "method": method, "rc": rc,
                    "stdout": stdout[:200], "stderr": stderr[:200], "source": source}
    with _execution_log_lock:
        logs_full = _save_logs(EXECUTION_LOG_FILE, _load_logs(EXECUTION_LOG_FILE) + [record_full])
        logs_brief = _save_logs(EXECUTION_LOG_BRIEF_FILE, _load_logs(EXECUTION_LOG_BRIEF_FILE) + [record_brief])
    logger.info(f"记录保存 | 完整版:{len(logs_full)} 精简版:{len(logs_brief)}")
    if AUTO_PUSH_LAN and LAN_TARGET_IP:
        _push_record_to_lan(record_full, LAN_TARGET_IP)


def _push_record_to_lan(record, target_ip, port=LAN_SERVER_PORT):
    target_url = f"http://{target_ip}:{port}/receive_record"
    try:
        if HAS_REQUESTS:
            resp = requests.post(target_url, json=record, timeout=5)
            if resp.status_code != 200:
                logger.warning(f"推送到 {target_ip} 返回 {resp.status_code}")
        else:
            req = urllib.request.Request(target_url, data=json.dumps(record).encode(),
                                         headers={'Content-Type': 'application/json'}, method='POST')
            urllib.request.urlopen(req, timeout=5)
    except Exception as e:
        logger.warning(f"推送记录到 {target_ip} 失败: {e}")


# ==================== 命令执行 ====================
def _parse_env_arg(env):
    """解析 env 参数：支持 dict、JSON 字符串、k=v 逗号/换行分隔。修复 CLI --env 类型 bug。"""
    if env is None:
        return None
    if isinstance(env, dict):
        return env or None
    if isinstance(env, str):
        s = env.strip()
        if not s:
            return None
        try:
            parsed = json.loads(s)
            if isinstance(parsed, dict):
                return parsed or None
        except (json.JSONDecodeError, ValueError):
            pass
        result = {}
        for part in re.split(r"[,\n]", s):
            if "=" not in part:
                continue
            k, _, v = part.partition("=")
            k = k.strip()
            if k:
                result[k] = v.strip()
        return result or None
    return None


def execute_command(command, timeout=90, method="auto", cwd=None, env=None,
                    output_format="text", file_output=None):
    """执行命令，兼容 4s.py 扩展参数 (cwd/env/output_format/file_output)。"""
    cmd = command.replace("~/phone-automation-system", PROJECT_DIR)
    if isinstance(cwd, str):
        cwd = os.path.expanduser(cwd)
    merged_env = None
    env = _parse_env_arg(env)
    if isinstance(env, dict):
        merged_env = os.environ.copy()
        merged_env.update(env)
    start = time.time()
    try:
        if merged_env or cwd:
            # v47.4-fix: 独立进程组，确保超时能可靠 kill（Termux 需 new_session）
            r = subprocess.run(cmd, shell=True, capture_output=True, text=True,
                               timeout=timeout, cwd=cwd, env=merged_env,
                               start_new_session=True)
        else:
            r = _run_via(method, cmd, timeout)
        rc, out, err = r.returncode, clean_output(r.stdout), clean_output(r.stderr)
    except subprocess.TimeoutExpired:
        rc, out, err = -1, "", f"TIMEOUT({timeout}s)"
    except FileNotFoundError as e:
        rc, out, err = -2, "", clean_output(str(e))
    except Exception as e:
        rc, out, err = -99, "", clean_output(str(e))
    elapsed_ms = int((time.time() - start) * 1000)

    file_info = {}
    if file_output:
        try:
            os.makedirs(os.path.dirname(file_output) or ".", exist_ok=True)
            with open(file_output, "w") as f:
                f.write(out)
            file_info["output_file"] = file_output
            file_info["output_file_size"] = len(out)
        except Exception as e:
            file_info["output_file_error"] = str(e)
    if output_format == "base64":
        out = base64.b64encode(out.encode() if isinstance(out, str) else out).decode()
        err = base64.b64encode(err.encode() if isinstance(err, str) else err).decode()
    if len(out) > OUTPUT_MAX:
        out = out[:OUTPUT_MAX]
    if len(err) > STDERR_MAX:
        err = err[:STDERR_MAX]
    save_execution_record(command, method, rc, out, err, source="execute_command", extra=file_info)
    return rc, out, err, elapsed_ms


# ==================== 本地结果文件 ====================
LOCAL_RESULT_LOCK = threading.Lock()
_local_results_cache = None
_local_results_cache_time = 0
LOCAL_RESULT_CACHE_TTL = 0.5


def _load_local_results():
    global _local_results_cache, _local_results_cache_time
    now = time.time()
    if _local_results_cache is not None and now - _local_results_cache_time < LOCAL_RESULT_CACHE_TTL:
        return _local_results_cache
    if not os.path.exists(LOCAL_RESULT_FILE):
        _local_results_cache = {"results": [], "updated": ""}
        _local_results_cache_time = now
        return _local_results_cache
    try:
        with open(LOCAL_RESULT_FILE, "r") as f:
            data = json.load(f)
        if not isinstance(data, dict):
            data = {"results": [], "updated": ""}
        data.setdefault("results", [])
        data.setdefault("updated", "")
        _local_results_cache = data
        _local_results_cache_time = now
        return data
    except (json.JSONDecodeError, IOError):
        logger.warning(f"本地结果文件损坏，重建: {LOCAL_RESULT_FILE}")
        try:
            os.remove(LOCAL_RESULT_FILE)
        except OSError:
            pass
        _local_results_cache = {"results": [], "updated": ""}
        _local_results_cache_time = now
        return _local_results_cache


def _save_local_results(data):
    global _local_results_cache, _local_results_cache_time
    os.makedirs(os.path.dirname(LOCAL_RESULT_FILE) or ".", exist_ok=True)
    tmp = LOCAL_RESULT_FILE + ".tmp"
    with open(tmp, "w") as f:
        json.dump(data, f, indent=2)
    os.replace(tmp, LOCAL_RESULT_FILE)
    _local_results_cache = data
    _local_results_cache_time = time.time()


def _entry_key(entry):
    if not isinstance(entry, dict):
        return None
    return str(entry.get("cmd_id") or entry.get("timestamp") or "")[:64] or None


def _merge_results(*lists):
    """按 cmd_id 合并多份结果列表，后者覆盖前者，按 timestamp 升序输出。"""
    merged = {}
    order = []
    for lst in lists:
        for e in lst or []:
            k = _entry_key(e)
            if not k:
                continue
            if k not in merged:
                order.append(k)
            merged[k] = e
    out = [merged[k] for k in order]
    out.sort(key=lambda x: str(x.get("timestamp", "")))
    return out


RESULT_STDOUT_MAX = int(os.environ.get("RESULT_STDOUT_MAX", "8000"))
RESULT_STDERR_MAX = int(os.environ.get("RESULT_STDERR_MAX", "8000"))


_SECRET_RE = re.compile(
    r"(?i)([A-Za-z0-9_\-]*(?:token|secret|password|passwd|pwd|apikey|api_key))['\"]?\s*[:=]\s*['\"]?([^\s'\",}]{3,})")


def _mask_secrets(text):
    """v48: 回执中的 token/密码类片段打码，避免凭证随结果上传。"""
    if not isinstance(text, str) or not text:
        return text
    return _SECRET_RE.sub(lambda mm: mm.group(1) + "=***", text)


def _sanitize_result_entry(entry):
    """v48: 回执落盘前剥离 command 原文，只留摘要字段，并对 body 做敏感串打码。"""
    if not isinstance(entry, dict):
        return entry
    e = dict(entry)
    raw_cmd = e.pop("command", None)
    if raw_cmd is None:
        raw_cmd = e.pop("cmd", None)
    if raw_cmd is not None:
        rc_s = str(raw_cmd)
        e["cmd_sha256"] = hashlib.sha256(rc_s.encode("utf-8", "ignore")).hexdigest()[:16]
        e["cmd_len"] = len(rc_s)
        e["cmd_head"] = _mask_secrets(rc_s[:60])
    for k, lim in (("stdout", RESULT_STDOUT_MAX), ("stderr", RESULT_STDERR_MAX)):
        v = e.get(k)
        if isinstance(v, str):
            v = _mask_secrets(v)
            if len(v) > lim:
                v = v[:lim]
                e["truncated"] = True
                e.setdefault("truncated_fields", []).append(k)
            e[k] = v
    return e


def _relay_sign(obj):
    # 与 GitHub 侧 relay_contract.sign 同构：规范化 JSON + HMAC-SHA256
    if not RELAY_HMAC_KEY:
        return ""
    raw = json.dumps(obj, sort_keys=True, separators=(",", ":"),
                     ensure_ascii=False).encode()
    return hmac.new(RELAY_HMAC_KEY.encode(), raw, hashlib.sha256).hexdigest()


def build_receipt(entry):
    # 单文件回执 Gitee receipts/<cmd_id>.json，形状对齐 GitHub receipts/。
    # 关键：绕开 result_queue.json 只留 10 条被裁剪；await_result.py v2 优先读它。
    cid = str(entry.get("cmd_id") or "unknown")[:12]
    rc = str(entry.get("rc", ""))
    stdout = str(entry.get("stdout", ""))
    stderr = str(entry.get("stderr", ""))
    status = entry.get("status") or ("ok" if rc in ("0", "", "None") else "error")
    o = {
        "schema_version": RELAY_SCHEMA_VERSION,
        "id": cid, "cmd_id": cid,
        "status": status, "reason": entry.get("reason", ""),
        "exit_code": rc,
        "output": stdout[:4000],
        "output_b64": base64.b64encode(stdout.encode("utf-8", "replace")).decode(),
        "stderr": stderr[:1000],
        "received_at": entry.get("timestamp") or
                       time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "source": "mi9:4.py -> gitee:receipts/<id>.json -> github:receipts",
    }
    sig = _relay_sign(o)
    if sig:
        o["sig"] = sig
    return o


def append_result(result_entry):
    """写入结果: 本地(同步) + 云端备份(异步, 云端合并保留 MEMORY_MAX_RESULTS_CLOUD 条)。"""
    result_entry = _sanitize_result_entry(result_entry)
    cid = str(result_entry.get("cmd_id", "unknown"))[:12]
    try:
        with LOCAL_RESULT_LOCK:
            local_data = _load_local_results()
            local_data.setdefault("results", [])
            local_data["results"].append(result_entry)
            if len(local_data["results"]) > MAX_RESULTS:
                local_data["results"] = local_data["results"][-KEEP_LATEST:]
            local_data["updated"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
            _save_local_results(local_data)
            logger.info(f"结果写入本地 [{cid}] ({len(local_data['results'])}条)")
    except Exception as e:
        logger.error(f"本地结果写入失败: {e}")
        return False
    try:
        memory_store.record_result(result_entry)
    except Exception as e:
        # v47.4-fix: 记忆系统异常不影响回执链路
        logger.error(f"记忆记录失败(不影响回执): {e}")
    # ack 补全：本地写成功后才投递，绝不因回执失败影响主链
    try:
        with _relay_acked_lock:
            _receipt_attempts.pop(cid, None)   # 新结果重新给满额重试机会
        _receipt_queue.put_nowait((cid, dict(result_entry)))
    except Exception:
        pass
    if not GITEE_BACKUP_ENABLED:
        return True

    try:
        _backup_queue.put(cid, timeout=1)
    except Exception:
        pass
    return True


# ==================== 命令处理 ====================
def process_command(item, queue_key="queue"):
    """处理单条命令 (兼容 cmd/command 双字段 + 4s.py 扩展参数)。"""
    cid = _get_item_id(item)
    command = item.get("command", item.get("cmd", ""))
    timeout = item.get("timeout", 90)
    method = _resolve_method(item)
    cwd = item.get("cwd", None)
    env = item.get("env", None)
    output_format = item.get("output_format", "text")
    file_output = item.get("file_output", None)
    if "gradlew" in command or "gradle" in command:
        timeout = max(timeout, 300)
    elif "git clone" in command or "git pull" in command:
        timeout = max(timeout, 180)
    elif "curl" in command or "wget" in command:
        timeout = max(timeout, 120)
    timeout = max(1, min(timeout, MAX_CMD_TIMEOUT))

    target = str(item.get("target", "shell"))
    if target in ("restart", "restart-relay", "self-restart"):
        logger.warning(f"收到自重启指令 [{cid}]，准备 execv 重启中继")
        with lock:
            processed.add(cid)
            save_processed(processed)
        append_result({"cmd_id": cid, "command": "RELAY_SELF_RESTART", "method": "internal", "rc": 0,
                       "stdout": f"restarting pid={os.getpid()} version={VERSION}", "stderr": "",
                       "timestamp": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "elapsed_ms": 0})
        try:
            _qd, _qs, _ = api_get_file(QUEUE_PATH)
            _q, _k = get_queue_and_key(_qd)
            _q = [x for x in _sanitize_queue(_q) if _get_item_id(x) != cid]
            if isinstance(_qd, dict):
                _qd[_k] = _q
            api_put_file(QUEUE_PATH, _qd, _qs, f"remove {cid} (self-restart)")
        except Exception as _e:
            logger.warning(f"自重启前清理队列失败: {_e}")
        try:
            memory_store.save_checkpoint()
        except Exception:
            pass
        _release_lock()
        os.execv(sys.executable, [sys.executable] + sys.argv)
        return
    logger.info(f"executing [{cid}] via {method}: {command[:80]}...")
    if not command or not command.strip():
        # v47.4-fix: 空命令直接写占位回执，避免消费后无回执
        logger.warning(f"空命令 [{cid}]，写占位回执")
        append_result({"cmd_id": cid, "command": "", "method": method, "rc": 0,
                       "stdout": "", "stderr": "EMPTY_COMMAND_SKIPPED",
                       "timestamp": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "elapsed_ms": 0})
        return
    try:
        if cwd or env or output_format != "text" or file_output:
            rc, out, err, elapsed = execute_command(command, timeout, method, cwd=cwd, env=env,
                                                    output_format=output_format, file_output=file_output)
        else:
            rc, out, err, elapsed = execute_command(command, timeout, method)
    except Exception as e:
        # v47.4-fix: 执行异常也必须回执，绝不静默吞命令
        logger.exception(f"execute_command 异常 [{cid}]: {e}")
        rc, out, err, elapsed = -1, "", f"EXEC_EXCEPTION: {type(e).__name__}: {str(e)[:200]}", 0
    logger.info(f"done [{cid}]: rc={rc} | 耗时={elapsed}ms | out={len(out)}B err={len(err)}B")

    with lock:
        processed.add(cid)
        save_processed(processed)

    result_entry = {"cmd_id": cid, "command": command, "method": method, "rc": rc,
                    "stdout": out, "stderr": err,
                    "timestamp": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "elapsed_ms": elapsed}
    append_result(result_entry)

    for attempt in range(2):
        try:
            cmd_data, cmd_sha, _ = api_get_file(QUEUE_PATH)
            queue, actual_key = get_queue_and_key(cmd_data)
            queue = _sanitize_queue(queue)
            new_queue = [x for x in queue if _get_item_id(x) != cid]
            removed = len(queue) - len(new_queue)
            if removed > 0:
                with _relay_acked_lock:
                    acked = cid in _relay_acked
                if not acked:
                    # ack-before-delete：回执没落盘就不删队列，由 worker 补写后
                    # 交给 _arb_compact 清理，避免「执行过但元宝永远等不到」
                    logger.warning(f"未 ack [{cid}]，暂不删队列条目（保留可见）")
                    break
                if isinstance(cmd_data, dict):
                    cmd_data[actual_key] = new_queue
                else:
                    cmd_data = {"queue": new_queue}
                api_put_file(QUEUE_PATH, cmd_data, cmd_sha, f"remove {cid}")
                logger.info(f"queue synced, removed [{cid}] (剩余{len(new_queue)}条)")
            break
        except Exception as e:
            logger.warning(f"queue sync failed (attempt {attempt+1}): {e}")
            time.sleep(exponential_backoff(attempt))


def _receipt_worker_loop():
    # ack 补全：每条结果写 Gitee receipts/<cmd_id>.json 单文件。
    # 成功后才把 cid 放进 _relay_acked，删队列以它为前置（ack-before-delete）。
    # 失败有限重试，超限只告警；主链 result_queue.json 仍保留，绝不静默吞命令。
    while True:
        try:
            cid, entry = _receipt_queue.get(timeout=2)
        except queue.Empty:
            continue
        except Exception as e:
            logger.warning(f"receipt worker 取队异常: {e}")
            time.sleep(1)
            continue
        try:
            api_put_file(f"{RECEIPT_DIR}/{cid}.json", build_receipt(entry), None,
                         f"mi9 receipt: {cid}")
            with _relay_acked_lock:
                _relay_acked.add(cid)
                _receipt_attempts.pop(cid, None)
            logger.info(f"单文件回执已写 [{cid}] (acked)")
        except Exception as e:
            with _relay_acked_lock:
                n = _receipt_attempts.get(cid, 0) + 1
                _receipt_attempts[cid] = n
                retry = n < RELAY_ACK_MAX_ATTEMPTS
            logger.warning(f"单文件回执写入失败 [{cid}] 第{n}次: {e}")
            if retry:
                try:
                    _receipt_queue.put_nowait((cid, entry))
                except Exception:
                    pass
            else:
                logger.error(f"单文件回执放弃 [{cid}]，队列条目将被保留供排查")


def _backup_worker_loop():
    """云端结果备份 worker（v48: 与云端已有条目按 cmd_id 合并去重，不再整表覆盖丢历史）。"""
    while True:
        try:
            _backup_queue.get(timeout=2)
            try:
                res_data, res_sha, _ = api_get_file(RESULT_PATH)
            except FileNotFoundError:
                res_data, res_sha = {"results": [], "updated": ""}, None
            except Exception:
                time.sleep(2)
                continue
            if not isinstance(res_data, dict):
                res_data = {"results": [], "updated": ""}
            remote = res_data.get("results")
            if not isinstance(remote, list):
                remote = []
            if not remote and isinstance(res_data.get("queue"), list):
                remote = res_data["queue"]
            merged = _merge_results(remote, _load_local_results().get("results", []))
            res_data.pop("queue", None)
            res_data["results"] = merged[-MEMORY_MAX_RESULTS_CLOUD:]
            res_data["kept"] = len(res_data["results"])
            res_data["updated"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
            api_put_file(RESULT_PATH, res_data, res_sha, "backup worker")
        except queue.Empty:
            continue
        except Exception as e:
            logger.warning(f"备份 worker 异常: {e}")
            time.sleep(2)


def _cmd_worker_loop():
    """后台命令执行线程（v48）: 串行消费派发队列，inflight 全程可观测，异常必回执且必释放状态。"""
    global _cmd_inflight, _cmd_inflight_since, _cmd_last_done_ts
    while True:
        try:
            item, queue_key = _cmd_pending_queue.get(timeout=5)
        except queue.Empty:
            continue
        except Exception as e:
            logger.warning(f"cmd worker 取队异常: {e}")
            time.sleep(1)
            continue
        cid = _get_item_id(item)
        _cmd_inflight = cid
        _cmd_inflight_since = time.time()
        try:
            process_command(item, queue_key)
        except Exception as e:
            logger.exception(f"worker command error [{cid}]: {e}")
            try:
                append_result({"cmd_id": cid, "method": "worker", "rc": -1, "stdout": "",
                               "stderr": f"WORKER_EXCEPTION: {type(e).__name__}: {str(e)[:200]}",
                               "timestamp": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                               "elapsed_ms": 0})
            except Exception as e2:
                logger.error(f"worker 异常回执写入失败: {e2}")
        finally:
            _cmd_inflight = None
            _cmd_inflight_since = 0.0
            _cmd_last_done_ts = time.time()
            _cmd_worker_free.set()


def dispatch_command(item, queue_key="queue"):
    """派发命令到后台 worker（v48）: 以队列容量(maxsize=8)限流；队列满则本轮跳过、下轮由主循环重试，
    不再用 busy 门闩跳过后续命令，避免门闩竞态把队列永久堵死。"""
    global _cmd_dispatch_skip
    cid = _get_item_id(item)
    try:
        _cmd_pending_queue.put_nowait((item, queue_key))
    except queue.Full:
        _cmd_dispatch_skip += 1
        logger.warning(f"派发队列已满(8)，[{cid}] 本轮跳过，下轮重试（累计跳过 {_cmd_dispatch_skip}）")
        return False
    _cmd_worker_free.clear()
    logger.info(f"dispatched [{cid}] pending={_cmd_pending_queue.qsize()} inflight={_cmd_inflight}")
    return True


# ==================== AutoBuild 自动接管构建 ====================
AUTO_BUILD_PROJECT = os.environ.get("AUTO_BUILD_PROJECT", os.path.expanduser("~/Sesame-TK-main"))
AUTO_BUILD_LOG = os.environ.get("AUTO_BUILD_LOG", os.path.expanduser("~/build_test.log"))
AUTO_BUILD_TARGET = os.environ.get("AUTO_BUILD_TARGET", "assembleNormalDebug")
AUTO_BUILD_MAX_ROUNDS = int(os.environ.get("AUTO_BUILD_MAX_ROUNDS", "3"))
AUTO_BUILD_STATE_FILE = os.path.join(HOME_DIR, ".autobuild_state.json")
AUTO_BUILD_TASK_FILE = os.environ.get("AUTO_BUILD_TASK_FILE", "transit/build_task.json")
AUTO_BUILD_POLL_SEC = float(os.environ.get("AUTO_BUILD_POLL_SEC", "15"))
AUTO_BUILD_TIMEOUT = int(os.environ.get("AUTO_BUILD_TIMEOUT", "900"))

AUTO_ERROR_PATTERNS = [
    ("kotlin_private_access", r"(\w+) has private access in (\w+)"),
    ("duplicate_definition", r"variable (\w+) is already defined in class (\w+)"),
    ("missing_symbol", r"cannot find symbol\s*\n\s*symbol:\s*method (\w+)\((.*?)\)"),
    ("missing_symbol_class", r"cannot find symbol\s*\n\s*symbol:\s*class (\w+)"),
    ("import_error", r"package (\S+) does not exist"),
    ("method_does_not_override", r"method does not override or implement a method from a supertype"),
    ("class_redeclaration", r"Redeclaration:\s*(\S+)"),
    ("cannot_find_symbol_var", r"cannot find symbol\s*\n\s*symbol:\s*variable (\w+)"),
]


def _ab_load_state():
    try:
        with open(AUTO_BUILD_STATE_FILE, "r") as f:
            return json.load(f)
    except Exception:
        return {}


def _ab_save_state(state):
    try:
        with open(AUTO_BUILD_STATE_FILE, "w") as f:
            json.dump(state, f, indent=2, ensure_ascii=False)
    except Exception as e:
        logger.warning(f"autobuild state 保存失败: {e}")


def _ab_parse_errors(log_text):
    errors = []
    lines = (log_text or "").split("\n")
    for i, line in enumerate(lines):
        if ": error:" in line:
            parts = line.split(":")
            context = "\n".join(lines[max(0, i-2):min(len(lines), i+5)])
            errors.append({"file": parts[0].strip() if len(parts) > 0 else "",
                           "line": parts[1].strip() if len(parts) > 1 else "",
                           "message": ":".join(parts[2:]).strip().replace("error: ", "") if len(parts) > 2 else "",
                           "context": context})
    return errors


def _ab_classify(error):
    context = error.get("context", error.get("message", ""))
    for category, pattern in AUTO_ERROR_PATTERNS:
        if re.search(pattern, context, re.DOTALL):
            return category
    return "unknown"


def _ab_compile():
    project = os.path.expanduser(AUTO_BUILD_PROJECT)
    if not os.path.isdir(project):
        return False, f"PROJECT_NOT_FOUND: {project}"
    log_file = os.path.expanduser(AUTO_BUILD_LOG)
    os.makedirs(os.path.dirname(log_file) or ".", exist_ok=True)
    try:
        open(log_file, "w").close()
    except Exception:
        pass
    cmd = f"cd {project} && ./gradlew {AUTO_BUILD_TARGET} --console=plain > {log_file} 2>&1"
    try:
        subprocess.Popen(cmd, shell=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except Exception as e:
        return False, f"SPAWN_FAILED: {e}"
    deadline = time.time() + AUTO_BUILD_TIMEOUT
    while time.time() < deadline:
        time.sleep(AUTO_BUILD_POLL_SEC)
        try:
            with open(log_file, "r", errors="replace") as f:
                content = f.read()
            if "BUILD SUCCESSFUL" in content or "BUILD FAILED" in content:
                return "BUILD SUCCESSFUL" in content, content
        except Exception:
            pass
    try:
        with open(log_file, "r", errors="replace") as f:
            return False, f.read()
    except Exception:
        return False, "TIMEOUT: no build output"


def _ab_apply_fix(category, error_db_file):
    if category == "kotlin_private_access":
        general_path = os.path.join(os.path.expanduser(AUTO_BUILD_PROJECT),
                                    "app/src/main/java/fansirsqi/xposed/sesame/data/General.kt")
        if os.path.exists(general_path):
            with open(general_path, "r") as f:
                content = f.read()
            if "@JvmField" in content:
                return False
            lines = content.split("\n")
            new_lines = []
            in_companion = False
            for line in lines:
                new_lines.append(line)
                if "companion object" in line:
                    in_companion = True
                    continue
                if in_companion:
                    stripped = line.strip()
                    if stripped == "}" or (stripped.startswith("}") and len(stripped) < 5):
                        in_companion = False
                    elif stripped.startswith("val ") or stripped.startswith("const val "):
                        indent = line[:len(line) - len(line.lstrip())]
                        new_lines.insert(len(new_lines)-1, f"{indent}@JvmField")
            with open(general_path, "w") as f:
                f.write("\n".join(new_lines))
            return True
    return False


def run_autobuild(task=None, sync=True):
    """自动构建闭环: 编译 -> 解析分类 -> 自动修复 -> 复编译 -> 回传结果。"""
    task = task or {}
    project = os.path.expanduser(task.get("project_dir", AUTO_BUILD_PROJECT))
    log_file = os.path.expanduser(task.get("log_file", AUTO_BUILD_LOG))
    max_rounds = int(task.get("rounds", AUTO_BUILD_MAX_ROUNDS))
    task_id = task.get("task_id", "autobuild_" + time.strftime("%Y%m%d%H%M%S"))
    error_db_file = os.path.join(project, "evolve", "error_db.json")
    result = {"cmd_id": task_id, "command": f"AUTOBUILD {AUTO_BUILD_TARGET} @ {project}",
              "method": "autobuild", "rc": -1, "stdout": "", "stderr": "",
              "timestamp": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
              "elapsed_ms": 0, "rounds": []}
    start = time.time()
    errors_last = -1
    for rnd in range(1, max_rounds + 1):
        logger.info(f"autobuild round {rnd}/{max_rounds}: {project}")
        success, log = _ab_compile()
        errors = _ab_parse_errors(log)
        err_count = len(errors)
        round_info = {"round": rnd, "success": success, "errors": err_count, "categories": {}}
        if not success:
            classified = {}
            for e in errors:
                cat = _ab_classify(e)
                classified[cat] = classified.get(cat, 0) + 1
            round_info["categories"] = classified
            result["rounds"].append(round_info)
            applied = False
            for cat in classified:
                if _ab_apply_fix(cat, error_db_file):
                    applied = True
                    logger.info(f"已应用自动修复: {cat}")
            if not applied or err_count >= errors_last > 0:
                tail = log[-OUTPUT_MAX_LEN:] if log else ""
                result["rc"] = 1
                result["stdout"] = (f"=== AUTOBUILD FAILED (round {rnd}) ===\n"
                                    f"errors={err_count}\ncategories={classified}\n--- log tail ---\n{tail}")
                result["elapsed_ms"] = int((time.time() - start) * 1000)
                append_result(result)
                _ab_save_state({})
                return result
            errors_last = err_count
            time.sleep(2)
            continue
        rc, apk_info = _ab_find_apk(project)
        round_info["success"] = True
        result["rounds"].append(round_info)
        result["rc"] = 0
        result["stdout"] = (f"=== AUTOBUILD SUCCESS (round {rnd}) ===\nAPK: {apk_info or '未找到'}\nlog: {log_file}")
        result["elapsed_ms"] = int((time.time() - start) * 1000)
        append_result(result)
        _ab_save_state({})
        return result
    result["rc"] = 1
    result["stdout"] = f"=== AUTOBUILD GAVE UP after {max_rounds} rounds ==="
    result["elapsed_ms"] = int((time.time() - start) * 1000)
    append_result(result)
    _ab_save_state({})
    return result


def _ab_find_apk(project):
    try:
        r = subprocess.run(f"find {project} -name '*.apk' -type f -mmin -60 2>/dev/null | head -5",
                           shell=True, capture_output=True, text=True, timeout=30)
        return r.returncode, clean_output(r.stdout)
    except Exception as e:
        return -1, str(e)


def auto_build_check():
    """主循环自动接管入口: 检测 transit/build_task.json -> 执行 run_autobuild -> 删除任务文件。"""
    task_file = None
    task_sha = ""
    try:
        files = transit_mgr.list_transit_files()
        for f_info in files:
            fname = f_info.get("name", "") if isinstance(f_info, dict) else str(f_info)
            if fname.endswith("build_task.json"):
                task_file = fname
                task_sha = f_info.get("sha", "") if isinstance(f_info, dict) else ""
                break
    except Exception as e:
        logger.warning(f"autobuild task 列表检查失败: {e}")
        return
    if not task_file:
        return
    data, sha = transit_mgr.download_transit_file(task_file)
    if sha:
        task_sha = sha
    if not data or not isinstance(data, dict):
        return
    try:
        raw = base64.b64decode(data.get("content_base64", ""))
        task = json.loads(raw.decode("utf-8"))
        if not isinstance(task, dict):
            raise ValueError("task must be dict")
    except Exception as e:
        logger.warning(f"build_task.json 解析失败: {e}")
        return
    state = _ab_load_state()
    if state.get("running"):
        logger.info("autobuild 已在运行，跳过")
        return
    state["running"] = True
    state["task"] = task
    _ab_save_state(state)

    def _ab_worker():
        try:
            run_autobuild(task, sync=True)
        except Exception as e:
            logger.exception(f"autobuild worker error: {e}")
        finally:
            try:
                transit_mgr._delete_transit_file(task_file, task_sha)
            except Exception as e:
                logger.warning(f"autobuild task 删除失败: {e}")
            state["running"] = False
            _ab_save_state(state)

    threading.Thread(target=_ab_worker, daemon=True).start()
    logger.info("autobuild 已转后台执行，主轮询继续")


# ==================== 心跳 ====================
# v48.1: 远端队列真实状态（v47.4 的 queue_len 只是本地派发队列长度，远端积压时仍显示 0，误导排查）
_remote_queue_len = -1
_queue_sig = None
_last_poll_ts = 0.0


def heartbeat_report(force=False):
    """心跳上报: 每 HEARTBEAT_INTERVAL 秒写 heartbeat.json 到仓库，云端据此判断活性。"""
    global _last_heartbeat_ts
    now = time.time()
    if not force and now - _last_heartbeat_ts < HEARTBEAT_INTERVAL:
        return
    _last_heartbeat_ts = now
    try:
        hb = {
            "pid": os.getpid(),
            "ts": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            "version": VERSION,
            "queue_len": _remote_queue_len if _remote_queue_len >= 0 else len(_cmd_pending_queue.queue),
            "local_pending": len(_cmd_pending_queue.queue),
            "queue_sig": _queue_sig,
            "last_poll_ago": round(time.time() - _last_poll_ts, 1) if _last_poll_ts else None,
            "processed": len(processed),
            "uptime": int(time.time() - _PROC_START_TS),
            "python": ".".join(map(str, sys.version_info[:3])),
            "inflight": _cmd_inflight,
            "pending": _cmd_pending_queue.qsize(),
            "worker_busy": not _cmd_worker_free.is_set(),
            "rebuilt": _worker_rebuild_count,
            "dispatch_skip": _cmd_dispatch_skip,
            "last_done_ago": int(time.time() - _cmd_last_done_ts) if _cmd_last_done_ts else None,
            "lan_auth": "token" if LAN_AUTH_TOKEN else ("open(REQUIRE_AUTH=false)" if not LAN_REQUIRE_AUTH else "MISSING(fail-closed)"),
        }
        api_put_file("heartbeat.json", hb, None, "heartbeat")
    except Exception as e:
        logger.warning(f"心跳上报失败: {e}")


# ==================== 主轮询循环 ====================
def main_poll_loop():
    global processed, _remote_queue_len, _queue_sig, _last_poll_ts
    processed = load_processed()
    memory_store.load()
    logger.info(f"去重: {len(processed)}条 | 配置: {dedup_config.status()}")
    watcher = GiteeWatcher(QUEUE_PATH)
    current_interval = POLL_INTERVAL
    fail_count = 0
    circuit_broken_until = 0

    while True:
        try:
            if time.time() < circuit_broken_until:
                time.sleep(5)
                continue
            changed = watcher.wait_for_change(timeout=10)
            if changed is None:
                try:
                    cmd_data, _, _ = api_get_file(QUEUE_PATH)
                    fail_count = 0
                    current_interval = POLL_INTERVAL
                except FileNotFoundError:
                    logger.info("cmd_queue.json 不存在，自动创建")
                    try:
                        api_put_file(QUEUE_PATH, {"queue": []}, None, "auto-create")
                        fail_count = 0
                    except ValueError as e:
                        logger.error(f"创建队列失败: {e}")
                        fail_count += 1
                        time.sleep(exponential_backoff(min(fail_count, 5)))
                        continue
                    cmd_data = {"queue": []}
                except ValueError as e:
                    fail_count += 1
                    logger.error(f"API错误 #{fail_count}: {e}")
                    if fail_count >= 5:
                        circuit_broken_until = time.time() + 60
                        logger.error(f"熔断器激活 60s (连续{fail_count}次失败)")
                        fail_count = 0
                    time.sleep(exponential_backoff(min(fail_count, 5)))
                    continue
                except Exception as e:
                    fail_count += 1
                    logger.warning(f"fetch failed #{fail_count}: {e}")
                    time.sleep(exponential_backoff(min(fail_count, 5)))
                    continue
            else:
                cmd_data = changed
                fail_count = 0
                current_interval = POLL_INTERVAL

            queue, queue_key = get_queue_and_key(cmd_data or {"queue": []})
            queue = _sanitize_queue(queue)
            _remote_queue_len = len(queue)
            _queue_sig = getattr(watcher, "sig", None)
            _last_poll_ts = time.time()
            with lock:
                pending = []
                for item in queue:
                    cid = _get_item_id(item)
                    if cid in processed:
                        # 已执行但单文件回执未 ack：不重跑命令，只保留条目可见
                        with _relay_acked_lock:
                            acked = cid in _relay_acked
                        if not acked:
                            logger.warning(f"待 ack [{cid}]（回执 worker 重试中，不重跑命令）")
                        continue
                    # TTL 补全：用现成 _ts；无 _ts 的旧条目放行，兼容现网
                    try:
                        _ts = float(item.get("_ts", 0) or 0)
                    except (TypeError, ValueError):
                        _ts = 0
                    if _ts > 0 and (time.time() - _ts) > RECEIPT_TTL_SECONDS:
                        logger.warning(f"命令过期跳过 [{cid}] age>{RECEIPT_TTL_SECONDS}s")
                        try:
                            append_result({
                                "cmd_id": cid, "method": "arbiter", "rc": "",
                                "stdout": "", "stderr": "EXPIRED",
                                "status": "expired", "reason": "age>TTL",
                                "timestamp": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                                "elapsed_ms": 0})
                        except Exception:
                            pass
                        processed.add(cid)
                        save_processed(processed)
                        continue
                    pending.append(item)
            if pending:
                logger.info(f"found {len(pending)} pending command(s)")
                dispatched = 0
                for item in pending:
                    if dispatch_command(item, queue_key):
                        dispatched += 1
                logger.info(f"dispatched {dispatched}/{len(pending)} command(s)")
            try:
                for r in transit_mgr.process_transit_files():
                    if r["status"] == "success":
                        logger.info(f"中转应用: {r['filename']} -> {r['target_path']}")
            except Exception as e:
                logger.warning(f"中转文件处理异常: {e}")
            try:
                _worker_watchdog_check()
            except Exception as e:
                logger.warning(f"watchdog 检查异常: {e}")
            try:
                auto_build_check()
            except Exception as e:
                logger.warning(f"autobuild check 异常: {e}")
            memory_store.save_checkpoint()
            heartbeat_report()
            current_interval = POLL_INTERVAL
            time.sleep(current_interval)
        except KeyboardInterrupt:
            raise
        except BaseException as e:
            logger.exception(f"unexpected error: {e}")
            try:
                heartbeat_report(force=True)
            except Exception:
                pass
            time.sleep(current_interval)


# ==================== MCP 客户端 ====================
class MCPClient:
    def __init__(self, ssh_host=MCP_SSH_HOST, ssh_port=MCP_SSH_PORT, remote_cmd=MCP_CMD):
        self.ssh_host = ssh_host
        self.ssh_port = ssh_port
        self.remote_cmd = remote_cmd
        self.proc = None
        self._read_thread = None
        self._pending = {}
        self._responses = {}
        self._lock = threading.Lock()
        self._req_id = 0
        self._connected = False
        self._stop_event = threading.Event()
        self._heartbeat_thread = None

    def connect(self, retries=3):
        for attempt in range(retries):
            if self._connected and self.proc and self.proc.poll() is None:
                return
            try:
                ssh_cmd = ["ssh", "-p", self.ssh_port, "-o", "ConnectTimeout=5",
                           "-o", "StrictHostKeyChecking=no", "-o", "ServerAliveInterval=30",
                           self.ssh_host, self.remote_cmd]
                logger.info(f"Connecting MCP (attempt {attempt+1}): {self.ssh_host}:{self.ssh_port}")
                self.proc = subprocess.Popen(ssh_cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                             stderr=subprocess.PIPE, text=True, bufsize=1)
                self._read_thread = threading.Thread(target=self._reader, daemon=True)
                self._read_thread.start()
                init_result = self._call("initialize", {"protocolVersion": "0.1.0", "capabilities": {}}, timeout=10)
                if "error" in init_result:
                    raise ConnectionError(f"MCP initialize failed: {init_result['error']}")
                self._connected = True
                logger.info("MCP connected")
                self._start_heartbeat()
                return
            except Exception as e:
                logger.warning(f"MCP connect attempt {attempt+1} failed: {e}")
                self.close()
                if attempt < retries - 1:
                    time.sleep(2)
        raise ConnectionError(f"MCP connection failed after {retries} attempts")

    def close(self):
        self._stop_event.set()
        if self._heartbeat_thread:
            self._heartbeat_thread.join(timeout=2)
        if self.proc:
            try:
                if self.proc.stdin and not self.proc.stdin.closed:
                    self.proc.stdin.close()
            except Exception:
                pass
            self.proc.terminate()
            try:
                self.proc.wait(timeout=3)
            except subprocess.TimeoutExpired:
                self.proc.kill()
            self.proc = None
        self._connected = False
        with self._lock:
            for evt in self._pending.values():
                evt.set()
            self._pending.clear()
            self._responses.clear()

    def _reader(self):
        try:
            while not self._stop_event.is_set() and self.proc and self.proc.stdout:
                r, _, _ = select.select([self.proc.stdout], [], [], 0.5)
                if r:
                    line = self.proc.stdout.readline()
                    if not line:
                        break
                    try:
                        resp = json.loads(line.strip())
                        req_id = resp.get("id")
                        if req_id is not None:
                            with self._lock:
                                self._responses[req_id] = resp
                                evt = self._pending.pop(req_id, None)
                                if evt:
                                    evt.set()
                    except json.JSONDecodeError:
                        logger.warning(f"MCP invalid JSON: {line.strip()[:100]}")
        except (ValueError, OSError) as e:
            logger.debug(f"MCP reader stopped: {e}")
        finally:
            logger.info("MCP reader thread exited")

    def _call(self, method, params=None, timeout=15.0):
        if not self._connected or not self.proc or self.proc.poll() is not None:
            logger.warning("MCP 连接已断开，尝试重连...")
            self._connected = False
            try:
                self.connect()
            except Exception as e:
                return {"error": f"重连失败: {e}"}
        with self._lock():
            self._req_id += 1
            req_id = self._req_id
            req = {"jsonrpc": "2.0", "id": req_id, "method": method, "params": params or {}}
            evt = threading.Event()
            self._pending[req_id] = evt
            try:
                self.proc.stdin.write(json.dumps(req) + "\n")
                self.proc.stdin.flush()
            except (BrokenPipeError, OSError) as e:
                self._connected = False
                with self._lock():
                    self._pending.pop(req_id, None)
                return {"error": f"管道写入失败: {e}"}
        if not evt.wait(timeout):
            with self._lock():
                self._pending.pop(req_id, None)
                resp = self._responses.pop(req_id, None)
            if resp:
                return resp
            return {"error": f"timeout after {timeout}s"}
        with self._lock():
            return self._responses.pop(req_id, {})

    def call_tool(self, name, arguments, timeout=15.0):
        self.connect()
        return self._call("tools/call", {"name": name, "arguments": arguments}, timeout=timeout)

    def _start_heartbeat(self):
        def heartbeat():
            while not self._stop_event.is_set():
                time.sleep(30)
                try:
                    self._call("initialize", {}, timeout=5)
                except Exception as e:
                    logger.warning(f"MCP heartbeat failed: {e}")
                    self._connected = False
                    break
        self._heartbeat_thread = threading.Thread(target=heartbeat, daemon=True)
        self._heartbeat_thread.start()


# ==================== Webhook 服务器 ====================
def _poll_now():
    """立即轮询一次命令队列 (Webhook/LAN 触发共用)。"""
    try:
        cmd_data, _, _ = api_get_file(QUEUE_PATH)
        queue, qk = get_queue_and_key(cmd_data)
        queue = _sanitize_queue(queue)
        with lock:
            pending = [item for item in queue if _get_item_id(item) not in processed]
        for item in pending:
            process_command(item, qk)
    except Exception as e:
        logger.error(f"poll error: {e}")


class WebhookHandler(http.server.BaseHTTPRequestHandler):
    def do_POST(self):
        global webhook_hits
        if self.path != '/webhook':
            self.send_response(404)
            self.end_headers()
            return
        length = int(self.headers.get('Content-Length', 0))
        body = self.rfile.read(length)
        try:
            json.loads(body.decode('utf-8'))
        except Exception:
            self.send_response(400)
            self.end_headers()
            self.wfile.write(b'invalid json')
            return
        with webhook_hits_lock:
            webhook_hits += 1
            hits = webhook_hits
        logger.info(f"Webhook #{hits} 触发，立即轮询...")
        threading.Thread(target=_poll_now, daemon=True).start()
        self.send_response(200)
        self.end_headers()
        self.wfile.write(b'accepted')

    def log_message(self, fmt, *args):
        pass


def find_free_port(start_port, host='0.0.0.0', max_tries=5):
    import socket
    for i in range(max_tries):
        port = start_port + i
        try:
            s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            s.bind((host, port))
            s.close()
            return port
        except OSError:
            continue
    return None


def _serve(handler, port, name):
    try:
        server = socketserver.TCPServer((WEBHOOK_HOST, port), handler)
        logger.info(f"{name} on {WEBHOOK_HOST}:{port}")
        server.serve_forever()
    except OSError:
        new_port = find_free_port(port + 1)
        if new_port:
            try:
                server = socketserver.TCPServer((WEBHOOK_HOST, new_port), handler)
                logger.info(f"{name} on port {new_port} (original {port} busy)")
                server.serve_forever()
            except Exception as e:
                logger.warning(f"{name} failed: {e}")
        else:
            logger.warning(f"{name} failed: port {port} busy, no fallback")


def start_webhook_server():
    _serve(WebhookHandler, WEBHOOK_PORT, "Webhook HTTP server")


# ==================== 局域网命令服务器 ====================
class LanCommandHandler(http.server.BaseHTTPRequestHandler):
    def _check_auth(self):
        """LAN 接口鉴权（v48 fail-closed）。
        规则：IP 白名单不匹配 -> 拒绝；LAN_REQUIRE_AUTH 开启且 token 未配置 -> 拒绝（不再放行）；
        已配置 token -> 强制比对 X-LAN-Token / Authorization，不匹配拒绝。
        返回 (ok, reason)，reason 用于日志定位是 IP 还是 token 导致。"""
        client_ip = self.client_address[0]
        if LAN_ALLOWED_IPS and client_ip not in LAN_ALLOWED_IPS:
            return False, f"ip_not_allowed:{client_ip}"
        if not LAN_AUTH_TOKEN:
            if LAN_REQUIRE_AUTH:
                return False, "token_not_configured(fail-closed)"
            return True, "auth_disabled_by_env"
        supplied = self.headers.get("X-LAN-Token") or self.headers.get("Authorization", "") or ""
        if supplied.startswith("Bearer "):
            supplied = supplied[7:]
        supplied = supplied.strip()
        if not supplied:
            return False, "token_missing"
        if not hmac.compare_digest(supplied, LAN_AUTH_TOKEN):
            return False, "token_mismatch"
        return True, "ok"

    def _deny(self, code):
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        try:
            self.wfile.write(json.dumps({"error": "unauthorized"}).encode())
        except Exception:
            pass

    def do_GET(self):
        # v48: /health 免鉴权（仅回存活概要），其余端点一律 fail-closed
        if self.path.split("?")[0] == '/health':
            self._send_json(200, {"ok": True, "service": "gitee_phone_control", "version": VERSION,
                                  "pid": os.getpid(), "uptime": int(time.time() - _PROC_START_TS),
                                  "processed": len(processed), "dedup": dedup_config.status(),
                                  "memory": memory_store.get_stats()})
            return
        _ok, _why = self._check_auth()
        if not _ok:
            logger.warning(f"LAN GET 未授权访问拒绝: {self.client_address[0]}{self.path} 原因={_why}")
            self._deny(403)
            return
        if self.path == '/health':
            self._send_json(200, {"ok": True, "service": "gitee_phone_control", "version": "43.0",
                                  "uptime_pid": os.getpid(), "dedup": dedup_config.status(),
                                  "memory": memory_store.get_stats()})
        elif self.path.startswith('/logs'):
            self._handle_get_logs()
        elif self.path == '/transit/list':
            self._send_json(200, {"count": len(transit_mgr.list_transit_files()),
                                  "files": transit_mgr.list_transit_files()})
        elif self.path == '/dedup_status':
            self._send_json(200, dedup_config.status())
        elif self.path == '/memory/status':
            self._send_json(200, memory_store.get_stats())
        elif self.path == '/memory/failures':
            self._send_json(200, {"failures": memory_store.get_recent_failures()})
        else:
            self.send_response(404)
            self.end_headers()

    def do_POST(self):
        if self.path != '/webhook':
            _ok, _why = self._check_auth()
            if not _ok:
                logger.warning(f"LAN POST 未授权访问拒绝: {self.client_address[0]}{self.path} 原因={_why}")
                self._deny(403)
                return
        if self.path == '/execute':
            self._handle_execute()
        elif self.path == '/receive_record':
            self._handle_receive_record()
        elif self.path == '/webhook':
            length = int(self.headers.get('Content-Length', 0))
            self.rfile.read(length)
            threading.Thread(target=_poll_now, daemon=True).start()
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b'accepted')
        elif self.path == '/transit/upload':
            self._handle_transit_upload()
        elif self.path == '/dedup_status':
            self._handle_dedup_update()
        else:
            self.send_response(404)
            self.end_headers()

    def _handle_execute(self):
        length = int(self.headers.get('Content-Length', 0))
        body = self.rfile.read(length)
        try:
            req = json.loads(body.decode('utf-8'))
        except Exception:
            self.send_response(400)
            self.end_headers()
            self.wfile.write(b'Invalid JSON')
            return
        command = req.get('command', req.get('cmd', ''))
        timeout = req.get('timeout', 90)
        method = req.get('method', 'auto')
        cwd = req.get('cwd', None)
        env = req.get('env', None)
        output_format = req.get('output_format', 'text')
        file_output = req.get('file_output', None)
        dedup_req = req.get('dedup', None)
        if not command:
            self.send_response(400)
            self.end_headers()
            self.wfile.write(b'Missing command')
            return
        do_dedup = dedup_config.is_on("lan_receive") if dedup_req is None else bool(dedup_req)
        if do_dedup:
            cmd_hash = dedup_config.cmd_hash({"command": command, "method": method})
            with lock:
                if cmd_hash in processed:
                    self._send_json(200, {"rc": -3, "stdout": "", "stderr": "dedup: 重复命令已跳过"})
                    return
                processed.add(cmd_hash)
                save_processed(processed)
        logger.info(f"[LAN] executing: {command[:80]}")
        rc, out, err, elapsed = execute_command(command, timeout, method, cwd=cwd, env=env,
                                                output_format=output_format, file_output=file_output)
        self._send_json(200, {'rc': rc, 'stdout': out, 'stderr': err, 'elapsed_ms': elapsed})

    def _handle_transit_upload(self):
        length = int(self.headers.get('Content-Length', 0))
        body = self.rfile.read(length)
        try:
            req = json.loads(body.decode('utf-8'))
        except Exception:
            self.send_response(400)
            self.end_headers()
            return
        local_path = req.get('local_path', '')
        target_path = req.get('target_path', '')
        filename = req.get('filename', None)
        description = req.get('description', '')
        if not local_path or not target_path:
            self.send_response(400)
            self.end_headers()
            self.wfile.write(b'Missing local_path or target_path')
            return
        try:
            result = transit_mgr.upload_file(local_path, target_path, filename, description)
            self._send_json(200, {"status": "uploaded", "transit_id": result.get("transit_id"),
                                  "filename": result.get("filename")})
        except Exception as e:
            self.send_response(500)
            self.end_headers()
            self.wfile.write(f'Error: {e}'.encode())

    def _handle_receive_record(self):
        length = int(self.headers.get('Content-Length', 0))
        body = self.rfile.read(length)
        try:
            record = json.loads(body.decode('utf-8'))
        except Exception:
            self.send_response(400)
            self.end_headers()
            return
        record_brief = {"timestamp": record.get("timestamp", time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())),
                        "command": str(record.get("command", ""))[:100], "method": record.get("method", ""),
                        "rc": record.get("rc", ""), "stdout": str(record.get("stdout", ""))[:200],
                        "stderr": str(record.get("stderr", ""))[:200], "source": record.get("source", "remote")}
        with _execution_log_lock:
            logs_full = _save_logs(EXECUTION_LOG_FILE, _load_logs(EXECUTION_LOG_FILE) + [record])
            logs_brief = _save_logs(EXECUTION_LOG_BRIEF_FILE, _load_logs(EXECUTION_LOG_BRIEF_FILE) + [record_brief])
        self._send_json(200, {"status": "ok", "full_count": len(logs_full), "brief_count": len(logs_brief)})

    def _handle_get_logs(self):
        fmt = "full"
        limit = 20
        if "?" in self.path:
            query = self.path.split("?", 1)[1]
            for kv in query.split("&"):
                if "=" in kv:
                    k, v = kv.split("=", 1)
                    if k == "format" and v in ("full", "brief"):
                        fmt = v
                    elif k == "limit":
                        try:
                            limit = int(v)
                        except Exception:
                            pass
        path = EXECUTION_LOG_FILE if fmt == "full" else EXECUTION_LOG_BRIEF_FILE
        logs = _load_logs(path)
        recent = logs[-limit:] if limit > 0 else logs
        self._send_json(200, {"format": fmt, "total": len(logs), "showing": len(recent), "logs": recent})

    def _handle_dedup_update(self):
        length = int(self.headers.get('Content-Length', 0))
        body = self.rfile.read(length)
        try:
            req = json.loads(body.decode('utf-8'))
        except Exception:
            self.send_response(400)
            self.end_headers()
            return
        if "mode" in req:
            dedup_config.set_mode(req["mode"])
        if "granularity" in req:
            dedup_config.set_granularity(req["granularity"])
        if "category" in req and "state" in req:
            dedup_config.set_category(req["category"], req["state"])
        self._send_json(200, dedup_config.status())

    def _send_json(self, code, data):
        self.send_response(code)
        self.send_header('Content-Type', 'application/json')
        self.end_headers()
        self.wfile.write(json.dumps(data, ensure_ascii=False).encode())

    def log_message(self, fmt, *args):
        pass


def start_lan_server():
    if not LAN_AUTH_TOKEN and not LAN_ALLOWED_IPS:
        logger.warning("LAN_AUTH_TOKEN / LAN_ALLOWED_IPS 均未配置: LAN 接口将完全开放（建议设置 LAN_AUTH_TOKEN=<随机串> 并重启 poller）")
    _serve(LanCommandHandler, LAN_SERVER_PORT, "LAN command server")


# ==================== CLI 推送命令 ====================
def push_commands(cmds, dedup_enabled=True):
    for attempt in range(2):
        try:
            cmd_data, sha, _ = api_get_file(QUEUE_PATH)
            break
        except FileNotFoundError:
            cmd_data, sha = {"queue": []}, None
            break
        except Exception as e:
            logger.warning(f"读取队列失败 (attempt {attempt+1}): {e}")
            if attempt == 0:
                time.sleep(2)
            else:
                cmd_data, sha = {"queue": []}, None
    queue, key = get_queue_and_key(cmd_data)
    queue = _sanitize_queue(queue)
    existing_hashes = {dedup_config.cmd_hash(item) for item in queue} if dedup_enabled else set()
    new_cmds = []
    for cmd in cmds:
        if not isinstance(cmd, dict):
            cmd = {"command": str(cmd)}
        if "cmd" in cmd and "command" not in cmd:
            cmd["command"] = cmd.pop("cmd")
        if "cmd_id" not in cmd:
            cmd["cmd_id"] = uuid.uuid4().hex
        else:
            cmd["cmd_id"] = str(cmd["cmd_id"])
        cmd.pop("id", None)
        cmd.setdefault("created_at", time.time())
        h = dedup_config.cmd_hash(cmd)
        if dedup_enabled and h in existing_hashes:
            continue
        existing_hashes.add(h)
        new_cmds.append(cmd)
    if not new_cmds:
        print("所有命令均已存在，无需推送")
        return []
    queue.extend(new_cmds)
    for attempt in range(3):
        try:
            api_put_file(QUEUE_PATH, {"queue": queue}, sha, f"push {len(new_cmds)} commands")
            break
        except Exception as e:
            logger.warning(f"推送失败 (attempt {attempt+1}): {e}")
            time.sleep(exponential_backoff(attempt))
    print(f"推送 {len(new_cmds)} 条命令")
    return new_cmds


# ==================== 等待结果 ====================
def wait_for_result(cmd_id, timeout=180):
    target = str(cmd_id)[:12].lower()
    deadline = time.time() + timeout
    for r in _load_local_results().get("results", []):
        if str(r.get("cmd_id", ""))[:12].lower() == target:
            return r
    attempt = 0
    while time.time() < deadline:
        try:
            res_data, _, _ = api_get_file(RESULT_PATH)
            for r in res_data.get("results", []):
                if str(r.get("cmd_id", ""))[:12].lower() == target:
                    return r
        except Exception:
            pass
        delay = min(2 ** attempt, 10)
        attempt += 1
        time.sleep(delay)
    return None


# ==================== 诊断 ====================
def doctor():
    print(f"\n系统诊断报告 {VERSION}")
    print("=" * 60)
    print("\n本地文件:")
    for path, label in [(LOCAL_RESULT_FILE, "结果队列"), (PERSISTENT_PROCESSED_FILE, "去重集合"),
                        (EXECUTION_LOG_FILE, "执行记录(完整)"), (EXECUTION_LOG_BRIEF_FILE, "执行记录(精简)"),
                        (LOCK_FILE, "进程锁"), (TRANSIT_PROCESSED_FILE, "中转已处理"),
                        (os.path.join(MEMORY_DIR, "snapshot.json"), "记忆快照"),
                        (os.path.join(MEMORY_DIR, "checkpoint.json"), "记忆检查点"),
                        (os.path.join(MEMORY_DIR, "events.log"), "记忆事件流")]:
        if os.path.exists(path):
            print(f"  [OK] {label}: {os.path.basename(path)} ({os.path.getsize(path)}B)")
        else:
            print(f"  [--] {label}: {os.path.basename(path)} (不存在)")
    print("\nGitee 连通性:")
    for path in [QUEUE_PATH, RESULT_PATH]:
        try:
            api_get_file(path)
            print(f"  [OK] {path}: 可读")
        except FileNotFoundError:
            print(f"  [!!] {path}: 不存在（将自动创建）")
        except Exception as e:
            print(f"  [XX] {path}: {e}")
    print(f"\n中转文件夹 ({TRANSIT_DIR}):")
    try:
        files = transit_mgr.list_transit_files()
        if files:
            for f in files:
                print(f"  [..] {f['name']} ({f['size']}B)")
        else:
            print("  [--] 空")
    except Exception as e:
        print(f"  [XX] {e}")
    print("\n记忆系统:")
    stats = memory_store.get_stats()
    print(f"  成功={stats['total_success']} 失败={stats['total_failed']} 超时={stats['total_timeout']}")
    print(f"  连续失败={stats['consecutive_failures']}")
    if stats['last_failure_reason']:
        print(f"  最后失败原因: {stats['last_failure_reason'][:80]}")
    print("\n进程状态:")
    if os.path.exists(LOCK_FILE):
        try:
            pid = int(open(LOCK_FILE).read().strip())
            try:
                os.kill(pid, 0)
                print(f"  [OK] Poller 运行中 (PID={pid})")
            except ProcessLookupError:
                print(f"  [!!] 残留锁 (PID={pid})")
        except Exception as e:
            print(f"  [!!] 锁文件异常: {e}")
    else:
        print("  [--] 无锁文件（poller 未运行）")
    print(f"\n去重配置: {dedup_config.status()}")
    print(f"中转 TTL: {TRANSIT_TTL_HOURS} 小时")
    print(f"HTTP 后端: {'requests' if HAS_REQUESTS else 'urllib (降级模式)'}")
    print(f"云端结果上限: {MEMORY_MAX_RESULTS_CLOUD}条")
    print(f"失败对比窗口: {MEMORY_COMPARE_WINDOW}条")
    print("=" * 60)


# ==================== Poller 启动 ====================
def _startup_self_check():
    logger.info("启动自检...")
    try:
        api_get_file(QUEUE_PATH)
        logger.info("Gitee 连通正常")
    except FileNotFoundError:
        logger.info("cmd_queue.json 不存在，将自动创建")
    except Exception as e:
        logger.warning(f"Gitee 连通异常: {e}")
    try:
        transit_mgr.list_transit_files()
        logger.info(f"中转文件夹 '{TRANSIT_DIR}' 可访问")
    except Exception:
        logger.info("中转文件夹将在首次上传时创建")
    for path in [HOME_DIR, PROJECT_DIR, MEMORY_DIR]:
        if os.path.isdir(path):
            logger.info(f"目录存在: {path}")
        else:
            os.makedirs(path, exist_ok=True)
            logger.info(f"目录已创建: {path}")
    logger.info("自检完成")


def run_poller():
    logger.info("=" * 60)
    logger.info(f"poller {VERSION} | repo: {OWNER}/{REPO}")
    logger.info(f"中转: {TRANSIT_DIR}/ | TTL: {TRANSIT_TTL_HOURS}h")
    logger.info(f"记忆: 云端{MEMORY_MAX_RESULTS_CLOUD}条 | 对比窗口{MEMORY_COMPARE_WINDOW}条")
    logger.info(f"后端: {'requests' if HAS_REQUESTS else 'urllib'}")
    logger.info("=" * 60)
    _startup_self_check()
    if not _acquire_lock():
        sys.exit(1)
    try:
        threading.Thread(target=_cmd_worker_loop, daemon=True).start()
        threading.Thread(target=_backup_worker_loop, daemon=True).start()
        threading.Thread(target=_receipt_worker_loop, name="receipt-worker", daemon=True).start()
        logger.info(f"relay completion v2 | TTL={RECEIPT_TTL_SECONDS}s | "
                    f"HMAC={'on' if RELAY_HMAC_KEY else 'off'} | schema={RELAY_SCHEMA_VERSION}")
        for starter in (start_webhook_server, start_lan_server):
            try:
                threading.Thread(target=starter, daemon=True).start()
            except Exception as e:
                logger.warning(f"服务启动失败: {e}")
        try:
            transit_mgr.clean_expired()
        except Exception:
            pass
        crash_count = 0
        while True:
            try:
                main_poll_loop()
                crash_count = 0
            except KeyboardInterrupt:
                raise
            except SystemExit as e:
                logger.error(f"SystemExit caught ({e})，poller 继续运行")
                time.sleep(3)
            except BaseException as e:
                crash_count += 1
                logger.critical(f"main loop crashed #{crash_count}: {e}")
                if crash_count >= 5:
                    logger.critical("连续崩溃5次，暂停90s后重新尝试")
                    time.sleep(90)
                    crash_count = 0
                else:
                    time.sleep(3 * crash_count)
    finally:
        memory_store.save_snapshot()
        _release_lock()


# ==================== CLI 命令处理 ====================
def cli_exec(args):
    if getattr(args, 'mcp', False):
        try:
            client = MCPClient()
            result = client.call_tool("exec", {"command": args.command, "timeout": args.timeout,
                                               "method": args.method}, timeout=args.timeout + 10)
            print(result.get("content", [{}])[0].get("text", ""))
            client.close()
            return
        except Exception as e:
            logger.warning(f"MCP 不可用 ({e})，回退到 Gitee 队列...")
    cmd = {"command": args.command, "method": args.method, "timeout": args.timeout,
           "cmd_id": uuid.uuid4().hex}
    env_parsed = _parse_env_arg(getattr(args, 'env', None))
    for key, val in (("cwd", getattr(args, 'cwd', None)), ("env", env_parsed),
                     ("output_format", getattr(args, 'output_format', None)),
                     ("file_output", getattr(args, 'file_output', None))):
        if val:
            cmd[key] = val
    dedup = not getattr(args, 'allow_duplicate', False)
    push_commands([cmd], dedup=dedup)
    print(f"已推送命令 [{cmd['cmd_id'][:12]}]")
    if getattr(args, 'no_wait', False):
        return
    print("等待结果...")
    result = wait_for_result(cmd["cmd_id"], timeout=args.timeout + 30)
    if result:
        print(f"完成 (rc={result.get('rc')})")
        print(result.get("stdout", ""))
        if result.get("stderr"):
            print("STDERR:", result.get("stderr"))
    else:
        print("超时未获得结果")


def cli_push(args):
    cmds = []
    if args.batch:
        with open(args.batch) as f:
            cmds = json.load(f)
    elif args.command:
        cmds = [{"command": " ".join(args.command), "timeout": args.timeout, "method": args.method}]
    else:
        print("请提供 --batch 或 command 参数")
        return
    dedup = not getattr(args, 'allow_duplicate', False)
    push_commands(cmds, dedup=dedup)


def cli_queue():
    try:
        cmd_data, _, _ = api_get_file(QUEUE_PATH)
        queue, _ = get_queue_and_key(cmd_data)
        queue = _sanitize_queue(queue)
        print(f"待处理命令数: {len(queue)}")
        for i, item in enumerate(queue[:10]):
            print(f"  {i+1}. [{_get_item_id(item)}] {item.get('command', item.get('cmd', ''))[:60]}")
    except FileNotFoundError:
        print("队列为空")


def cli_result(args):
    try:
        results = _load_local_results().get("results", [])
        print(f"本地结果数: {len(results)} (云端只保留{MEMORY_MAX_RESULTS_CLOUD}条)")
        for r in results[-10:]:
            cid = str(r.get('cmd_id', '?'))[:12]
            print(f"  [{cid}] rc={r.get('rc')} | {str(r.get('command', ''))[:60]}")
    except Exception:
        print("暂无结果")


def cli_status(args):
    try:
        api_get_file(QUEUE_PATH)
        print("Gitee 连通正常")
    except Exception as e:
        print(f"连接失败: {e}")


def cli_repair(args):
    path = getattr(args, 'path', RESULT_PATH) or RESULT_PATH
    force = getattr(args, 'force', False)
    try:
        api_get_file(path)
        if not force:
            print(f"{path} 可读，无需修复（使用 --force 强制重建）")
            return
    except Exception:
        pass
    empty = {"results": [], "updated": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}
    try:
        api_put_file(path, empty, None, "manual repair")
        print(f"{path} 已重建")
    except Exception as e:
        print(f"修复失败: {e}")


def cli_dedup(args):
    sub = getattr(args, 'dedup_sub', None)
    if sub == 'status':
        print(f"去重状态: {json.dumps(dedup_config.status(), indent=2)}")
    elif sub == 'on':
        dedup_config.set_mode('on')
    elif sub == 'off':
        dedup_config.set_mode('off')
    elif sub == 'auto':
        dedup_config.set_mode('auto')
    elif sub == 'clear-cache':
        global processed
        processed = set()
        save_processed(processed)
        print("去重缓存已清空")
    else:
        print("用法: dedup [status|on|off|auto|clear-cache]")


# ==================== 中转文件 CLI ====================
def cli_push_file(args):
    local_path = args.local_path
    target_path = args.target_path
    filename = getattr(args, 'filename', None)
    description = getattr(args, 'description', '') or f"repair: {os.path.basename(local_path)}"
    if not os.path.exists(local_path):
        print(f"本地文件不存在: {local_path}")
        return
    file_size = os.path.getsize(local_path)
    print(f"推送修复文件到中转文件夹... 本地: {local_path} ({file_size}B) 目标: {target_path}")
    try:
        result = transit_mgr.upload_file(local_path, target_path, filename, description)
        print(f"推送成功! Transit ID: {result['transit_id']} 过期: {result['expires_at']}")
        print("手机端会自动检测 -> 备份原文件 -> 替换")
    except Exception as e:
        print(f"推送失败: {e}")


def cli_push_content(args):
    content = args.content
    target_path = args.target_path
    filename = args.filename or f"content_{int(time.time())}.txt"
    print(f"推送内容到中转文件夹... 内容长度: {len(content)} 目标: {target_path}")
    try:
        result = transit_mgr.upload_content(content, target_path, filename, "pushed from CLI")
        print(f"推送成功! Transit ID: {result['transit_id']}")
    except Exception as e:
        print(f"推送失败: {e}")


def cli_transit_list(args):
    files = transit_mgr.list_transit_files()
    if not files:
        print("中转文件夹为空")
        return
    print(f"中转文件夹 ({TRANSIT_DIR}): {len(files)} 个文件")
    for f in files:
        size_str = f"{f['size']}B" if f['size'] < 1024 else f"{f['size']/1024:.1f}KB"
        print(f"  {f['name']} ({size_str})")


def cli_transit_clean(args):
    print(f"清理过期中转文件 (TTL={TRANSIT_TTL_HOURS}h)...")
    cleaned = transit_mgr.clean_expired()
    print(f"删除 {cleaned} 个过期文件")


def cli_transit_pull(args):
    filename = args.filename
    local_path = args.local_path or f"./{filename}"
    print(f"下载中转文件: {filename}")
    try:
        data, _ = transit_mgr.download_transit_file(filename)
        if not isinstance(data, dict):
            print("文件格式无效")
            return
        raw = base64.b64decode(data.get("content_base64", ""))
        os.makedirs(os.path.dirname(local_path) or ".", exist_ok=True)
        with open(local_path, "wb") as f:
            f.write(raw)
        print(f"下载完成: {local_path} ({len(raw)}B)")
    except Exception as e:
        print(f"下载失败: {e}")


# ==================== 记忆 CLI ====================
def cli_memory(args):
    sub = getattr(args, 'memory_sub', 'status')
    if sub == 'status':
        stats = memory_store.get_stats()
        print("记忆状态:")
        print(f"  总执行: {stats['total_executed']}")
        print(f"  成功: {stats['total_success']}")
        print(f"  失败: {stats['total_failed']}")
        print(f"  超时: {stats['total_timeout']}")
        print(f"  连续失败: {stats['consecutive_failures']}")
        if stats['last_failure_reason']:
            print(f"  最后失败: {stats['last_failure_reason'][:80]}")
    elif sub == 'snapshot':
        memory_store.save_snapshot()
        print("快照已手动保存")
    elif sub == 'compare':
        try:
            cmd_data, _, _ = api_get_file(QUEUE_PATH)
            queue, _ = get_queue_and_key(cmd_data)
            comparison = memory_store.compare_with_queue(queue)
            print("队列对比:")
            print(f"  待执行: {len(comparison['pending'])}")
            print(f"  已成功: {len(comparison['succeeded'])}")
            print(f"  失败: {len(comparison['failed'])}")
            print(f"  超时: {len(comparison['timed_out'])}")
            print(f"  失败率: {comparison['failure_rate']:.1f}%")
            for item in (comparison['failed'] + comparison['timed_out'])[-6:]:
                print(f"  [{_get_item_id(item)}] {item.get('command', '')[:60]}")
        except Exception as e:
            print(f"对比失败: {e}")
    elif sub == 'failures':
        failures = memory_store.get_recent_failures()
        if not failures:
            print("最近没有失败记录")
        else:
            print(f"最近 {len(failures)} 条失败:")
            for r in failures:
                print(f"  [{str(r.get('cmd_id', ''))[:12]}] rc={r.get('rc')} | {r.get('stderr', '')[:80]}")
    elif sub == 'retry-failed':
        try:
            cmd_data, _, _ = api_get_file(QUEUE_PATH)
            queue, _ = get_queue_and_key(cmd_data)
            comparison = memory_store.compare_with_queue(queue)
            to_retry = comparison['failed'] + comparison['timed_out']
            if not to_retry:
                print("没有需要重试的命令")
                return
            new_cmds = []
            for item in to_retry:
                new_cmd = dict(item)
                new_cmd["cmd_id"] = uuid.uuid4().hex
                new_cmd["timeout"] = max(item.get("timeout", 90) * 2, 180)
                new_cmds.append(new_cmd)
            push_commands(new_cmds, dedup=False)
            print(f"已推送 {len(new_cmds)} 条重试命令 (超时加倍)")
        except Exception as e:
            print(f"重试失败: {e}")
    elif sub == 'clear':
        memory_store.clear()
        print("记忆已清空")
    else:
        print("用法: memory [status|snapshot|compare|failures|retry-failed|clear]")


# ==================== 入口 ====================
def main():
    os.environ.setdefault("MV_RELAY_PID", str(os.getpid()))
    os.environ.setdefault("MV_RELAY_VERSION", VERSION)
    if len(sys.argv) > 1:
        mode = sys.argv[1]
        if mode == "poller":
            run_poller()
            return
        parser = argparse.ArgumentParser(prog=f"gitee_phone_control.py {VERSION}")
        sub = parser.add_subparsers(dest="cmd")
        p_exec = sub.add_parser("exec")
        p_exec.add_argument("command", nargs="?", default="")
        p_exec.add_argument("-m", "--method", default="auto", choices=["auto", "adb", "rish", "shell"])
        p_exec.add_argument("-t", "--timeout", type=int, default=90)
        p_exec.add_argument("--no-wait", action="store_true")
        p_exec.add_argument("--mcp", action="store_true")
        p_exec.add_argument("--allow-duplicate", action="store_true")
        p_exec.add_argument("--cwd", default=None)
        p_exec.add_argument("--env", default=None)
        p_exec.add_argument("--output-format", choices=["text", "base64"], default=None)
        p_exec.add_argument("--file-output", default=None)
        p_push = sub.add_parser("push")
        p_push.add_argument("command", nargs="*")
        p_push.add_argument("--batch", help="JSON file with commands array")
        p_push.add_argument("--method", default="auto")
        p_push.add_argument("--timeout", type=int, default=90)
        p_push.add_argument("--allow-duplicate", action="store_true")
        sub.add_parser("queue")
        p_res = sub.add_parser("result")
        sub.add_parser("status")
        p_pf = sub.add_parser("push-file", help="修复文件后推送到中转文件夹")
        p_pf.add_argument("local_path", help="本地修复好的文件路径")
        p_pf.add_argument("target_path", help="手机端目标路径")
        p_pf.add_argument("--filename", help="中转文件名")
        p_pf.add_argument("--description", default="")
        p_pc = sub.add_parser("push-content", help="推送字符串内容到中转文件夹")
        p_pc.add_argument("content", help="内容字符串")
        p_pc.add_argument("target_path", help="手机端目标路径")
        p_pc.add_argument("--filename", help="文件名")
        p_tl = sub.add_parser("transit-list", help="列出中转文件夹")
        p_tc = sub.add_parser("transit-clean", help="清理过期文件")
        p_tp = sub.add_parser("transit-pull", help="下载中转文件")
        p_tp.add_argument("filename")
        p_tp.add_argument("--local-path", help="保存路径")
        p_mem = sub.add_parser("memory", help="记忆系统管理")
        p_mem.add_argument("memory_sub", nargs="?", default="status")
        p_repair = sub.add_parser("repair")
        p_repair.add_argument("--path", default=RESULT_PATH)
        p_repair.add_argument("--force", action="store_true")
        p_dedup = sub.add_parser("dedup")
        p_dedup.add_argument("dedup_sub", nargs="?", default="status")
        sub.add_parser("doctor")
        args = parser.parse_args(sys.argv[1:])
        cmd = args.cmd
        if cmd == "exec":
            cli_exec(args)
        elif cmd == "push":
            cli_push(args)
        elif cmd == "queue":
            cli_queue()
        elif cmd == "result":
            cli_result(args)
        elif cmd == "status":
            cli_status(args)
        elif cmd == "push-file":
            cli_push_file(args)
        elif cmd == "push-content":
            cli_push_content(args)
        elif cmd == "transit-list":
            cli_transit_list(args)
        elif cmd == "transit-clean":
            cli_transit_clean(args)
        elif cmd == "transit-pull":
            cli_transit_pull(args)
        elif cmd == "memory":
            cli_memory(args)
        elif cmd == "repair":
            cli_repair(args)
        elif cmd == "dedup":
            cli_dedup(args)
        elif cmd == "doctor":
            doctor()
        else:
            parser.print_help()
        return
    _interactive_menu()


def _interactive_menu():
    """交互式控制菜单"""
    while True:
        os.system('clear' if os.name != 'nt' else 'cls')
        stats = memory_store.get_stats()
        ds = dedup_config.status()
        print()
        print("=" * 58)
        print(f"  Phone Automation Control {VERSION}")
        print(f"  repo: {OWNER}/{REPO}")
        print("=" * 58)
        print(f"记忆: 成功={stats['total_success']} 失败={stats['total_failed']} 超时={stats['total_timeout']}")
        print(f"去重: 全局={ds['global_mode']} | 粒度={ds['granularity']}")
        print(f"中转: {TRANSIT_DIR}/ | TTL={TRANSIT_TTL_HOURS}h")
        print(f"后端: {'requests' if HAS_REQUESTS else 'urllib(降级)'}")
        print()
        print("  [1] 启动轮询守护进程")
        print("  [2] 执行命令 (推送到 Gitee 队列)")
        print("  [3] 推送命令到队列")
        print("  [4] 中转文件管理 (修复->推送->手机拉取)")
        print("  [5] 记忆管理 (断点续传/失败对比)")
        print("  [6] 系统诊断 (doctor)")
        print("  [7] 修复 Gitee 文件")
        print("  [8] 查看执行日志 & 失败对比")
        print("  [9] 去重管理")
        print("  [0] 退出")
        print()
        try:
            choice = input("请选择 [0-9]: ").strip()
        except EOFError:
            break
        if choice == "1":
            print("启动轮询（Ctrl+C 停止）...")
            try:
                run_poller()
            except KeyboardInterrupt:
                print("已停止")
        elif choice == "2":
            cmd_str = input("请输入命令: ").strip()
            if not cmd_str:
                print("命令不能为空")
                continue
            use_mcp = input("使用 MCP？(y/N): ").strip().lower() == 'y'
            timeout = input("超时(秒，默认90): ").strip()
            timeout = int(timeout) if timeout.isdigit() else 90
            cli_exec(SimpleNamespace(command=cmd_str, method="auto", timeout=timeout, no_wait=False,
                                     mcp=use_mcp, allow_duplicate=False, cwd=None, env=None,
                                     output_format=None, file_output=None))
        elif choice == "3":
            cmd_str = input("请输入要推送的命令: ").strip()
            if not cmd_str:
                print("命令不能为空")
                continue
            allow_dup = input("允许重复？(y/N): ").strip().lower() == 'y'
            push_commands([{"command": cmd_str}], dedup=not allow_dup)
        elif choice == "4":
            _transit_menu()
        elif choice == "5":
            _memory_menu()
        elif choice == "6":
            doctor()
        elif choice == "7":
            force = input("强制重建？(y/N): ").strip().lower() == 'y'
            cli_repair(SimpleNamespace(path=RESULT_PATH, force=force))
        elif choice == "8":
            _show_recent_results()
            _show_recent_failures()
        elif choice == "9":
            _dedup_menu()
        elif choice == "0":
            print("再见")
            break
        else:
            print("无效输入")
        try:
            input("\n按 Enter 继续...")
        except EOFError:
            break


def _transit_menu():
    while True:
        print()
        print("=" * 46)
        print("  中转文件管理 (修复->推送->手机拉取)")
        print("=" * 46)
        print("  [1] 推送修复文件 (本地->Gitee中转)")
        print("  [2] 推送文本内容")
        print("  [3] 列出中转文件夹")
        print("  [4] 清理过期文件")
        print("  [5] 下载中转文件到本地")
        print("  [0] 返回主菜单")
        print()
        try:
            c = input("选择 [0-5]: ").strip()
        except EOFError:
            break
        if c == "1":
            local = input("本地文件路径(已修复好的): ").strip()
            target = input("手机端目标路径: ").strip()
            if not local or not target:
                print("路径不能为空")
                continue
            fname = input("中转文件名(留空=原文件名): ").strip() or None
            desc = input("描述(可选): ").strip() or ""
            cli_push_file(SimpleNamespace(local_path=local, target_path=target, filename=fname, description=desc))
        elif c == "2":
            content = input("输入内容: ").strip()
            target = input("手机端目标路径: ").strip()
            fname = input("文件名(如 script.sh): ").strip()
            if not content or not target or not fname:
                print("内容/目标/文件名均不能为空")
                continue
            cli_push_content(SimpleNamespace(content=content, target_path=target, filename=fname))
        elif c == "3":
            cli_transit_list(None)
        elif c == "4":
            cli_transit_clean(None)
        elif c == "5":
            fname = input("中转文件名: ").strip()
            local = input("保存到本地路径(留空=当前目录): ").strip() or None
            cli_transit_pull(SimpleNamespace(filename=fname, local_path=local))
        elif c == "0":
            break


def _memory_menu():
    while True:
        stats = memory_store.get_stats()
        print()
        print("=" * 46)
        print("  记忆管理 (断点续传/失败对比)")
        print("=" * 46)
        print(f"  成功={stats['total_success']} 失败={stats['total_failed']} 超时={stats['total_timeout']}")
        print(f"  连续失败={stats['consecutive_failures']}")
        print("  [1] 状态")
        print("  [2] 手动快照")
        print("  [3] 对比队列(找出失败/未执行)")
        print("  [4] 查看最近失败")
        print("  [5] 重试所有失败命令")
        print("  [6] 清空记忆")
        print("  [0] 返回")
        try:
            c = input("选择: ").strip()
        except EOFError:
            break
        if c == "1":
            cli_memory(SimpleNamespace(memory_sub='status'))
        elif c == "2":
            cli_memory(SimpleNamespace(memory_sub='snapshot'))
        elif c == "3":
            cli_memory(SimpleNamespace(memory_sub='compare'))
        elif c == "4":
            cli_memory(SimpleNamespace(memory_sub='failures'))
        elif c == "5":
            cli_memory(SimpleNamespace(memory_sub='retry-failed'))
        elif c == "6":
            confirm = input("确认清空所有记忆？(yes/N): ").strip()
            if confirm == 'yes':
                cli_memory(SimpleNamespace(memory_sub='clear'))
        elif c == "0":
            break


def _dedup_menu():
    while True:
        ds = dedup_config.status()
        print(f"\n去重管理 - 全局={ds['global_mode']} | 粒度={ds['granularity']}")
        print("  [1] 全局开  [2] 全局关  [3] 自动模式")
        print("  [4] 粒度strict  [5] 粒度loose  [6] 清空缓存  [0] 返回")
        try:
            c = input("选择: ").strip()
        except EOFError:
            break
        if c == "1":
            dedup_config.set_mode("on")
        elif c == "2":
            dedup_config.set_mode("off")
        elif c == "3":
            dedup_config.set_mode("auto")
        elif c == "4":
            dedup_config.set_granularity("strict")
        elif c == "5":
            dedup_config.set_granularity("loose")
        elif c == "6":
            global processed
            processed = set()
            save_processed(processed)
            print("缓存已清空")
        elif c == "0":
            break


def _show_recent_results():
    try:
        results = _load_local_results().get("results", [])
        print(f"\n最近 10 条结果 (云端只同步{MEMORY_MAX_RESULTS_CLOUD}条):")
        print(f"{'编号':<6} {'时间':<20} {'rc':<5} {'命令':<50}")
        print("-" * 85)
        for i, r in enumerate(results[-10:]):
            idx = len(results) - 10 + i + 1
            print(f"[{idx:<4}] {str(r.get('timestamp', '?'))[:19]:<20} {str(r.get('rc', '?')):<5} {str(r.get('command', ''))[:50]}")
    except Exception:
        print("暂无结果")


def _show_recent_failures():
    failures = memory_store.get_recent_failures()
    if not failures:
        print("\n最近没有失败记录")
        return
    print(f"\n最近 {len(failures)} 条失败/超时:")
    for r in failures:
        cid = str(r.get("cmd_id", ""))[:12]
        rc = r.get("rc", 0)
        icon = "[T]" if rc == -1 else "[X]"
        print(f"  {icon} [{cid}] rc={rc} | {str(r.get('stderr', ''))[:60]}")


# ===== arbiter hook v12 begin =====
def _arb_hook_install():
    import json as _j, os as _o, time as _t
    _ST = _o.path.join(_o.path.expanduser("~"), ".relay")
    _LEASE = _o.path.join(_ST, "lease.json")
    _FENCE = _o.path.join(_ST, "fence.json")

    def _rd(p, d):
        try:
            with open(p, "r") as f:
                return _j.load(f)
        except Exception:
            return d

    def _wr(p, o):
        try:
            if not _o.path.isdir(_ST):
                _o.makedirs(_ST, exist_ok=True)
            t = p + ".tmp"
            with open(t, "w") as f:
                _j.dump(o, f)
                f.flush()
                _o.fsync(f.fileno())
            _o.replace(t, p)
        except Exception:
            pass

    _st = {"fence": 0}
    try:
        _st["fence"] = int((_rd(_FENCE, {}) or {}).get("fence", 0) or 0)
    except Exception:
        _st["fence"] = 0

    def _fence_ok(f):
        try:
            f = int(f or 0)
        except Exception:
            return False
        if f <= 0:
            return True
        return f >= _st["fence"]

    def _lease_write(owner="relay", tunnel_up=False):
        _st["fence"] += 1
        _wr(_FENCE, {"fence": _st["fence"], "ts": int(_t.time())})
        d = {"owner": owner, "fence": _st["fence"], "tunnel_up": bool(tunnel_up),
             "issued_at": int(_t.time()), "expire": int(_t.time()) + 90,
             "pid": _o.getpid(), "schema": 1}
        _wr(_LEASE, d)
        return d

    _G = globals()
    _orig_dispatch = _G["dispatch_command"]
    _orig_append = _G["append_result"]
    _orig_put = _G["api_put_file"]
    _orig_hb = _G["heartbeat_report"]

    def _arb_dispatch(item, queue_key="queue"):
        try:
            cid = _G["_get_item_id"](item)
            _f = item.get("fence") if isinstance(item, dict) else None
            if not _fence_ok(_f):
                _G["logger"].warning("FENCE_STALE [%s] local=%s got=%s" % (cid, _st["fence"], _f))
                try:
                    _orig_append({"cmd_id": cid, "method": "arbiter", "rc": 409, "stdout": "",
                                  "stderr": "FENCE_STALE local=%s got=%s" % (_st["fence"], _f),
                                  "timestamp": _t.strftime("%Y-%m-%dT%H:%M:%SZ", _t.gmtime()),
                                  "elapsed_ms": 0, "via": "relay", "attempt_id": cid, "rejected": True})
                except Exception:
                    pass
                try:
                    with _G["lock"]:
                        _G["processed"].add(cid)
                        _G["save_processed"](_G["processed"])
                except Exception:
                    pass
                return False
        except Exception as _e:
            try:
                _G["logger"].warning("arbiter dispatch guard error: %s" % _e)
            except Exception:
                pass
        return _orig_dispatch(item, queue_key)

    def _arb_append(entry):
        try:
            if isinstance(entry, dict):
                entry.setdefault("via", "relay")
                entry.setdefault("attempt_id", str(entry.get("cmd_id") or ""))
                entry.setdefault("fence_seen", _st["fence"])
        except Exception:
            pass
        return _orig_append(entry)

    def _arb_put(path, content, sha=None, msg=""):
        try:
            if path == "heartbeat.json" and isinstance(content, dict):
                _l = _rd(_LEASE, {}) or {}
                content["tunnel"] = {"up": bool(_l.get("tunnel_up")), "ttl": 15,
                                     "checked_at": int(_t.time())}
                content["lease"] = {"owner": _l.get("owner"), "fence": _l.get("fence"),
                                    "expire": _l.get("expire")}
        except Exception:
            pass
        return _orig_put(path, content, sha, msg)

    def _arb_hb(force=False):
        try:
            _lease_write(owner="relay", tunnel_up=False)
        except Exception:
            pass
        return _orig_hb(force)

    # compact: 清理已结算(已有回执或已 processed)的队列条目, 避免幂等命中后残留堆积
    def _arb_compact():
        try:
            _done = set()
            try:
                _rq, _rsha, _ = _G["api_get_file"]("result_queue.json")
                if isinstance(_rq, dict):
                    for _r in (_rq.get("results") or []):
                        if isinstance(_r, dict) and _r.get("cmd_id"):
                            _done.add(_r.get("cmd_id"))
                    for _r in (_rq.get("queue") or []):
                        if isinstance(_r, dict) and _r.get("cmd_id"):
                            _done.add(_r.get("cmd_id"))
            except Exception:
                pass
            _pr = _G.get("processed") or set()
            try:
                _cq, _sha, _ = _G["api_get_file"]("cmd_queue.json")
            except Exception:
                return
            if not isinstance(_cq, dict):
                return
            _q = _cq.get("queue") or []
            if not isinstance(_q, list) or not _q:
                return
            _keep = []
            for _it in _q:
                _cid = None
                try:
                    _cid = _G["_get_item_id"](_it)
                except Exception:
                    _cid = None
                if _cid and (_cid in _done or
                             (_cid in _pr and _cid in _G.get("_relay_acked", set()))):
                    continue
                _keep.append(_it)
            if len(_keep) == len(_q):
                return
            _cq["queue"] = _keep
            _cq["updated"] = _t.strftime("%Y-%m-%dT%H:%M:%SZ", _t.gmtime())
            _G["api_put_file"]("cmd_queue.json", _cq, _sha, "arbiter: compact %d settled" % (len(_q) - len(_keep)))
            _G["logger"].info("ARBITER_COMPACT settled=%d keep=%d" % (len(_q) - len(_keep), len(_keep)))
        except Exception as _ce:
            try:
                _G["logger"].warning("ARBITER_COMPACT_FAIL %s" % _ce)
            except Exception:
                pass

    def _arb_compact_loop():
        _t.sleep(90)
        while True:
            try:
                _arb_compact()
            except Exception:
                pass
            _t.sleep(120)

    try:
        import threading as _th
        _th.Thread(target=_arb_compact_loop, name="arb_compact", daemon=True).start()
        _G["logger"].info("ARBITER_COMPACT_LOOP started")
    except Exception as _te:
        try:
            _G["logger"].warning("ARBITER_COMPACT_LOOP_FAIL %s" % _te)
        except Exception:
            pass

    _G["dispatch_command"] = _arb_dispatch
    _G["append_result"] = _arb_append
    _G["api_put_file"] = _arb_put
    _G["heartbeat_report"] = _arb_hb
    _G["_ARB_HOOK_OK"] = True
    _G["logger"].info("ARBITER_HOOK installed fence=%s" % _st["fence"])


try:
    _arb_hook_install()
except Exception as _e:
    try:
        logger.error("ARBITER_HOOK_FAIL %s: %s" % (type(_e).__name__, _e))
    except Exception:
        print("ARBITER_HOOK_FAIL", _e)
# ===== arbiter hook v12 end =====


if __name__ == "__main__":
    main()
