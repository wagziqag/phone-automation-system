#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""补全包全分支验收：契约 / 签名 / 归一化 / 单文件回执 / 死信 / 脱敏 / 发车闸门。"""
import os, sys, json, base64, time, importlib.util, urllib.request

sys.path.insert(0, '/data/workspace/completion/scripts')
sys.path.insert(0, '/data/workspace/completion/mi9')

PASS = FAIL = 0
def chk(name, cond, detail=""):
    global PASS, FAIL
    if cond: PASS += 1; print(f"  ✅ {name}")
    else: FAIL += 1; print(f"  ❌ {name}  {detail}")

class R:
    def __init__(self, status, obj):
        self.status = status; self._b = json.dumps(obj, ensure_ascii=False).encode()
    def __enter__(self): return self
    def __exit__(self, *a): pass
    def read(self): return self._b

# ── 可配置的 Gitee / GitHub 内存文件系统 ──
FS = {}          # path -> dict
PUTLOG = []      # (path, obj)
STATUS = {}      # path -> http status override

def fake_urlopen(req, timeout=None):
    u = req.full_url if hasattr(req, 'full_url') else str(req)
    m = req.get_method()
    path = None
    if '/contents/' in u:
        path = u.split('/contents/', 1)[1].split('?')[0]
    if m == 'GET':
        if path in STATUS: return R(STATUS[path], {})
        if path in FS:
            d = {"content": base64.b64encode(json.dumps(FS[path], ensure_ascii=False).encode()).decode(),
                 "sha": "sha-" + path[:8]}
            return R(200, d)
        raise urllib.error.HTTPError(u, 404, "Not Found", {}, None)
    if m in ('PUT', 'PATCH', 'POST'):
        body = json.loads(req.data.decode() or '{}')
        if 'content' in body:
            obj = json.loads(base64.b64decode(body['content']).decode())
            PUTLOG.append((path, obj)); FS[path] = obj
            return R(200, {"content": {"sha": "new"}})
        return R(200, {})
    return R(200, {})

urllib.request.urlopen = fake_urlopen

def load(name, path):
    sp = importlib.util.spec_from_file_location(name, path)
    m = importlib.util.module_from_spec(sp); sp.loader.exec_module(m); return m

C = load('relay_contract', '/data/workspace/completion/scripts/relay_contract.py')
A = load('await_result', '/data/workspace/completion/scripts/await_result.py')
P = load('publish_receipt', '/data/workspace/completion/scripts/publish_receipt.py')
G = load('gitee_relay', '/data/workspace/completion/scripts/gitee_relay.py')
D = load('diag_gitee', '/data/workspace/completion/scripts/diag_gitee.py')
M = load('patch', '/data/workspace/completion/mi9/4py_patch.py')

print("\n【1】队列条目三字段铁律与 TTL")
i = C.make_queue_item('abc123', 'echo hi')
chk('make_queue_item 仅三字段', list(i.keys()) == ['cmd_id','command','_ts'], list(i.keys()))
ok, why = C.validate_queue_item(i); chk('合法条目通过', ok)
ok, why = C.validate_queue_item(dict(i, timeout=30))
chk('多余字段被拦（不再静默滞留）', not ok and 'unexpected:timeout' in why, why)
chk('TTL 超期判定', C.is_expired({'_ts': str(int(time.time())-99999)}, now=time.time()))
chk('TTL 未超期放行', not C.is_expired({'_ts': str(int(time.time()))}, now=time.time()))
chk('坏时间戳视作过期', C.is_expired({'_ts': 'oops'}))

print("\n【2】HMAC 签名（可选启用）")
os.environ['RELAY_HMAC_KEY'] = 'test-key-123'
c = C.make_command('echo signed')
chk('发车对象带 schema_version=2', c['schema_version'] == '2')
chk('发车对象带 sig', bool(c.get('sig')))
chk('合法签名通过', C.verify({k:v for k,v in c.items() if k!='sig'}, c['sig']))
bad = dict(c); bad['command'] = 'echo evil'
chk('篡改命令被拒', not C.verify({k:v for k,v in bad.items() if k!='sig'}, c['sig']))
rec = C.make_receipt('abc123', rc='0', stdout='hi\n')
chk('单文件回执带 sig', bool(rec.get('sig')))
chk('回执验签通过', C.verify_receipt(rec))
t = dict(rec); t['output'] = 'TAMPERED'
chk('回执篡改被拒', not C.verify_receipt(t))
os.environ.pop('RELAY_HMAC_KEY')
chk('无密钥时验签放行（兼容现网）', C.verify(c, ''))

