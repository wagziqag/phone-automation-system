#!/usr/bin/env python3
# ztgui_haru_host.py  [设计态原型 / 未真机运行 / 未编译未装机]
# ZeroTermux + Termux:GUI 的 create_web_view / ImageView 渲染宿主客户端。
# 纯 Python；可选依赖官方绑定 termuxgui（插件能力，非新框架）。
# 缺依赖 / 签名不兼容 / 未授权 -> 自动降级到 v26 的 ztfloat_capsule_shim.py probe，不崩溃、不装机。
# 生命周期：由 ztgui_host_boot.sh 在 Float/会话内 exec 拉起，关会话即销毁 Activity。
# 事件源纪律：tg 的 click/touch/overlay/destroy 只转发到 18917/dev；本地 spool 非权威。

import os
import sys
import json
import time
import http.client
from datetime import datetime

HOME = os.environ.get('HOME', '/data/data/com.termux/files/home')
D = '/sdcard/LX04'
FILES = '/sdcard/Android/data/com.lx04.capsule/files'
ZT = os.path.join(HOME, 'ztfloat')
SPOOL = os.path.join(ZT, 'events.jsonl')
HARU_HTML = os.path.join(FILES, 'haru.html')
HARU_CORE = os.path.join(FILES, 'haru_core.js')
HARU_SCALE = os.path.join(FILES, 'haru_scale.json')
CTL_HOST = os.environ.get('ZT_CTL_HOST', '127.0.0.1')
CTL_PORT = int(os.environ.get('ZT_CTL_PORT', '18917'))
MI9_HOST = os.environ.get('ZT_MI9', '192.168.43.166')
HOST_MODE = os.environ.get('ZT_HOST_MODE', 'webview')  # webview | imageview | static
ALLOW_JS = os.environ.get('ZT_ALLOW_JS', '0') == '1'   # 必须 S1 预授权后才置 1

try:
    os.makedirs(ZT, exist_ok=True)
except Exception:
    pass


def now():
    return datetime.now().astimezone().isoformat(timespec='seconds')


def spool(event, data):
    row = {'ts': now(), 'actor': 'ztgui_haru_host', 'event': event,
           'data': data, 'authority': 'local_spool_only'}
    try:
        with open(SPOOL, 'a', encoding='utf-8') as f:
            f.write(json.dumps(row, ensure_ascii=True) + '\n')
    except Exception:
        pass
    return row


def dev_emit(kind, state, extra=''):
    """唯一事件出口：转发到 18917/dev，不新建事件总线。"""
    path = '/dev?kind=' + kind + '&state=' + state
    if extra:
        path += '&' + extra
    try:
        c = http.client.HTTPConnection(CTL_HOST, CTL_PORT, timeout=2)
        c.request('GET', path)
        r = c.getresponse()
        body = r.read(512).decode('utf-8', 'replace')
        c.close()
        out = {'code': r.status, 'body': body}
    except Exception as e:
        out = {'code': 0, 'err': type(e).__name__}
    spool('dev_emit_' + kind, {'path': path, 'result': out})
    return out


def http_get(host, port, path, timeout=2, limit=2048):
    try:
        c = http.client.HTTPConnection(host, port, timeout=timeout)
        c.request('GET', path)
        r = c.getresponse()
        b = r.read(limit)
        c.close()
        return {'code': r.status, 'body': b.decode('utf-8', 'replace')}
    except Exception as e:
        return {'code': 0, 'err': type(e).__name__}


def read_text(p, limit=65536):
    try:
        with open(p, 'r', encoding='utf-8', errors='replace') as f:
            return f.read(limit)
    except Exception:
        return ''


def read_scale():
    try:
        return float(json.loads(read_text(HARU_SCALE, 1024)).get('scale', 0.75))
    except Exception:
        return 0.75


def fallback_probe():
    """v26 shim 保底：缺 termuxgui 依赖时只做只读探针，不假装渲染成功。"""
    shim = os.path.join(ZT, 'ztfloat_capsule_shim.py')
    if not os.path.exists(shim):
        print(json.dumps({'ok': False, 'mode': 'fallback',
                          'reason': 'termuxgui_missing_and_shim_missing',
                          'observed_at': now()}, ensure_ascii=True))
        return 1
    os.execv('/data/data/com.termux/files/usr/bin/python3',
             ['/data/data/com.termux/files/usr/bin/python3', shim, 'probe'])
    return 0


