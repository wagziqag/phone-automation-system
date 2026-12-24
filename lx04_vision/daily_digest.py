#!/usr/bin/env python3
# D 最小版「今天 Haru 替你办了什么」—— MI9 侧，默认 dry-run，不播、不写状态
# 启用前置：C1 envelope (msg_id/ttl_ms/schema_ver) 上线；本文件不新增常驻进程
# 输入跨机两份：LX04 /sdcard/lx04/turn.jsonl + MI9 $HOME/actions.log
import os, re, json, time, subprocess, argparse, datetime, sys
HOME = os.path.expanduser('~')
DEV = '192.168.43.103:5555'
LX_TURN = '/sdcard/lx04/turn.jsonl'
ACTIONS = os.path.join(HOME, 'actions.log')
STAMP = os.path.join(HOME, '.haru_digest_last')
GUARD = re.compile(r'(?:\d{11}|验证码|8207152|3722817|192\.168\.43\.|GITEE_TOKEN|github_pat_)')


def adb(args, timeout=45):
    try:
        return subprocess.run(['adb', '-s', DEV] + args, stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE, timeout=timeout).stdout.decode('utf-8', 'replace')
    except Exception as e:
        print('[ADB_ERR]', e); return ''


def today_bounds():
    d = datetime.date.today()
    t = time.mktime(d.timetuple())
    return t, t + 86400, d.isoformat()


def collect(t0, t1):
    facts, acts = [], []
    raw = adb(['shell', 'cat', LX_TURN])
    for ln in raw.splitlines():
        try:
            o = json.loads(ln); ts = float(o.get('ts', 0))
            if not (t0 <= ts < t1): continue
            facts.append(dict(ms=round(float(o.get('total_ms') or 0)),
                              first=o.get('first_ms'),
                              interrupted=bool(o.get('interrupted')),
                              engine=o.get('engine') or '?'))
        except Exception: pass
    try:
        for ln in open(ACTIONS, encoding='utf-8', errors='replace'):
            m = re.match(r'(\d{4}-\d\d-\d\d)\s+(\d\d):(\d\d):(\d\d)\s+(ALLOW|DENY)\s+(\S+)', ln.strip())
            if not m: continue
            ts = time.mktime(time.strptime(m.group(1), '%Y-%m-%d')) + \
                 int(m.group(2))*3600 + int(m.group(3))*60 + int(m.group(4))
            if t0 <= ts < t1: acts.append((m.group(5), m.group(6)))
    except FileNotFoundError: pass
    return facts, acts


def digest(facts, acts, injected=''):
    n_ok = sum(1 for a in acts if a[0] == 'ALLOW')
    n_deny = sum(1 for a in acts if a[0] == 'DENY')
    turns = len(facts)
    firsts = [f['first'] for f in facts if isinstance(f['first'], (int, float))]
    avg = round(sum(firsts)/len(firsts)) if firsts else None
    s = '今天我陪你说了 %d 轮，动作放行 %d 次、拦下 %d 次' % (turns, n_ok, n_deny)
    if avg is not None: s += '，开口平均等了 %d 毫秒' % avg
    if injected: s += '，另外：' + injected
    return s[:120]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--dry-run', action='store_true')
    ap.add_argument('--date', default='')
    ap.add_argument('--inject', default='')
    ap.add_argument('--emit', action='store_true', help='需 C1 envelope；默认不发')
    a = ap.parse_args()
    t0, t1, d = today_bounds()
    print('[DIGEST]', time.strftime('%FT%TZ', time.gmtime()), 'date=' + d)
    facts, acts = collect(t0, t1)
    print('[INPUT] lx04_turn=%d  mi9_actions=%d' % (len(facts), len(acts)))
    text = digest(facts, acts, a.inject)
    if GUARD.search(text):
        print('[GUARD-BLOCK] 命中敏感标记，不进模型、不播')
        return 1
    print('[TEXT]', text)
    if a.emit:
        # 首次唤醒判据用日期戳，不用 19050 hits（会重启清零）
        try: last = open(STAMP).read().strip()
        except FileNotFoundError: last = ''
        if last == d: print('[SKIP] already_today'); return 0
        print('[EMIT] 需 C1 envelope：msg_id / ttl_ms / schema_ver → 18917 /msg')
        print('[STALE] C1 未上线，本版不实发；不写日期戳')
        return 0
    print('[VERDICT] dry_run_ok_no_emit')
    return 0


if __name__ == '__main__':
    sys.exit(main())