print("\n【3】归一化：三种方言 → 元宝侧收据")
r1 = C.normalize_receipt({'cmd_id':'x','rc':'0','stdout':'A\n'})
chk('4.py 列表方言 rc/stdout', r1['exit_code']=='0' and r1['output']=='A\n' and r1['status']=='ok')
r2 = C.normalize_receipt(C.make_receipt('y', rc='0', stdout='B\n'))
chk('单文件方言', r2['id']=='y' and r2['output']=='B\n')
r3 = C.normalize_receipt({'cmd_id':'z','rc':'3','stdout':'boom','stderr':'E'})
chk('非零 rc → status=error', r3['status']=='error', r3['status'])
r4 = C.normalize_receipt({'cmd_id':'w','status':'expired','reason':'age>1800s'})
chk('负回执状态透传', r4['status']=='expired' and r4['reason']=='age>1800s')

print("\n【4】await_result：单文件优先 / 验签 / 回落 / 状态输出")
A.TOKEN='x'; A.TARGET='cid001'; PUTLOG.clear()
FS['receipts/cid001.json'] = C.make_receipt('cid001', rc='0', stdout='SINGLE_OK\n')
FS['result_queue.json'] = {'results':[{'cmd_id':'cid001','rc':'9','stdout':'LIST\n'}]}
gout = '/tmp/gout_completion'; open(gout,'w').close()
os.environ['GITHUB_OUTPUT']=gout; os.environ.pop('GITHUB_STEP_SUMMARY',None)
r = A.look_once()
chk('单文件优先于列表', r['output']=='SINGLE_OK\n', r['output'])
chk('单文件命中 status=ok', r['status']=='ok')
A.write_out(r)
o = open(gout).read()
chk('GITHUB_OUTPUT 带 status', 'status=ok' in o, o)
chk('GITHUB_OUTPUT 带 schema_version', 'schema_version=2' in o)
os.environ['RELAY_HMAC_KEY']='test-key-123'
FS['receipts/cid001.json'] = dict(C.make_receipt('cid001', rc='0', stdout='S\n'), sig='deadbeef')
r = A.look_once(); chk('验签失败 → schema_error', r['status']=='schema_error', r['status'])
os.environ.pop('RELAY_HMAC_KEY')
del FS['receipts/cid001.json']
r = A.look_once(); chk('单文件缺失回落列表', r['exit_code']=='9' and r['output']=='LIST\n')

print("\n【5】publish_receipt：状态细分 + 死信留档")
PUTLOG.clear()
os.environ.update({'GITHUB_TOKEN':'x','RELAY_ID':'cid002',
                   'RESULT_EXIT_CODE':'0','RESULT_OUTPUT_B64':base64.b64encode(b'OK\n').decode(),
                   'RESULT_STATUS':'ok','RESULT_REASON':'','RESULT_SCHEMA_VERSION':'2'})
P.main()
chk('正常回执写 receipts/latest.json', any(p=='receipts/latest.json' and o['status']=='ok' for p,o in PUTLOG))
chk('正常回执不写死信', not any(p.startswith('dead_letter/') for p,o in PUTLOG))
PUTLOG.clear()
os.environ.update({'RELAY_ID':'cid003','RESULT_EXIT_CODE':'','RESULT_OUTPUT_B64':'',
                   'RESULT_STATUS':'timeout','RESULT_REASON':'receipt_missing_or_trimmed'})
P.main()
chk('超时写 dead_letter/<id>.json', any(p=='dead_letter/cid003.json' for p,o in PUTLOG))
dl = [o for p,o in PUTLOG if p=='dead_letter/cid003.json']
chk('死信带 hint', bool(dl) and '4py_patch' in dl[0]['hint'])
chk('latest 仍反映 timeout', any(p=='receipts/latest.json' and o['status']=='timeout' for p,o in PUTLOG))

