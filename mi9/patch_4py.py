#!/usr/bin/env python3
# -*- coding: utf-8 -*-
'''
patch_4py.py — 针对真实 4.py v48.1 的「补全」内联补丁。

为什么必须内联（不能再用外挂 4py_patch.py）：
  4.py 末尾 _arb_hook_install() 在 import 时把 globals 里的
  dispatch_command / append_result / api_put_file / heartbeat_report
  全部猴子替换成 _arb_* 包装版。独立补丁模块里定义的同名函数不会被
  这套 hook 看见，三处粘贴也容易和 _arb_compact_loop(120s 清队列) 打架。

本脚本只做 8 处精确字符串替换，输出：
  4_patched.py             可直接替换 MI9 上的 4.py
  4_v48.1_completion.diff  统一 diff，便于人眼 review
  --check                  只校验锚点，不写任何文件

用法:
  python3 patch_4py.py --src /data/inputs/4.py --out ./4_patched.py
  python3 patch_4py.py --check
'''
import argparse, difflib, sys

PATCHES = []
def add(name, old, new):
    PATCHES.append((name, old, new))

# ---- 1. 常量与共享状态（插在 RESULT_PATH 之后）----
add('01-constants',
'''RESULT_PATH = "result_queue.json"
''',
'''RESULT_PATH = "result_queue.json"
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
''')

# ---- 2. 回执构造（插在 append_result 之前）----
add('02-build-receipt',
'''def append_result(result_entry):
    """写入结果: 本地(同步) + 云端备份(异步, 云端合并保留 MEMORY_MAX_RESULTS_CLOUD 条)。"""''',
'''def _relay_sign(obj):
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
    """写入结果: 本地(同步) + 云端备份(异步, 云端合并保留 MEMORY_MAX_RESULTS_CLOUD 条)。"""''')

# ---- 3. append_result 内投递单文件回执队列 ----
add('03-append-enqueue',
'''    try:
        memory_store.record_result(result_entry)
    except Exception as e:
        # v47.4-fix: 记忆系统异常不影响回执链路
        logger.error(f"记忆记录失败(不影响回执): {e}")''',
'''    try:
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
        pass''')

# ---- 4. 单文件回执 worker ----
add('04-receipt-worker',
'''def _backup_worker_loop():''',
'''def _receipt_worker_loop():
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


def _backup_worker_loop():''')

# ---- 5. run_poller 启动 worker ----
add('05-start-worker',
'''        threading.Thread(target=_cmd_worker_loop, daemon=True).start()
        threading.Thread(target=_backup_worker_loop, daemon=True).start()''',
'''        threading.Thread(target=_cmd_worker_loop, daemon=True).start()
        threading.Thread(target=_backup_worker_loop, daemon=True).start()
        threading.Thread(target=_receipt_worker_loop, name="receipt-worker", daemon=True).start()
        logger.info(f"relay completion v2 | TTL={RECEIPT_TTL_SECONDS}s | "
                    f"HMAC={'on' if RELAY_HMAC_KEY else 'off'} | schema={RELAY_SCHEMA_VERSION}")''')

# ---- 6. main_poll_loop: TTL + 负回执 + 未 ack 可见 ----
add('06-ttl-gate',
'''            with lock:
                pending = [item for item in queue if _get_item_id(item) not in processed]''',
'''            with lock:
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
                    pending.append(item)''')

# ---- 7. process_command: ack-before-delete ----
add('07-ack-gate-process',
'''            if removed > 0:
                if isinstance(cmd_data, dict):
                    cmd_data[actual_key] = new_queue
                else:
                    cmd_data = {"queue": new_queue}
                api_put_file(QUEUE_PATH, cmd_data, cmd_sha, f"remove {cid}")
                logger.info(f"queue synced, removed [{cid}] (剩余{len(new_queue)}条)")''',
'''            if removed > 0:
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
                logger.info(f"queue synced, removed [{cid}] (剩余{len(new_queue)}条)")''')

# ---- 8. _arb_compact: 同样以 ack 为前置 ----
add('08-ack-gate-compact',
'''                if _cid and (_cid in _done or _cid in _pr):
                    continue''',
'''                if _cid and (_cid in _done or
                             (_cid in _pr and _cid in _G.get("_relay_acked", set()))):
                    continue''')


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--src', default='/data/inputs/4.py')
    ap.add_argument('--out', default='./4_patched.py')
    ap.add_argument('--diff', default='./4_v48.1_completion.diff')
    ap.add_argument('--check', action='store_true')
    a = ap.parse_args()
    src = open(a.src, encoding='utf-8').read()
    for name, old, new in PATCHES:
        n = src.count(old)
        print(f'[{name}] 锚点命中 {n} 次')
        if n != 1:
            sys.exit(f'❌ {name}: 锚点须唯一命中，实际 {n}')
    if a.check:
        print('✅ 全部 8 处锚点校验通过（未写文件）')
        return
    out = src
    for name, old, new in PATCHES:
        out = out.replace(old, new, 1)
    open(a.out, 'w', encoding='utf-8').write(out)
    d = list(difflib.unified_diff(src.splitlines(True), out.splitlines(True),
                                  fromfile='4.py.orig', tofile='4_patched.py'))
    open(a.diff, 'w', encoding='utf-8').writelines(d)
    print(f'✅ {a.out}: {len(out.splitlines())} 行 ({len(out.encode())} 字节)')
    print(f'✅ {a.diff}: {len(d)} 行 diff')


if __name__ == '__main__':
    main()
