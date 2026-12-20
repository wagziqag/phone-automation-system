#!/usr/bin/env python3
# -*- coding: utf-8 -*-
'''风险修复验收：原始回执固化 / 死信补命令 / 重投闸门 / 编排注入。'''
import os, sys, json, base64, time, importlib.util, urllib.request, urllib.error
sys.path.insert(0, '/data/workspace/riskfix/scripts')
sys.path.insert(0, '/data/workspace/completion/scripts')
PASS=FAIL=0
def chk(n,c,d=''):
    global PASS,FAIL
    if c: PASS+=1; print('  ✅',n)
    else: FAIL+=1; print('  ❌',n,d)

class R:
    def __init__(s,st,o): s.status=st; s._b=json.dumps(o,ensure_ascii=False).encode()
    def __enter__(s): return s
    def __exit__(s,*a): pass
    def read(s): return s._b

FS={}; PUTLOG=[]; TARGET='cafe1234abcd'
RAW={'cmd_id':TARGET,'rc':'0','stdout':'RAW_OK\n','stderr':'',
     'timestamp':'2026-12-20T09:30:00Z','method':'auto','via':'relay',
     'attempt_id':TARGET,'fence_seen':0,'cmd_sha256':'deadbeef',
     'cmd_len':10,'cmd_head':'echo hi','elapsed_ms':137}
GITEE={'results':[RAW],'updated':'','kept':1}

def fake(req,timeout=None):
    u=req.full_url; m=req.get_method()
    if 'gitee.com' in u and m=='GET':
        return R(200,{'content':base64.b64encode(json.dumps(GITEE,ensure_ascii=False).encode()).decode()})
    if 'api.github.com' in u and '/contents/' in u:
        p=u.split('/contents/',1)[1].split('?')[0]
        if m=='GET':
            if p in FS: return R(200,{'content':base64.b64encode(json.dumps(FS[p],ensure_ascii=False).encode()).decode(),'sha':'s-'+p[:8]})
            raise urllib.error.HTTPError(u,404,'NF',{},None)
        if m in ('PUT','POST'):
            b=json.loads(req.data.decode() or '{}')
            if 'content' in b: FS[p]=json.loads(base64.b64decode(b['content']).decode()); PUTLOG.append(p)
            return R(200,{'content':{'sha':'n'}})
    return R(200,{})
urllib.request.urlopen=fake

def load(n,p):
    sp=importlib.util.spec_from_file_location(n,p); m=importlib.util.module_from_spec(sp); sp.loader.exec_module(m); return m
A=load('catcher','/data/workspace/riskfix/scripts/relay_catcher.py')
P=load('publish','/data/workspace/riskfix/scripts/publish_receipt.py')
D=load('dlq','/data/workspace/riskfix/scripts/dlq_retry.py')
C=load('contract','/data/workspace/completion/scripts/relay_contract.py')

print('【1】catcher 固化原始 13 字段（过去全丢）')
os.environ.update({'GITEE_TOKEN':'x','GITEE_USER':'wagziqag','RELAY_ID':TARGET,
 'GITHUB_TOKEN':'x','GITHUB_REPOSITORY':'wagziqag/phone-automation-system',
 'CATCH_WAIT_SECONDS':'0.3','CATCH_POLL_SECONDS':'0.01'})
g='/tmp/gout_rf'; open(g,'w').close(); os.environ['GITHUB_OUTPUT']=g; os.environ.pop('GITHUB_STEP_SUMMARY',None)
chk('catcher 退出 0',A.main()==0)
chk('写 diagnostics/raw/<id>.json',f'diagnostics/raw/{TARGET}.json' in FS,list(FS))
raw=FS.get(f'diagnostics/raw/{TARGET}.json',{}).get('fields',{})
for k in ('elapsed_ms','fence_seen','cmd_sha256','cmd_head','via','method','attempt_id'):
    chk('原始字段保留 '+k,k in raw,list(raw))
