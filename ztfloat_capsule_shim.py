#!/usr/bin/env python3
# ztfloat_capsule_shim.py
# Pure stdlib compatibility shim for reproducing capsule control/status plane inside ZeroTermux:Float.
# Design-state prototype. Read-only by default. No third-party framework. No urllib LAN access.
# Use on LX04 with /data/data/com.termux/files/usr/bin/python3.
# Modes: probe / tui / http. All relay-visible output is pure ASCII JSON or ANSI ASCII.

import os
import sys
import json
import time
import argparse
import http.client
import http.server
import socketserver
import subprocess
import select
import traceback
from datetime import datetime

HOME = os.environ.get('HOME', '/data/data/com.termux/files/home')
PY_BIN = '/data/data/com.termux/files/usr/bin/python3'
D = '/sdcard/LX04'
FILES = '/sdcard/Android/data/com.lx04.capsule/files'
PCM = FILES + '/pcm'
WWW = '/data/data/com.lx04.capsule/files/www'
ZT = os.path.join(HOME, 'ztfloat')
SPOOL = os.path.join(ZT, 'events.jsonl')
STATE = os.path.join(ZT, 'state.json')
WAKE_REQ = os.path.join(D, 'wake.req')
HARU_HTML = os.path.join(FILES, 'haru.html')
HARU_CORE = os.path.join(FILES, 'haru_core.js')
L2D_ON = os.path.join(FILES, 'l2d.on')
L2D_MOUTH = os.path.join(FILES, 'l2d.mouth')
DESKTOP = os.path.join(FILES, 'desktop_v3.html')
HARU_SCALE = os.path.join(FILES, 'haru_scale.json')
FLOAT_PROPS = os.path.join(HOME, '.termux', 'termux.float.properties')

CTL_HOST = os.environ.get('ZT_CTL_HOST', '127.0.0.1')
CTL_PORT = int(os.environ.get('ZT_CTL_PORT', '18917'))
MI9_HOST = os.environ.get('ZT_MI9', '192.168.43.166')

try:
    os.makedirs(ZT, exist_ok=True)
except Exception:
    pass


def now():
    return datetime.now().astimezone().isoformat(timespec='seconds')


def exists(p):
    try:
        return os.path.exists(p)
    except Exception:
        return False


def read_text(p, limit=4096):
    try:
        with open(p, 'r', encoding='utf-8', errors='replace') as f:
            return f.read(limit)
    except Exception:
        return ''


def read_json(p):
    try:
        with open(p, 'r', encoding='utf-8', errors='replace') as f:
            return json.load(f)
    except Exception:
        return {}


def read_lines(p, n=5):
    try:
        with open(p, 'r', encoding='utf-8', errors='replace') as f:
            return f.readlines()[-n:]
    except Exception:
        return []


def mtime_iso(p):
    try:
        return datetime.fromtimestamp(os.path.getmtime(p)).astimezone().isoformat(timespec='seconds')
    except Exception:
        return None


def age_s(p):
    try:
        return int(time.time() - os.path.getmtime(p))
    except Exception:
        return None


def http_get(host, port, path, timeout=2, limit=2048):
    t0 = time.time()
    try:
        c = http.client.HTTPConnection(host, port, timeout=timeout)
        c.request('GET', path, headers={'Host': host + ':' + str(port)})
        r = c.getresponse()
        b = r.read(limit)
        code = r.status
        c.close()
        return {'code': code, 'body': b.decode('utf-8', 'replace'), 'ms': int((time.time() - t0) * 1000)}
    except Exception as e:
        return {'code': 0, 'body': '', 'ms': int((time.time() - t0) * 1000), 'err': type(e).__name__}


def pcm_latest():
    try:
        names = [x for x in os.listdir(PCM) if x.startswith('seg_') and x.endswith('.pcm')]
        nums = []
        for x in names:
            try:
                nums.append((int(x[4:-4]), x))
            except Exception:
                pass
        nums.sort()
        if not nums:
            return {'latest': None, 'count': 0, 'mtime': None}
        n, name = nums[-1]
        p = os.path.join(PCM, name)
        return {'latest': name, 'count': len(nums), 'mtime': mtime_iso(p)}
    except Exception:
        return {'latest': None, 'count': 0, 'mtime': None}