print("\n【6】发车闸门与队列构造自检")
os.environ.update({'GITEE_TOKEN':'x','EVENT_NAME':'push',
                   'INPUT_COMMAND':'echo from-sig','INPUT_TIMEOUT':'30'})
os.environ['RELAY_HMAC_KEY']='test-key-123'
# 造一个签名正确的 commands 文件让 commit_command 拿到
os.environ['GITHUB_TOKEN']='x'; os.environ['GITHUB_SHA']='abc123'
os.environ['GITHUB_REPOSITORY']='wagziqag/phone-automation-system'
os.environ['GITHUB_WORKSPACE']='/tmp/ws_completion'
os.makedirs('/tmp/ws_completion/commands', exist_ok=True)
sigcmd = C.make_command('echo SIGNED_CMD')
json.dump(sigcmd, open('/tmp/ws_completion/commands/signed.json','w'))
FS['commits/abc123'] = {'files':[{'filename':'commands/signed.json','status':'added'}]}
# commit API 走 github.com，需按 URL 兼容：把 GITHUB_API 指向内存 FS
orig = urllib.request.urlopen
def urlopen2(req, timeout=None):
    u = req.full_url if hasattr(req,'full_url') else str(req)
    if 'api.github.com' in u and '/commits/' in u:
        return R(200, {'files':[{'filename':'commands/signed.json','status':'added'}]})
    return orig(req, timeout=timeout)
urllib.request.urlopen = urlopen2
G.TOKEN='x'
os.environ.pop('GITHUB_STEP_SUMMARY',None)
gout2='/tmp/gout_relay'; open(gout2,'w').close(); os.environ['GITHUB_OUTPUT']=gout2
FS['cmd_queue.json'] = {'queue': [], 'updated':''}
rc = G.main()
chk('签名正确 → relay 成功', rc in (0,None), rc)
qi = FS['cmd_queue.json']['queue'][-1]
chk('写入 Gitee 的仍是三字段', set(qi)=={'cmd_id','command','_ts'}, list(qi))
chk('push 路径取 commit API 真命令（不被 dispatch 默认值污染）',
    qi['command']=='echo SIGNED_CMD', qi['command'])
chk('Step Summary 输出 schema_version', 'schema_version=2' in open(gout2).read())
urllib.request.urlopen = orig

print("\n【7】诊断脱敏（不把 stdout 内容同步进公开仓库）")
D.TOKEN='x'; D.GH_TOKEN='x'; D.TARGET='cid001'
FS['result_queue.json']={'results':[{'cmd_id':'cid001','rc':'0','stdout':'SECRET_OUTPUT_CONTENT','timestamp':'x'}]}
FS['cmd_queue.json']={'queue':[{'cmd_id':'cid002','command':'echo SECRET_CMD','_ts':str(int(time.time())-99999)}],'updated':''}
PUTLOG.clear(); D.main()
snap = [o for p,o in PUTLOG if p=='diagnostics/gitee-snapshot.json'][0]
blob = json.dumps(snap, ensure_ascii=False)
chk('快照不含 stdout 内容', 'SECRET_OUTPUT_CONTENT' not in blob)
chk('快照不含 command 内容', 'echo SECRET_CMD' not in blob)
chk('快照含长度统计', 'stdout_len' in blob or 'command_len' in blob)
chk('契约体检识别超期条目', snap['contract']['expired_items'] and
    snap['contract']['expired_items'][0]['cmd_id']=='cid002', snap['contract'])

print("\n【8】MI9 补丁三处行为")
chk('check_item 合法', M.check_item({'cmd_id':'a','command':'echo','_ts':str(int(time.time()))})==(True,'ok',''))
chk('check_item 拦多余字段', M.check_item({'cmd_id':'a','command':'echo','_ts':str(int(time.time())),'timeout':30})[1]=='schema_error')
chk('check_item 判过期', M.check_item({'cmd_id':'a','command':'echo','_ts':'1'})[1]=='expired')

print(f"\n{'='*46}\n通过 {PASS} / 失败 {FAIL}\n{'='*46}")
sys.exit(1 if FAIL else 0)