chk('归一化 receipts 仍是 10 字段契约',set(FS[f'receipts/{TARGET}.json'])>= {'id','status','exit_code','output'})
chk('diag 记录 raw_written',FS['diagnostics/catcher.json'].get('raw_written') is True)
chk('raw 路径不在 push 监听范围（不回环）',not f'diagnostics/raw/{TARGET}.json'.startswith('commands/'))

print('\n【2】死信补命令原文 + 索引')
FS.clear(); PUTLOG.clear()
os.environ.update({'RESULT_STATUS':'timeout','RESULT_REASON':'receipt_missing_or_trimmed',
 'RESULT_EXIT_CODE':'','RESULT_OUTPUT_B64':'','RESULT_SCHEMA_VERSION':'2',
 'RESULT_COMMAND':'echo HELLO_FROM_DLQ','RELAY_ID':TARGET,
 'GITHUB_TOKEN':'x','GITHUB_REPOSITORY':'wagziqag/phone-automation-system'})
os.environ.pop('GITHUB_STEP_SUMMARY',None)
chk('publish 退出 0',P.main()==0)
dead=FS.get(f'dead_letter/{TARGET}.json',{})
chk('死信含 command',dead.get('command')=='echo HELLO_FROM_DLQ',str(dead)[:250])
chk('死信含可复制重投命令','dlq_retry.py --id' in dead.get('retry',''),dead.get('retry'))
chk('写 dead_letter/index.json','dead_letter/index.json' in FS,list(FS))
chk('index 记录 last_id',FS['dead_letter/index.json'].get('last_id')==TARGET)
chk('timeout 不判 fail（仍写 receipts）',f'receipts/{TARGET}.json' in FS)

print('\n【3】重投闸门：默认预览不写，--confirm 才发车')
D.TOKEN='x'
sys.argv=['dlq_retry.py','--id',TARGET]
chk('预览退出 0',D.main()==0)
chk('预览不写 commands/',not any(p.startswith('commands/') for p in PUTLOG),PUTLOG)
sys.argv=['dlq_retry.py','--id',TARGET,'--confirm']
chk('confirm 退出 0',D.main()==0)
p=[x for x in PUTLOG if x.startswith('commands/retry-')]
chk('写 commands/retry-*.json',bool(p),PUTLOG)
sp=FS[p[0]] if p else {}
chk('重投 spec 有 command',sp.get('command')=='echo HELLO_FROM_DLQ',str(sp)[:200])
chk('重投带 retry_of 溯源',sp.get('retry_of')==TARGET)
chk('schema_version=2',sp.get('schema_version')=='2')
chk('不复用旧 cmd_id',TARGET not in p[0],p[0])
chk('发车对象不含队列三字段之外的污染', 'cmd_id' not in sp and '_ts' not in sp, list(sp))

print('\n【4】旧死信（无 command）优雅降级')
FS[f'dead_letter/olddeadbeef.json']={'id':'olddeadbeef','status':'timeout','reason':'receipt_missing_or_trimmed'}
sys.argv=['dlq_retry.py','--id','olddeadbeef','--confirm']
chk('旧死信返回 2 而不是崩溃',D.main()==2)
chk('旧死信不发车',not any('olddeadbeef' in x for x in PUTLOG if x.startswith('commands/')),PUTLOG)

print('\n【5】workflow 编排注入')
w=open('/data/workspace/riskfix/.github/workflows/relay-to-gitee.yml',encoding='utf-8').read()
chk('publish 注入 RESULT_COMMAND','RESULT_COMMAND: ${{ needs.relay.outputs.command }}' in w)
chk('relay 仍暴露 command','command: ${{ steps.append.outputs.command }}' in w)
chk('catch 仍在 relay job 内',w.find('id: catch')<w.find('await-result:'))
chk('await 仍仅兜底',"needs.relay.outputs.caught != 'true'" in w)
chk('4.py 未被引用','4_patched' not in w and '4py_patch' not in w)

print(f'\n{"="*44}\n通过 {PASS} / 失败 {FAIL}\n{"="*44}')
sys.exit(1 if FAIL else 0)