def ps_python3():
    try:
        out = subprocess.check_output(['ps', '-A'], stderr=subprocess.STDOUT, timeout=3).decode('utf-8', 'replace')
        lines = [x.strip() for x in out.splitlines() if 'python3' in x and 'grep' not in x]
        return {'count': len(lines), 'lines': lines[:20]}
    except Exception as e:
        return {'count': None, 'err': type(e).__name__}


def geom_head(limit=320):
    s = read_text(HARU_CORE, limit)
    keys = ('HIPY', 'SHY', 'NECKY', 'HEADCY')
    out = {}
    for k in keys:
        i = s.find(k + '=')
        if i >= 0:
            j = s.find(';', i)
            out[k] = s[i: j if j > i else i + 24]
    return out


def collect():
    hb = read_json(os.path.join(PCM, 'hb.json'))
    seq = read_text(os.path.join(PCM, 'seq'), 64).strip()
    dev = http_get(CTL_HOST, CTL_PORT, '/dev', 2)
    health = http_get(CTL_HOST, CTL_PORT, '/health', 2)
    stat = http_get(CTL_HOST, 18912, '/stat', 2)
    mi9_18918 = http_get(MI9_HOST, 18918, '/health', 2)
    mi9_18901 = http_get(MI9_HOST, 18901, '/health', 2)
    mi9_18914 = http_get(MI9_HOST, 18914, '/health', 2)
    www_count = None
    try:
        www_count = len(os.listdir(WWW))
    except Exception:
        pass
    return {
        'ok': True,
        'observed_at': now(),
        'mode': 'probe',
        'home': HOME,
        'ctl_host': CTL_HOST,
        'mi9_host': MI9_HOST,
        'float_props_exists': exists(FLOAT_PROPS),
        'py_bin_exists': exists(PY_BIN),
        'seq': seq,
        'seq_path_mtime': mtime_iso(os.path.join(PCM, 'seq')),
        'hb_ts': hb.get('ts'),
        'hb_rms': hb.get('rms'),
        'hb_peak': hb.get('peak'),
        'hb_state': hb.get('state'),
        'hb_paused': hb.get('paused'),
        'hb_ring': hb.get('ring'),
        'hb_path_mtime': mtime_iso(os.path.join(PCM, 'hb.json')),
        'hb_age_s': age_s(os.path.join(PCM, 'hb.json')),
        'pcm': pcm_latest(),
        'ctl_dev': dev,
        'ctl_health': health,
        'stat18912': stat,
        'mi9_18918': mi9_18918,
        'mi9_18901': mi9_18901,
        'mi9_18914': mi9_18914,
        'files': {
            'haru_html': exists(HARU_HTML),
            'haru_core_js': exists(HARU_CORE),
            'l2d_on': exists(L2D_ON),
            'l2d_mouth': exists(L2D_MOUTH),
            'desktop_v3_html': exists(DESKTOP),
            'haru_scale_json': exists(HARU_SCALE),
            'www_count': www_count,
        },
        'l2d_on_text': read_text(L2D_ON, 64),
        'l2d_mouth_text': read_text(L2D_MOUTH, 64),
        'haru_core_head': read_text(HARU_CORE, 220),
        'haru_core_geom': geom_head(),
        'ps_python3': ps_python3(),
        'spool': SPOOL,
        'spool_lines': len(read_lines(SPOOL, 1000)),
    }


def spool(event, data):
    row = {'ts': now(), 'actor': 'ztfloat_shim', 'event': event, 'data': data, 'authority': 'local_spool_only'}
    try:
        with open(SPOOL, 'a', encoding='utf-8') as f:
            f.write(json.dumps(row, ensure_ascii=True) + '\n')
    except Exception:
        pass
    return row


def safe_dev():
    d = http_get(CTL_HOST, CTL_PORT, '/dev', 2)
    body = d.get('body', '')
    try:
        obj = json.loads(body)
    except Exception:
        obj = {'ok': False, 'reason': 'dev_body_not_json'}
    return {'http': d, 'obj': obj}