def poll_mi9_push(wv, tg, c, a):
    """MI9 实时推送的接收侧：trusted 通道 -> evaluateJS（短枚举/label，不让模型吐自由文本）。
    本原型只做「单次只读健康探 + 可选心跳」；正式下发走 relay，不塞 Gitee 三字段队列。"""
    h = http_get(MI9_HOST, 18901, '/health', 2)
    spool('mi9_health', {'result': h})
    if not ALLOW_JS or wv is None:
        spool('push_skipped', {'reason': 'js_not_authorized_or_no_webview'})
        return
    # 输出格式锁定：只推 label/短枚举，不含凭据/内网 IP/匹配码（sensitive 只走 trusted）
    payload = {'kind': 'world_flavor', 'state': 'idle', 'scale': read_scale()}
    code = 'haruPush(' + json.dumps(payload, ensure_ascii=True, separators=(',', ':')) + ')'
    try:
        wv.evaluatejs(code)
        spool('evaluatejs', {'code_len': len(code)})
    except Exception as e:
        spool('evaluatejs_fail', {'err': type(e).__name__})


def handle_event(ev, tg, state):
    """v22 输入全谱的四态：接收 / 穿透 / 旁路 / 拒识。"""
    try:
        et = ev.type
        name = getattr(et, 'name', str(et))
        val = getattr(ev, 'value', {}) or {}
    except Exception:
        return True
    if name in ('destroy', 'back'):
        dev_emit('float_state', 'destroy')
        return False if name == 'destroy' else True
    if name in ('click', 'longclick', 'touch'):
        # 人物区接收：HitArea 只用 Id/Name，不编 index；逆变换在页面侧按 haru_scale 算
        vid = str(val.get('id', ''))
        dev_emit('touch', 'hit', 'id=' + vid)
    elif name in ('overlaytouch', 'overlay_touch'):
        # 旁路：只记不接管，绝不吞 HOME/BACK
        spool('overlay_touch_bypass', {'val': str(val)[:200]})
    else:
        # 未登记事件默认拒识并上报
        spool('unregistered_event', {'name': name, 'val': str(val)[:200]})
    return True


def run_host(tg):
    """主宿主：Activity + WebView(H1) / ImageView(H4) + FrameLayout 装饰层。"""
    with tg.Connection() as c:
        # dialog=False = 全屏 Activity；overlay 模式需插件「Display over other apps」已开（S1 待核）
        a = tg.Activity(c)
        spool('activity_created', {'id': getattr(a, 'aid', None)})
        wv, iv = None, None

        if HOST_MODE == 'webview':
            # H1：setData 注入 haru.html，不依赖 www/ 发布（v24 盖章的缺口被绕过）
            wv = tg.WebView(a)
            html = read_text(HARU_HTML)
            if html:
                # 注意：haru.html 的相对引用（www/ 下 5 个 js）需 S1 核实 base/相对路径
                wv.setdata(html)
                spool('setdata_haru_html', {'bytes': len(html)})
            else:
                spool('setdata_empty', {'path': HARU_HTML})
            if ALLOW_JS:
                # ★ 高危：会弹用户确认对话框并阻塞。S1 必须先探预授权，否则不置 1
                try:
                    ok = wv.allowjavascript(True)
                    spool('allowjavascript', {'enabled': bool(ok)})
                except Exception as e:
                    spool('allowjavascript_fail', {'err': type(e).__name__})
        elif HOST_MODE == 'imageview':
            # H4 备选：ImageView 显示位图/帧包；设置位图的具体方法名以 Protocol.md 为准 [待核]
            iv = tg.ImageView(a)
            spool('imageview_created', {'id': getattr(iv, 'id', None)})
        else:
            # S4 影子跑：纯静态 HTML，不开 JS
            wv = tg.WebView(a)
            wv.setdata('<html><body>HARU-GUI STATIC SHADOW</body></html>')
            spool('static_shadow', {})

        dev_emit('hotload', 'gui_host_ready')
        poll_mi9_push(wv, tg, c, a)

        # c.events() 是插件事件流；只转发 /dev，不新建总线
        try:
            for ev in c.events():
                if not handle_event(ev, tg, {}):
                    break
        except KeyboardInterrupt:
            pass
        finally:
            dev_emit('float_state', 'host_exit')
            try:
                a.finish()
            except Exception:
                pass
    return 0


def main():
    print(json.dumps({'ok': True, 'service': 'ztgui_haru_host', 'mode': HOST_MODE,
                      'allow_js': ALLOW_JS, 'ctl': CTL_HOST + ':' + str(CTL_PORT),
                      'mi9': MI9_HOST, 'observed_at': now(),
                      'authority': 'state/EVENTS.jsonl'}, ensure_ascii=True))
    try:
        import termuxgui as tg
    except ImportError:
        spool('termuxgui_missing_fallback', {})
        return fallback_probe()
    return run_host(tg)


if __name__ == '__main__':
    try:
        sys.exit(main())
    except Exception:
        import traceback
        print(json.dumps({'ok': False, 'fatal': traceback.format_exc(limit=2)[:600]},
                         ensure_ascii=True))
        sys.exit(1)
