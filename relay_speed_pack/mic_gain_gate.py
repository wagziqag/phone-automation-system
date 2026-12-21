#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
mic_gain_gate.py — B 路线第 2 步：MI9 侧采音增益/门控灰度（A1 级，可回滚）

背景（真机实测 2026-12-21）：
  capsule 落盘 seg 是 2 通道交错 16bit；偶数位是真麦（rms 9~22），奇数位恒零参考。
  hb.json 门控 thr=200 / floor=60 把真信号全判成 idle，导致"静音不上行"永远成立。
  framework 侧 AudioIn_* 是 active 非 Standby、0 Effect Chains，无需换 AudioSource。
  历史 probe.log 已盖章：VOICE_COMMUNICATION(7) zero%=100，其余源同水平 → 换源排除。

职责：只做「拆偶数路 → 软件增益 → 新阈值门控 → 输出单声道 mono 16k」，
      不改 LX04、不改 APK、不动 4.py、不新增常驻。是 KWS 前的预处理器，可随时旁路。

用法：
  python3 mic_gain_gate.py --in seg.pcm --out mono.raw [--gain 16] [--thr 30] [--floor 3]
  python3 mic_gain_gate.py --selftest
  # 一键回滚到旧判据（等价于不启用本处理器）：
  python3 mic_gain_gate.py --in seg.pcm --gain 1 --thr 200 --floor 60

判据（G1 真机影子跑 3 段盖章）：
  OLD gain=1/thr=200/floor=60 → pass 0/5, quiet 5/5（全拦）
  NEW gain=16/thr=30/floor=3  → pass 5/5, quiet 0/5（全放行）
"""
import argparse, math, struct, sys, os

S16_MAX = 32767
WIN = 1600  # 100ms @16k，与 hb.json 的 ring 8 段同尺度


def load_interleaved(path):
    """读 2 通道交错 int16，只取偶数位（真麦路）。兼容 RIFF 头。"""
    b = open(path, "rb").read()
    if b[:4] == b"RIFF":
        b = b[44:]
    n = len(b) // 2
    s = struct.unpack("<%dh" % n, b[:n * 2]) if n else ()
    return list(s[0::2])


def rms(v):
    return math.sqrt(sum(x * x for x in v) / max(1, len(v)))


def gain(v, g):
    if g == 1:
        return list(v)
    return [max(-S16_MAX, min(S16_MAX, int(x * g))) for x in v]


def ring(v, win=WIN, limit=8):
    return [round(rms(v[k:k + win])) for k in range(0, len(v), win)][:limit]


def verdict(v, thr, floor):
    r = ring(v)
    return {
        "ring": r,
        "pass": sum(1 for x in r if x > thr),
        "quiet": sum(1 for x in r if x < floor),
        "state": "active" if any(x > thr for x in r) else "idle",
        "rms": round(rms(v), 1),
        "peak": max(map(abs, v)) if v else 0,
    }


def process(path, out, g, thr, floor):
    v = load_interleaved(path)
    a = gain(v, g)
    d = verdict(a, thr, floor)
    if out:
        with open(out, "wb") as f:
            f.write(struct.pack("<%dh" % len(a), *a))
    return d


def selftest():
    ok = 0
    total = 0

    def chk(name, cond):
        nonlocal ok, total
        total += 1
        if cond:
            ok += 1
            print("  [OK] " + name)
        else:
            print("  [FAIL] " + name)

    # 构造 2 通道交错：偶数路 rms≈10 的温和真麦，奇数路恒 0（零参考）
    v = []
    for i in range(16000):
        v.append(int(14 * math.sin(i / 7.0)) if i % 2 == 0 else 0)
    b = struct.pack("<%dh" % len(v), *v)
    open("./_selftest_seg.pcm", "wb").write(b)
    mono = load_interleaved("./_selftest_seg.pcm")
    chk("偶数路长度=8000", len(mono) == 8000)
    chk("偶数路 rms 在真麦量级", 5 < rms(mono) < 30)

    old = verdict(gain(mono, 1), 200, 60)
    new = verdict(gain(mono, 16), 30, 3)
    chk("旧判据全拦 (pass=0)", old["pass"] == 0)
    chk("旧判据 full quiet", old["quiet"] == len(old["ring"]))
    chk("旧判据 idle", old["state"] == "idle")
    chk("新判据全放行 (pass=ring 长)", new["pass"] == len(new["ring"]))
    chk("新判据无 quiet", new["quiet"] == 0)
    chk("新判据 active", new["state"] == "active")
    chk("增益后 rms≈16 倍", abs(new["rms"] - old["rms"] * 16) < 2)

    # 溢出保护
    big = gain([30000, -30000], 16)
    chk("增益溢出被 clamp", all(-S16_MAX <= x <= S16_MAX for x in big))

    # 全零段不得放行
    z = verdict([0] * 8000, 30, 3)
    chk("全零段 idle 且 quiet", z["state"] == "idle" and z["quiet"] == len(z["ring"]))

    # 一键回滚：gain=1/thr=200/floor=60 复现旧行为
    rb = verdict(gain(mono, 1), 200, 60)
    chk("回滚复现旧判据", rb == old)

    # 产物落盘
    d = process("./_selftest_seg.pcm", "./_selftest_mono.raw", 16, 30, 3)
    chk("输出 mono 文件存在", os.path.exists("./_selftest_mono.raw"))
    chk("输出样本数=8000", os.path.getsize("./_selftest_mono.raw") == 16000)
    chk("process 与 verdict 一致", d["state"] == new["state"])

    for f in ("./_selftest_seg.pcm", "./_selftest_mono.raw"):
        try:
            os.remove(f)
        except OSError:
            pass
    print("[SELFTEST] %d/%d" % (ok, total))
    return 0 if ok == total else 1


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--in", dest="input")
    ap.add_argument("--out")
    ap.add_argument("--gain", type=float, default=16)
    ap.add_argument("--thr", type=float, default=30)
    ap.add_argument("--floor", type=float, default=3)
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args()
    if a.selftest:
        return selftest()
    if not a.input:
        print("需要 --in 或 --selftest", file=sys.stderr)
        return 2
    d = process(a.input, a.out, a.gain, a.thr, a.floor)
    print(json_like(d))
    return 0


def json_like(d):
    return ("gain_thr_floor state=%s pass=%d quiet=%d rms=%s peak=%d ring=%s"
            % (d["state"], d["pass"], d["quiet"], d["rms"], d["peak"], d["ring"]))


if __name__ == "__main__":
    sys.exit(main())