def render_tui(c):
    dev = safe_dev()
    hb = c
    print('\033[2J\033[H', end='')
    print('ZTFLOAT-CAPSULE SHIM / READ-ONLY DEFAULT / PURE STDLIB')
    print('time=' + str(c.get('observed_at')) + ' ctl=' + CTL_HOST + ':' + str(CTL_PORT) + ' mi9=' + MI9_HOST)
    print('HB seq=' + str(hb.get('seq')) + ' rms=' + str(hb.get('hb_rms')) + ' state=' + str(hb.get('hb_state')) + ' paused=' + str(hb.get('hb_paused')) + ' hb_age_s=' + str(hb.get('hb_age_s')))
    print('PCM latest=' + str(c.get('pcm', {}).get('latest')) + ' count=' + str(c.get('pcm', {}).get('count')) + ' mtime=' + str(c.get('pcm', {}).get('mtime')))
    print('DEV code=' + str(dev['http'].get('code')) + ' seq=' + str(dev['obj'].get('seq')) + ' kind=' + str(dev['obj'].get('kind')) + ' state=' + str(dev['obj'].get('state')))
    print('18917 health=' + str(c.get('ctl_health', {}).get('code')) + ' 18912 stat=' + str(c.get('stat18912', {}).get('code')) + ' 18918=' + str(c.get('mi9_18918', {}).get('code')) + ' 18901=' + str(c.get('mi9_18901', {}).get('code')))
    f = c.get('files', {})
    print('FILES haru=' + str(f.get('haru_html')) + '/' + str(f.get('haru_core_js')) + ' l2d=' + str(f.get('l2d_on')) + '/' + str(f.get('l2d_mouth')) + ' www=' + str(f.get('www_count')))
    print('GEOM ' + json.dumps(c.get('haru_core_geom', {}), ensure_ascii=True))
    mouth = str(c.get('l2d_mouth_text', '')).strip() or '0.0'
    print('')
    print('   /\\_/\\     HARU-TUI')
    print('  ( o.o )    mouth=' + mouth + ' l2d=' + str(c.get('l2d_on_text', '')).strip())
    print('   > ^ <     mood=' + str(dev['obj'].get('state', 'idle')))
    print('')
    print('keys(+Enter): q=quit r=reload w=wake.req b=bye t=tap (write keys need --allow-write)')
    sys.stdout.flush()


def handle_key(ch, allow_write):
    if ch == 'q':
        return False
    if not allow_write:
        spool('readonly_key_blocked', {'key': ch})
        return True
    if ch == 'w':
        try:
            with open(WAKE_REQ, 'w', encoding='utf-8') as f:
                f.write('T:self_check\n')
            spool('wake_req_write', {'path': WAKE_REQ})
        except Exception as e:
            spool('wake_req_error', {'err': type(e).__name__})
    elif ch in ('b', 't', 'r'):
        kind = {'b': 'bye', 't': 'tap', 'r': 'reload'}.get(ch)
        path = '/dev?kind=' + kind + '&state=explicit'
        r = http_get(CTL_HOST, CTL_PORT, path, 1)
        spool('forward_dev_get', {'key': ch, 'path': path, 'result': r})
    else:
        spool('unknown_key', {'key': ch})
    return True


def tui(loop=True, interval=2, allow_write=False):
    if not loop:
        render_tui(collect())
        return 0
    while True:
        try:
            render_tui(collect())
            r, _, _ = select.select([sys.stdin], [], [], interval)
            if r:
                ch = sys.stdin.read(1)
                if ch and not handle_key(ch, allow_write):
                    break
        except KeyboardInterrupt:
            print('\nZTFLOAT_SHIM_EXIT')
            break
        except Exception:
            print('\nZTFLOAT_SHIM_ERR ' + traceback.format_exc(limit=1).replace('\n', ' ')[:300])
            time.sleep(interval)
    return 0


