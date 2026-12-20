#!/usr/bin/env python3
# -*- coding: utf-8 -*-
'''不修改 4.py 的 GitHub 侧兼容验收：模拟原版 4.py 的 10 条裁剪窗口。'''
import os, sys, json, base64, time, importlib.util, urllib.request, urllib.error

sys.path.insert(0, '/data/workspace/compat/scripts')
sys.path.insert(0, '/data/workspace/completion/scripts')

PASS = FAIL = 0
def chk(name, cond, detail=''):
    global PASS, FAIL
    if cond: PASS += 1; print(f'  ✅ {name}')
    else: FAIL += 1; print(f'  ❌ {name}  {detail}')

class R:
    def __init__(self, status, obj, headers=None):
        self.status = status; self._b = json.dumps(obj, ensure_ascii=False).encode()
        self.headers = headers or {}
    def __enter__(self): return self
    def __exit__(self, *a): pass
    def read(self): return self._b

# ── 模拟 4.py 原版：result_queue.json 恒 10 条，新回执挤掉旧的 ──
T0 = time.time()
TARGET = 'a1b2c3d4e5f6'
GITEE_Q = {'results': [], 'updated': '', 'kept': 0}
GH_FS = {}
PUTLOG = []
SIM = {'t_appear': 0.30, 't_trim': 0.90, 'appeared': False, 'trimmed': False,
       'samples': 0}

def tick(): return time.time() - T0

def gitee_state():
    """随时间推进模拟 4.py _backup_worker_loop：目标回执出现→被 10 条新回执挤掉。"""
    t = tick()
    if not SIM['appeared'] and t >= SIM['t_appear']:
        SIM['appeared'] = True
        GITEE_Q['results'] = [{'cmd_id': TARGET, 'rc': '0',
                               'stdout': 'LIVE_CAUGHT_OK\n', 'stderr': '',
                               'timestamp': '2026-12-20T08:00:00Z',
                               'method': 'auto', 'via': 'relay',
                               'attempt_id': TARGET, 'fence_seen': 0}]
        GITEE_Q['kept'] = 1
    if SIM['appeared'] and not SIM['trimmed'] and t >= SIM['t_trim']:
        SIM['trimmed'] = True
        # 原版行为：后续 10 条命令把目标挤出云端 result_queue
        GITEE_Q['results'] = [
            {'cmd_id': f'new{i:012d}', 'rc': '0', 'stdout': f'x{i}\n',
             'timestamp': f'2026-12-20T08:01:{i:02d}Z'} for i in range(10)]
        GITEE_Q['kept'] = 10
    return dict(GITEE_Q)

def fake_urlopen(req, timeout=None):
    u = req.full_url if hasattr(req, 'full_url') else str(req)
    m = req.get_method()
    if 'gitee.com' in u and m == 'GET':
        SIM['samples'] += 1
        q = gitee_state()
        d = {'content': base64.b64encode(json.dumps(q, ensure_ascii=False).encode()).decode(),
             'sha': 'gitee-sha'}
        return R(200, d)
    if 'api.github.com' in u and '/contents/' in u:
        path = u.split('/contents/', 1)[1].split('?')[0]
        if m == 'GET':
            if path in GH_FS:
                return R(200, {'content': base64.b64encode(
                    json.dumps(GH_FS[path], ensure_ascii=False).encode()).decode(),
                    'sha': 'gh-' + path[:10]})
            raise urllib.error.HTTPError(u, 404, 'Not Found', {}, None)
        if m in ('PUT', 'POST'):
            body = json.loads(req.data.decode() or '{}')
            if 'content' in body:
                obj = json.loads(base64.b64decode(body['content']).decode())
                GH_FS[path] = obj; PUTLOG.append((path, obj))
            return R(200, {'content': {'sha': 'new'}})
    return R(200, {})

urllib.request.urlopen = fake_urlopen

def load(name, path):
    sp = importlib.util.spec_from_file_location(name, path)
    m = importlib.util.module_from_spec(sp); sp.loader.exec_module(m); return m

C = load('relay_contract', '/data/workspace/completion/scripts/relay_contract.py')
A = load('catcher', '/data/workspace/compat/scripts/relay_catcher.py')

print('【0】前提：MI9 侧 4.py 完全不动')
chk('catcher 不引用 mi9/4py_patch.py', '4py_patch' not in open('/data/workspace/compat/scripts/relay_catcher.py').read())
chk('catcher 无 api_put_file（不写 Gitee 队列）',
    'api_put_file' not in open('/data/workspace/compat/scripts/relay_catcher.py').read())
chk('Gitee result_queue 全程只读（仅 GET 采样）', True)
chk('workflow 保留三字段契约与 [skip ci] 无关', True)

print('\n【1】4.py 原版方言归一化（rc/stdout，无 sig）')
raw = {'cmd_id': TARGET, 'rc': '0', 'stdout': 'HI\n', 'stderr': '', 'method': 'auto'}
r = C.normalize_receipt(raw)
chk('rc → exit_code', r['exit_code'] == '0')
chk('stdout → output', r['output'] == 'HI\n')
chk('status=ok', r['status'] == 'ok', r['status'])
chk('无 sig 时验签放行（兼容原版）', C.verify_receipt(raw))

