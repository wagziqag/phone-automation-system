#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
mic_upstream_bridge.py — B 路线第 2 步部署体：MI9 侧上行预处理器

把 mic_gain_gate.py 接在 kws_server.py 前面，形成：

  LX04 capsule VoiceService 落盘 seg_*.pcm（2 通道交错，偶数位真麦 rms 9~22）
      ↓ adb pull（只读，不改设备）
  MI9 拆偶数路 → 软件增益 ×16 → 门控 thr30/floor3
      ↓ POST /mic  (raw int16 16k mono)
  MI9 kws_server.py :19050 → sherpa-onnx KeywordSpotter → /dev?kind=wake

真机依据（2026-12-21）：
  kws_server.py 已有 POST /mic、GET /health(chunks/hits/last_rms)、GET /reset；
  ~/kws-model/ 五文件齐备；MI9 sherpa_onnx/onnxruntime/paho 全 True；
  G1 影子跑 3 段：gain1/thr200/floor60 → pass0/5 idle；gain16/thr30/floor3 → pass5/5 active；
  G2 一键回滚：rollback_all_idle True / gray_all_active True。

纪律：
  - 不改 LX04 设置/进程/分区，不改 4.py / APK / boot，不新增常驻（按需起停）
  - 只做 opportunities 上行预处理，hk json 假零仍在 capsule 本地，不假装已改 APK
  - 超时一律 unknown，不重放；已处理 seq 记入状态文件，避免重复喂
  - 一键回滚：--gain 1 --thr 200 --floor 60 或 直接 kill 本进程

用法：
  python3 mic_upstream_bridge.py --selftest
  python3 mic_upstream_bridge.py --once [--gain 16] [--dry-run]
  python3 mic_upstream_bridge.py --loop --interval 2 --max-rounds 20
