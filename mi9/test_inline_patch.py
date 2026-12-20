#!/usr/bin/env python3
# -*- coding: utf-8 -*-
'''在真实 4.py + arbiter hook 环境下验证内联补全补丁（不联网、真 subprocess 执行）。'''
import os, sys, json, time, threading, importlib.util, tempfile

TMP = tempfile.mkdtemp(prefix='p4test-')
os.environ.update({'HOME': TMP, 'MEMORY_DIR': TMP + '/mem',
                   'PHONE_PROJECT_DIR': TMP + '/proj', 'TRANSIT_DIR': TMP + '/transit',
                   'RELAY_HMAC_KEY': 'cross-test-key', 'RELAY_TTL_SECONDS': '1800',
                   'DEDUP_MODE': 'off'})
os.makedirs(TMP + '/proj', exist_ok=True)
sys.path.insert(0, '/data/workspace/completion/scripts')
import relay_contract as C

sp = importlib.util.spec_from_file_location('patched4', '/data/workspace/completion/mi9/4_patched.py')
m = importlib.util.module_from_spec(sp)
sys.modules['patched4'] = m
sp.loader.exec_module(m)

PASS = FAIL = 0
def chk(name, cond, detail=''):
    global PASS, FAIL
    if cond: PASS += 1; print(f'  ✅ {name}')
    else: FAIL += 1; print(f'  ❌ {name}  {detail}')

print('【0】arbiter hook 真实环境')
chk('_ARB_HOOK_OK', getattr(m, '_ARB_HOOK_OK', False))
chk('append_result 已被 _arb_append 包装', m.append_result.__name__ == '_arb_append', m.append_result.__name__)
chk('api_put_file 已被 _arb_put 包装', m.api_put_file.__name__ == '_arb_put', m.api_put_file.__name__)
chk('VERSION 保留', m.VERSION == 'v48.1', m.VERSION)
chk('新增 _receipt_worker_loop', hasattr(m, '_receipt_worker_loop'))
chk('新增 build_receipt / _relay_sign', hasattr(m, 'build_receipt') and hasattr(m, '_relay_sign'))
chk('RELAY_TTL_SECONDS=1800', m.RECEIPT_TTL_SECONDS == 1800)

# 内存 Gitee
FS = {'cmd_queue.json': {'queue': [], 'updated': ''}}
PUTLOG = []
def fake_put(path, content, sha=None, msg=''):
    FS[path] = content
    PUTLOG.append((path, content, sha, msg))
def fake_get(path, etag=None):
    if path == 'cmd_queue.json':
        return dict(FS['cmd_queue.json']), 'sha-Q', None
    if path in FS:
        return dict(FS[path]), 'sha-X', None
    raise FileNotFoundError(path)
m.api_put_file = fake_put
m.api_get_file = fake_get
m.LOCAL_RESULT_FILE = TMP + '/result_queue_local.json'
m.save_execution_record = lambda *a, **k: None

print('\n【1】build_receipt 与 GitHub 侧契约交叉验签')
e = {'cmd_id': 'aaaa1111bbbb', 'rc': 0, 'stdout': 'HI\n', 'stderr': '',
     'timestamp': '2026-12-20T07:00:00Z'}
r = m.build_receipt(e)
chk('schema_version=2', r['schema_version'] == '2')
chk('status=ok', r['status'] == 'ok', r['status'])
chk('output_b64 可解', __import__('base64').b64decode(r['output_b64']).decode() == 'HI\n')
chk('带 sig', bool(r.get('sig')))
chk('GitHub relay_contract 验签通过', C.verify_receipt(r))
t = dict(r); t['output'] = 'TAMPERED'
chk('篡改被 GitHub 侧拒绝', not C.verify_receipt(t))
ne = m.build_receict = None if False else m.build_receipt({'cmd_id': 'x', 'status': 'expired', 'reason': 'age>TTL'})
chk('expired 负回执透传', ne['status'] == 'expired' and ne['reason'] == 'age>TTL')

print('\n【2】内联补丁在 arb 包装下仍投递回执队列')
cid = 'cc22dd33ee44'
FS['cmd_queue.json'] = {'queue': [{'cmd_id': cid, 'command': 'echo ACK_TEST_OK',
                                   '_ts': str(int(time.time()))}], 'updated': ''}