class Handler(http.server.BaseHTTPRequestHandler):
    server_version = 'ZTFloatCapsuleShim/1.0'

    def log_message(self, fmt, *args):
        return

    def _send(self, obj, code=200):
        data = json.dumps(obj, ensure_ascii=True, sort_keys=True).encode('ascii')
        self.send_response(code)
        self.send_header('Content-Type', 'application/json; charset=ascii')
        self.send_header('Content-Length', str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        path = self.path.split('?')[0]
        if path == '/health':
            return self._send({'ok': True, 'service': 'ztfloat_capsule_shim', 'observed_at': now(), 'ctl_host': CTL_HOST})
        if path == '/probe' or path == '/dump':
            return self._send(collect())
        if path == '/dev':
            d = safe_dev()
            return self._send({'ok': True, 'observed_at': now(), 'http': d['http'], 'dev': d['obj']})
        if path == '/state':
            return self._send({'ok': True, 'observed_at': now(), 'spool': SPOOL, 'tail': [x.strip() for x in read_lines(SPOOL, 20)]})
        if path == '/world':
            return self._send({'ok': True, 'observed_at': now(), 'evo_json': read_text(os.path.join(FILES, 'evo.json'), 1024), 'interact_json': read_text(os.path.join(FILES, 'interact.json'), 1024)})
        if path == '/evo':
            return self._send({'ok': True, 'observed_at': now(), 'evo_json': read_text(os.path.join(FILES, 'evo.json'), 1024)})
        if path == '/stat':
            return self._send({'ok': True, 'observed_at': now(), 'ctl_stat': http_get(CTL_HOST, 18912, '/stat', 2)})
        return self._send({'ok': False, 'reason': 'not_found', 'path': path}, 404)

    def do_POST(self):
        path = self.path.split('?')[0]
        allow = bool(getattr(self.server, 'allow_write', False))
        if not allow:
            return self._send({'ok': False, 'reason': 'readonly_shim_write_disabled'}, 403)
        try:
            n = int(self.headers.get('Content-Length', '0'))
            n = min(max(n, 0), 4096)
            raw = self.rfile.read(n).decode('utf-8', 'replace')
            try:
                obj = json.loads(raw or '{}')
            except Exception:
                obj = {'raw': raw}
        except Exception as e:
            return self._send({'ok': False, 'err': type(e).__name__}, 400)
        row = spool('http_post_' + path.strip('/').replace('/', '_'), {'path': path, 'body': obj})
        return self._send({'ok': True, 'spooled': row})


class Server(socketserver.ThreadingMixIn, http.server.HTTPServer):
    daemon_threads = True
    allow_reuse_address = True


def http_mode(port=18919, allow_write=False):
    srv = Server(('127.0.0.1', port), Handler)
    srv.allow_write = allow_write
    print(json.dumps({'ok': True, 'service': 'ztfloat_capsule_shim_http', 'bind': '127.0.0.1:' + str(port), 'allow_write': allow_write, 'observed_at': now()}, ensure_ascii=True))
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        srv.server_close()
    return 0


def main():
    ap = argparse.ArgumentParser(description='ZeroTermux:Float capsule compatibility shim')
    sub = ap.add_subparsers(dest='cmd')

    sub.add_parser('probe')

    p = sub.add_parser('tui')
    p.add_argument('--once', action='store_true')
    p.add_argument('--loop', action='store_true')
    p.add_argument('--interval', type=float, default=2.0)
    p.add_argument('--allow-write', action='store_true')

    p = sub.add_parser('http')
    p.add_argument('--port', type=int, default=18919)
    p.add_argument('--allow-write', action='store_true')

    a = ap.parse_args()
    if a.cmd == 'probe':
        print(json.dumps(collect(), ensure_ascii=True, sort_keys=True))
        return 0
    if a.cmd == 'tui':
        loop = a.loop or not a.once
        return tui(loop=loop, interval=a.interval, allow_write=a.allow_write)
    if a.cmd == 'http':
        return http_mode(port=a.port, allow_write=a.allow_write)
    print(json.dumps({'ok': False, 'reason': 'mode_required', 'modes': ['probe', 'tui', 'http']}, ensure_ascii=True))
    return 2


if __name__ == '__main__':
    try:
        sys.exit(main())
    except Exception:
        print(json.dumps({'ok': False, 'fatal': traceback.format_exc(limit=2)[:600]}, ensure_ascii=True))
        sys.exit(1)