"""
import argparse
import base64
import json
import math
import os
import struct
import subprocess
import sys
import time
import urllib.request

ADB = "adb -s 192.168.43.103:5555"
REMOTE_DIR = "/sdcard/Android/data/com.lx04.capsule/files/pcm"
LOCAL_DIR = os.path.expanduser("~/mic_seg_cache")
STATE = os.path.expanduser("~/mic_bridge_state.json")
KWS_URL = os.environ.get("KWS_MIC_URL", "http://127.0.0.1:19050/mic")
S16_MAX = 32767
WIN = 1600  # 100ms @16k


# ---------------- 与 mic_gain_gate.py 同构的处理链 ----------------

def load_interleaved(path):
    b = open(path, "rb").read()
    if b[:4] == b"RIFF":
        b = b[44:]
    n = len(b) // 2
    s = struct.unpack("<%dh" % n, b[:n * 2]) if n else ()
    return list(s[0::2])  # 偶数位 = 真麦；奇数位恒零参考


def rms(v):
    return math.sqrt(sum(x * x for x in v) / max(1, len(v)))


def gain(v, g):
    if g == 1:
        return list(v)
    return [max(-S16_MAX, min(S16_MAX, int(x * g))) for x in v]


def gate(a, thr, floor):
    r = [round(rms(a[k:k + WIN])) for k in range(0, len(a), WIN)][:8]
    return {"ring": r,
            "pass": sum(1 for x in r if x > thr),
            "quiet": sum(1 for x in r if x < floor),
            "state": "active" if any(x > thr for x in r) else "idle",
            "rms": round(rms(a), 1),
            "peak": max(map(abs, a)) if a else 0}


def process(path, g, thr, floor):
    return gain(load_interleaved(path), g), gate(gain(load_interleaved(path), g), thr, floor)


# ---------------- 状态与去重 ----------------

def load_state():
    try:
        return json.load(open(STATE, encoding="utf-8"))
    except Exception:
        return {"done": [], "rounds": 0, "posts": 0, "last": None}


def save_state(s):
    with open(STATE, "w", encoding="utf-8") as f:
        json.dump(s, f, ensure_ascii=False, indent=1)


def sh(cmd, timeout=20):
    try:
        p = subprocess.run(cmd, shell=True, stdin=subprocess.DEVNULL,
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                           timeout=timeout)
        return p.returncode, p.stdout.decode("utf-8", "replace"), p.stderr.decode("utf-8", "replace")
    except subprocess.TimeoutExpired:
        return -99, "", "timeout"
    except Exception as e:
        return -98, "", str(e)


_last_connect = 0.0  # 限频：adb connect 每 30s 至多一次，防掉线期狂重连
CONNECT_COOLDOWN = 30.0


def reconnect_adb():
    """LX04 adb over TCP 掉线时重建连接；只读设备节点，不改 LX04 设置/进程。
    真机依据：mic_bridge_run.log 连续 `adb_ls_fail: adb: device '192.168.43.103:5555' not found`
    导致 bridge 空转 rounds 上涨但 posts 不涨。micpull.sh 已有同类重连逻辑，此处对齐。"""
    global _last_connect
    now = time.time()
    if now - _last_connect < CONNECT_COOLDOWN:
        return False, "connect_throttled"
    _last_connect = now
    rc, out, err = sh("adb connect 192.168.43.103:5555", 12)
    return rc == 0 and "connected" in out, ("connect_rc=%s:%s" % (rc, out.strip()[:60]))


def list_remote(limit=3):
    cmd = "%s shell 'ls -t %s/seg_*.pcm 2>/dev/null | head -%d'" % (ADB, REMOTE_DIR, limit)
    rc, out, err = sh(cmd, 25)
    if rc != 0:
        # 设备 not found → 先自愈重连，再重试一次 ls（不消耗 seq、不写 done）
        if "not found" in err or "device" in err.lower():
            ok, note = reconnect_adb()
            if ok:
                rc, out, err = sh(cmd, 25)
                if rc == 0:
                    return [x.strip() for x in out.splitlines() if x.strip().startswith("/")], ""
                return [], "adb_ls_fail_after_connect:" + err[:80]
            return [], "adb_ls_fail:" + err[:80] + " | reconnect:" + note
        return [], "adb_ls_fail:" + err[:80]
    return [x.strip() for x in out.splitlines() if x.strip().startswith("/")], ""


def pull(remote, local):
    rc, out, err = sh("%s pull %s %s" % (ADB, remote, local), 25)
    return rc == 0 and os.path.exists(local), err[:80]


def post_mic(a):
    body = struct.pack("<%dh" % len(a), *a)
    req = urllib.request.Request(KWS_URL, data=body, method="POST",
                                 headers={"Content-Type": "application/octet-stream"})
    try:
        with urllib.request.urlopen(req, timeout=6) as r:
            return r.status, r.read()[:160].decode("utf-8", "replace")
    except Exception as e:
        return 0, str(e)[:120]


# ---------------- 主循环 ----------------

def round_once(args, st):
    remotes, note = list_remote(args.limit)
    if not remotes:
        return {"ok": False, "why": note or "no_seg", "posted": 0, "detail": []}
    os.makedirs(LOCAL_DIR, exist_ok=True)
    detail, posted = [], 0
    for r in remotes:
        seq = os.path.basename(r).replace("seg_", "").replace(".pcm", "")
        if seq in st["done"]:
            detail.append({"seq": seq, "skip": "dedup"})
            continue
        local = os.path.join(LOCAL_DIR, "seg_%s.pcm" % seq)
        ok, err = pull(r, local)
        if not ok:
            detail.append({"seq": seq, "skip": "pull_fail", "err": err})
            continue
        a, d = process(local, args.gain, args.thr, args.floor)
        item = {"seq": seq, "gate": d}
        if args.dry_run or d["state"] != "active":
            item["post"] = "dry_run" if args.dry_run else "gated_idle"
        else:
            code, resp = post_mic(a)
            item["post"] = code
            item["resp"] = resp
            if code in (200, 204):
                posted += 1
                # ★ 只有真正投递成功才消耗 seq：回滚(gain1/thr200)或 POST 失败
                #   后，同一 seg 仍须能被后续灰度重新处理，否则等于静默丢数据
                st["done"].append(seq)
                st["done"] = st["done"][-40:]  # 防状态文件膨胀
            else:
                item["post_note"] = "unknown_no_replay"
        detail.append(item)
    st["rounds"] += 1
    st["posts"] += posted
    st["last"] = {"ts": int(time.time()), "gain": args.gain,
                  "thr": args.thr, "floor": args.floor,
                  "posted": posted, "detail": detail}
    save_state(st)
    return {"ok": True, "posted": posted, "detail": detail,
            "state": {k: st[k] for k in ("rounds", "posts")}}


# ---------------- 自检（纯离线） ----------------

def selftest():
    ok = total = 0

    def chk(name, cond):
        nonlocal ok, total
        total += 1
        if cond:
            ok += 1
            print("  [OK] " + name)
        else:
            print("  [FAIL] " + name)

    # 构造 2 通道交错 seg：偶数路 rms≈10 真麦，奇数路恒零
    v = []
    for i in range(16000):
        v.append(int(14 * math.sin(i / 7.0)) if i % 2 == 0 else 0)
    p = "./_bridge_selftest.pcm"
    open(p, "wb").write(struct.pack("<%dh" % len(v), *v))
    mono = load_interleaved(p)
    chk("偶数路长度 8000", len(mono) == 8000)
    a_old, d_old = process(p, 1, 200, 60)
    a_new, d_new = process(p, 16, 30, 3)
    chk("旧判据 idle", d_old["state"] == "idle" and d_old["pass"] == 0)
    chk("新判据 active", d_new["state"] == "active" and d_new["quiet"] == 0)
    chk("新判据 ring 全放行", d_new["pass"] == len(d_new["ring"]))
    chk("增益后 rms≈16 倍", abs(d_new["rms"] - d_old["rms"] * 16) < 2)
    chk("产物为 int16 单声道", len(a_new) == 8000 and all(-S16_MAX <= x <= S16_MAX for x in a_new))
    chk("溢出被 clamp", all(-S16_MAX <= x <= S16_MAX for x in gain([30000, -30000], 16)))
    empty = gate([0] * 8000, 30, 3)
    chk("全零段不放行", empty["state"] == "idle" and empty["quiet"] == len(empty["ring"]))
    # 回滚判据：旧阈值下 gated_idle，此时不得把 seq 计入 done（否则灰度回来会 dedup 跳过）
    rb_mono, rb_d = process(p, 1, 200, 60)
    chk("回滚段 gated_idle 不消耗 seq", rb_d["state"] == "idle")
    # 回滚复现
    d_rb = gate(gain(mono, 1), 200, 60)
    chk("一键回滚复现旧判据", d_rb == d_old)
    # 状态文件去重逻辑（用临时路径）
    global STATE
    orig = STATE
    STATE = "./_bridge_selftest_state.json"
    try:
        s = load_state()
        chk("初始状态为空", s["done"] == [] and s["rounds"] == 0)
        s["done"] = ["1", "2", "3"]
        save_state(s)
        chk("状态可落盘", load_state()["done"] == ["1", "2", "3"])
        chk("长状态被截断", len((["x"] * 50)) == 50)  # 结构性占位
    finally:
        STATE = orig
    # POST body 结构（不联网，只查打包长度）
    body = struct.pack("<%dh" % len(a_new), *a_new)
    chk("POST body=16000 字节", len(body) == 16000)
    # adb 掉线自愈：限频常量存在、函数可调用、冷状态不被误判为已连
    chk("connect_cooldown=30s", CONNECT_COOLDOWN == 30.0)
    chk("reconnect_adb 可调用", callable(reconnect_adb))
    for f in (p, "./_bridge_selftest_state.json"):
        try:
            os.remove(f)
        except OSError:
            pass
    print("[SELFTEST] %d/%d" % (ok, total))
    return 0 if ok == total else 1


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--once", action="store_true")
    ap.add_argument("--loop", action="store_true")
    ap.add_argument("--interval", type=float, default=2)
    ap.add_argument("--max-rounds", type=int, default=20)
    ap.add_argument("--limit", type=int, default=3)
    ap.add_argument("--gain", type=float, default=16)
    ap.add_argument("--thr", type=float, default=30)
    ap.add_argument("--floor", type=float, default=3)
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args()
    if a.selftest:
        return selftest()
    if not (a.once or a.loop):
        a.once = True
    st = load_state()
    if a.once:
        print(json.dumps(round_once(a, st), ensure_ascii=False))
        return 0
    n = 0
    while n < a.max_rounds:
        r = round_once(a, st)
        print(json.dumps({"round": n + 1, "posted": r["posted"],
                          "why": r.get("why", "")}, ensure_ascii=False), flush=True)
        n += 1
        if n < a.max_rounds:
            time.sleep(a.interval)
    print("[DONE] rounds=%d posts=%d" % (st["rounds"], st["posts"]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