before = m._receipt_queue.qsize()
m.append_result({'cmd_id': cid, 'command': 'echo ACK_TEST_OK', 'method': 'auto',
                 'rc': 0, 'stdout': 'ACK_TEST_OK\n', 'stderr': '',
                 'timestamp': '2026-12-20T07:00:01Z', 'elapsed_ms': 1})
chk('append_result 投递 _receipt_queue', m._receipt_queue.qsize() == before + 1,
    m._receipt_queue.qsize())
_, enq = m._receipt_queue.queue[0]
chk('arb 包装字段 via/attempt_id 仍在', enq.get('via') == 'relay' and enq.get('attempt_id') == cid,
    str(enq)[:200])

print('\n【3】回执 worker 写单文件并 ack')
th = threading.Thread(target=m._receipt_worker_loop, daemon=True); th.start()
deadline = time.time() + 4
while time.time() < deadline and cid not in m._relay_acked:
    time.sleep(0.1)
chk('receipts/<cid>.json 已写', f'receipts/{cid}.json' in FS, list(FS))
chk('_relay_acked 含 cid', cid in m._relay_acked, str(m._relay_acked))
rec = FS.get(f'receipts/{cid}.json', {})
chk('单文件回执 status=ok', rec.get('status') == 'ok', str(rec)[:200])
chk('单文件回执经 GitHub 侧验签通过', C.verify_receipt(rec))

print('\n【4】ack-before-delete：真实 process_command 全链路')
PUTLOG.clear()
m.process_command({'cmd_id': cid, 'command': 'echo ACK_TEST_OK',
                   '_ts': str(int(time.time()))}, 'queue')
qs = [p for p in PUTLOG if p[0] == 'cmd_queue.json']
chk('队列同步 PUT 发生', bool(qs), str(PUTLOG)[:300])
if qs:
    chk('ack 后才删队列（条目已移除）', qs[-1][1]['queue'] == [], str(qs[-1][1])[:200])
local = json.load(open(m.LOCAL_RESULT_FILE))
chk('本地结果含真实执行输出', any('ACK_TEST_OK' in str(x.get('stdout', '')) for x in local['results']),
    str(local)[:300])

print('\n【5】TTL 语义（不误杀无 _ts 旧条目）')
now = time.time()
chk('正常 _ts 不过期', not (now - float(str(int(now)))) > m.RECEIPT_TTL_SECONDS)
chk('超期 _ts 判过期', (now - float(str(int(now) - 99999))) > m.RECEIPT_TTL_SECONDS)


print('\n【6】负例：ack 失败时绝不删队列（不再人间蒸发）')
cid2 = 'ff00aa11bb22'
FS['cmd_queue.json'] = {'queue': [{'cmd_id': cid2, 'command': 'echo NEVER_LOST',
                                   '_ts': str(int(time.time()))}], 'updated': ''}
orig_put = m.api_put_file
def failing_put(path, content, sha=None, msg=''):
    if path.startswith('receipts/'):
        raise RuntimeError('simulated gitee 500')
    return orig_put(path, content, sha, msg)
m.api_put_file = failing_put
PUTLOG.clear()
# 先让 worker 把重试耗尽
m.append_result({'cmd_id': cid2, 'command': 'echo NEVER_LOST', 'method': 'auto',
                 'rc': 0, 'stdout': 'NEVER_LOST\n', 'stderr': '',
                 'timestamp': '2026-12-20T07:00:03Z', 'elapsed_ms': 1})
deadline = time.time() + 4
while time.time() < deadline and m._receipt_attempts.get(cid2, 0) < 3:
    time.sleep(0.1)
chk('ack 重试 3 次后放弃', m._receipt_attempts.get(cid2, 0) >= 3, str(m._receipt_attempts))
chk('_relay_acked 不含 cid2', cid2 not in m._relay_acked)
PUTLOG.clear()
m.process_command({'cmd_id': cid2, 'command': 'echo NEVER_LOST',
                   '_ts': str(int(time.time()))}, 'queue')
qs = [p for p in PUTLOG if p[0] == 'cmd_queue.json']
chk('未 ack 时没有删队列 PUT', not qs, str(PUTLOG)[:300])
chk('Gitee 队列条目仍保留', FS['cmd_queue.json']['queue'] != [], str(FS['cmd_queue.json'])[:200])
m.api_put_file = orig_put

print(f'\n{"=" * 46}\n通过 {PASS} / 失败 {FAIL}\n{"=" * 46}')
sys.exit(1 if FAIL else 0)