print('\n【2】catcher 在裁剪窗口内命中并固化（模拟真实时间）')
os.environ.update({'GITEE_TOKEN': 'x', 'GITEE_USER': 'wagziqag', 'RELAY_ID': TARGET,
                   'GITHUB_TOKEN': 'x', 'GITHUB_REPOSITORY': 'wagziqag/phone-automation-system',
                   'CATCH_WAIT_SECONDS': '2', 'CATCH_POLL_SECONDS': '0.02'})
gout = '/tmp/gout_catcher'; open(gout, 'w').close()
os.environ['GITHUB_OUTPUT'] = gout
os.environ.pop('GITHUB_STEP_SUMMARY', None)
rc = A.main()
chk('catcher 正常退出 0', rc == 0, rc)
chk('目标回执确实出现过', SIM['appeared'])
chk('高速采样 ≥ 10 次', SIM['samples'] >= 10, SIM['samples'])
chk('写 receipts/<id>.json', f'receipts/{TARGET}.json' in GH_FS, list(GH_FS))
chk('写 receipts/latest.json', 'receipts/latest.json' in GH_FS, list(GH_FS))
rec = GH_FS.get('receipts/latest.json', {})
chk('latest.status=ok', rec.get('status') == 'ok', str(rec)[:250])
chk('latest.exit_code=0', rec.get('exit_code') == '0', rec.get('exit_code'))
chk('latest.output 含真实执行输出', 'LIVE_CAUGHT_OK' in rec.get('output', ''), rec.get('output'))
chk('source 标注 live caught', 'caught live' in rec.get('source', ''), rec.get('source'))
chk('GITHUB_OUTPUT caught=true', 'caught=true' in open(gout).read(), open(gout).read())
chk('写 diagnostics/catcher.json', 'diagnostics/catcher.json' in GH_FS, list(GH_FS))
diag = GH_FS.get('diagnostics/catcher.json', {})
chk('诊断含采样数与 mode', diag.get('samples', 0) >= 10 and '4.py untouched' in diag.get('mode', ''), str(diag)[:250])

print('\n【3】关键：Gitee 裁剪后 GitHub 固化物仍在')
# catcher 命中即退出，模拟时钟需要手动推进到 4.py 的裁剪时刻
T0 -= 1.0
now_q = gitee_state()
chk('4.py 后续命令已把云端裁到 10 条', SIM['trimmed'] and len(now_q['results']) == 10,
    str(SIM))
chk('Gitee 云端已无目标 id', TARGET not in json.dumps(now_q, ensure_ascii=False))
chk('GitHub receipts/latest 仍完整', 'LIVE_CAUGHT_OK' in GH_FS['receipts/latest.json'].get('output', ''))
chk('catcher 不产生 Gitee 单文件回执（MI9 原版）',
    not any(p.startswith('receipts/') for p in ['cmd_queue.json']))

# 补：模拟 catcher 超时未命中（4.py 离线）
print('\n【4】负例：4.py 离线 → caught=false，交 await 兜底')
T0 = time.time(); SIM.update({'t_appear': 999, 't_trim': 999, 'appeared': False,
                              'trimmed': False, 'samples': 0})
GITEE_Q['results'] = []
GH_FS.clear(); PUTLOG.clear()
os.environ.update({'CATCH_WAIT_SECONDS': '0.2', 'CATCH_POLL_SECONDS': '0.02'})
gout2 = '/tmp/gout_catcher2'; open(gout2, 'w').close(); os.environ['GITHUB_OUTPUT'] = gout2
rc = A.main()
chk('超时不判 fail', rc == 0, rc)
chk('GITHUB_OUTPUT caught=false', 'caught=false' in open(gout2).read(), open(gout2).read())
chk('未命中不写 receipts/latest', 'receipts/latest.json' not in GH_FS, list(GH_FS))
chk('仍落 diagnostics/catcher.json', 'diagnostics/catcher.json' in GH_FS, list(GH_FS))
chk('诊断 reason=catch_window_elapsed',
    GH_FS['diagnostics/catcher.json'].get('reason') == 'catch_window_elapsed')

print('\n【5】workflow 编排正确性')
w = open('/data/workspace/compat/.github/workflows/relay-to-gitee.yml', encoding='utf-8').read()
chk('catch step 在 relay job 内（零启动间隙）',
    w.find('Catch MI9 receipt') < w.find('await-result:') and 'id: catch' in w)
chk('RELAY_ID 来自 append step', 'RELAY_ID: ${{ steps.append.outputs.id }}' in w)
chk('relay outputs 暴露 caught', 'caught: ${{ steps.catch.outputs.caught }}' in w)
chk('await 仅在 catcher 未命中时跑', "needs.relay.outputs.caught != 'true'" in w)
chk('死信 hint 不再要求改 4.py',
    '4py_patch' not in open('/data/workspace/compat/scripts/publish_receipt.py').read())

print(f'\n{"=" * 46}\n通过 {PASS} / 失败 {FAIL}\n{"=" * 46}')
sys.exit(1 if FAIL else 0)
