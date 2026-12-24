#!/usr/bin/env python3
# B1/A6: 自视黑块自检 + 可回滚灰度（MI9 侧执行，沙盒不编译）
# 用法: python3 b1a6_guard.py --check-only | --apply
# 依赖: 标准库 + adb；不新增常驻进程，不改 APK/boot/4.py
import os, sys, zlib, struct, subprocess, time, shutil, base64

HOME = os.path.expanduser('~')
DEV = '192.168.43.103:5555'
HOT = os.path.join(HOME, 'hotpub', 'avatar.html')
BAK = HOT + '.bak_b1a6'
REPORT = os.path.join(HOME, 'b1a6_report.json')
NEAR_BLACK = 24          # rgb 三通道都 < 24 视为近黑
RATIO_GATE = 0.18        # 中央区近黑占比超此值判「身上有黑影」
# 中央区：横向 25%-75%，纵向 20%-90%（避开状态栏与纯黑背景边缘）
BX0, BX1, BY0, BY1 = .25, .75, .20, .90


def adb(args, timeout=40):
    try:
        return subprocess.run(['adb', '-s', DEV] + args, stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE, timeout=timeout).stdout
    except Exception as e:
        print('[ADB_ERR]', e); return b''


def decode_png(buf):
    if buf[:8] != b'\x89PNG\r\n\x1a\n':
        raise ValueError('not png')
    i, idat, w, h, ct, bd = 8, b'', 0, 0, 0, 0
    while i + 8 <= len(buf):
        ln = struct.unpack('>I', buf[i:i+4])[0]; typ = buf[i+4:i+8]
        dat = buf[i+8:i+8+ln]; i += 12 + ln
        if typ == b'IHDR':
            w, h, bd, ct = struct.unpack('>IIBB', dat[:10])
        elif typ == b'IDAT': idat += dat
        elif typ == b'IEND': break
    if bd != 8 or ct not in (2, 6):
        raise ValueError('unsupported png bd=%s ct=%s' % (bd, ct))
    bpp = 3 if ct == 2 else 4
    raw = zlib.decompress(idat); stride = w * bpp
    rows, prev, p = [], bytearray(stride), 0
    for _ in range(h):
        f = raw[p]; p += 1
        cur = bytearray(raw[p:p+stride]); p += stride
        for x in range(stride):
            a = cur[x-bpp] if x >= bpp else 0
            b = prev[x]
            c = prev[x-bpp] if x >= bpp else 0
            if f == 1: cur[x] = (cur[x] + a) & 255
            elif f == 2: cur[x] = (cur[x] + b) & 255
            elif f == 3: cur[x] = (cur[x] + ((a+b) >> 1)) & 255
            elif f == 4:
                pa, pb, pc = abs(b-c), abs(a-c), abs(a+b-2*c)
                pr = a if (pa <= pb and pa <= pc) else (b if pb <= pc else c)
                cur[x] = (cur[x] + pr) & 255
        rows.append(bytes(cur)); prev = cur
    return w, h, bpp, rows


def black_ratio():
    buf = adb(['exec-out', 'screencap', '-p'])
    if not buf: raise RuntimeError('screencap empty')
    w, h, bpp, rows = decode_png(buf)
    x0, x1, y0, y1 = int(w*BX0), int(w*BX1), int(h*BY0), int(h*BY1)
    n = dark = 0
    for y in range(y0, y1):
        r = rows[y]
        for x in range(x0, x1):
            o = x*bpp
            n += 1
            if r[o] < NEAR_BLACK and r[o+1] < NEAR_BLACK and r[o+2] < NEAR_BLACK:
                dark += 1
    return dict(size=[w, h], center_px=n, dark_px=dark,
                ratio=round(dark/max(1, n), 4), raw_bytes=len(buf))


def push_hot():
    try:
        out = subprocess.run(['bash', os.path.join(HOME, 'hotpush.sh')],
                             stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                             timeout=110).stdout.decode('utf-8', 'replace')
        print('[HOTPUSH]', out.strip()[:400])
        return 'fail=0' in out
    except Exception as e:
        print('[HOTPUSH_ERR]', e); return False


ANCHOR = 'SpriteAvatar.prototype.render = function (ctx) {'
INJECT = '    if (window.__HARU_NO_SECONDARY__) return;  /* B1/A6 shadow guard */\n'


def patch(enable=True):
    if not os.path.exists(HOT):
        print('[HOT_MISSING]', HOT); return False
    if not os.path.exists(BAK): shutil.copy2(HOT, BAK)
    s = open(HOT, encoding='utf-8', errors='replace').read()
    if enable:
        if INJECT.strip() in s: print('[PATCH] already'); return True
        if ANCHOR not in s: print('[PATCH] anchor missing'); return False
        s = s.replace(ANCHOR, ANCHOR + '\n' + INJECT, 1)
    else:
        s = s.replace(INJECT, '')
        if os.path.exists(BAK): s = open(BAK, encoding='utf-8', errors='replace').read()
    open(HOT, 'w', encoding='utf-8').write(s)
    # 必回读
    t = open(HOT, encoding='utf-8', errors='replace').read()
    ok = (INJECT.strip() in t) if enable else (INJECT.strip() not in t)
    print('[PATCH_READBACK]', 'ok' if ok else 'MISMATCH')
    return ok


def hot_switch(on):
    """通过 18917 /dev 下发开关事件；不改 APK。"""
    import urllib.request, urllib.parse
    u = 'http://192.168.43.103:18917/dev?' + urllib.parse.urlencode(
        dict(kind='render', state='no_secondary' if on else 'restore'))
    try:
        print('[DEV]', urllib.request.urlopen(u, timeout=8).read()[:160].decode('utf-8','replace'))
    except Exception as e: print('[DEV_ERR]', e)


def main():
    mode = '--apply' if '--apply' in sys.argv else '--check-only'
    print('[B1A6]', mode, time.strftime('%FT%TZ', time.gmtime()))
    try:
        before = black_ratio()
    except Exception as e:
        print('[CAP_ERR]', e); print('[VERDICT] no_screenshot'); return 2
    print('[CAP_BEFORE]', before)
    verdict = 'black_shadow' if before['ratio'] > RATIO_GATE else 'clean'
    print('[A6] verdict=%s gate=%s' % (verdict, RATIO_GATE))
    if mode == '--check-only' or verdict == 'clean':
        print('[VERDICT]', verdict, 'no_mutation')
        return 0
    # 灰度：备份 → 注入显式开关 → 热推 → 回读 → 再截图对比 → 指标门
    if not patch(True): print('[VERDICT] patch_failed'); return 3
    if not push_hot(): print('[VERDICT] push_failed rollback'); patch(False); push_hot(); return 4
    hot_switch(True)
    time.sleep(4)
    try: after = black_ratio()
    except Exception as e: print('[CAP_AFTER_ERR]', e); after = {'ratio': 1.0}
    print('[CAP_AFTER]', after)
    improved = after['ratio'] < before['ratio'] * 0.6
    print('[GATE]', 'improved' if improved else 'no_improvement',
          '%.4f -> %.4f' % (before['ratio'], after['ratio']))
    if not improved:
        print('[ROLLBACK] restore backup')
        patch(False); push_hot(); hot_switch(False)
        print('[VERDICT] rolled_back')
        return 5
    print('[VERDICT] applied; rollback= cp', BAK, HOT, '&& bash hotpush.sh')
    return 0


if __name__ == '__main__':
    sys.exit(main())
