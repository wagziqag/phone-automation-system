#!/usr/bin/env python3
# evolution_gate.py —— 自进化治理门禁（纯标准库，可回滚灰度的准入校验）
# 校验 evolution_policy.json 的四层→ACL 映射、红线、只降不升、unknown 不重放等纪律。
# 用法: python3 evolution_gate.py --selftest  /  python3 evolution_gate.py <policy.json>
import json, os, sys

P = os.path.join(os.path.dirname(__file__), 'evolution_policy.json')


def load(p=P):
    with open(p, encoding='utf-8') as f:
        return json.load(f)


def check(d):
    errs = []
    def E(s): errs.append(s)

    # 1 四层齐
    layers = {x['layer']: x for x in d.get('four_layers', [])}
    if set(layers) != {'L1_context', 'L2_skill', 'L3_swarm', 'L4_strategy'}:
        E('四层不齐')
    # 2 只有上下文/技能可写
    mutable = {k for k, v in layers.items() if v.get('allowed_to_mutate')}
    if mutable != {'L1_context', 'L2_skill'}:
        E('可写层应为 L1/L2，实际 %s' % sorted(mutable))
    # 3 群体/策略必须禁止
    for k in ('L3_swarm', 'L4_strategy'):
        if layers.get(k, {}).get('allowed_to_mutate'):
            E('%s 不应可写' % k)
        if '禁止' not in layers.get(k, {}).get('verdict', ''):
            E('%s 的 verdict 未写禁止' % k)
    # 4 ACL 层级
    acl = d.get('acl_matrix', {})
    for k in ('A0_session', 'A1_device', 'A2_skills', 'A3_human'):
        if k not in acl: E('缺 ACL %s' % k)
    if layers.get('L1_context', {}).get('acl') != 'A0_session': E('L1 应映射 A0')
    if layers.get('L2_skill', {}).get('acl') != 'A2_skills': E('L2 应映射 A2')
    # 5 meta/queue 不可写
    fp = set(acl.get('forbidden_paths', []))
    for need in ('4.py', 'boot', '/system', 'meta/relay_contract.py', 'meta/policy.json', 'queue'):
        if need not in fp: E('forbidden_paths 缺 %s' % need)
    # 6 治理纪律
    g = d.get('governance', {})
    for k in ('trace_id', 'cfg_hash', 'req_id', 'receipt', 'retry', 'degrade', 'one_variable', 'readback'):
        if k not in g: E('governance 缺 %s' % k)
    if 'only_down' not in g.get('degrade', ''): E('degrade 非 only_down')
    if 'unknown' not in g.get('receipt', ''): E('receipt 未声明 unknown 不重放')
    # 7 红线
    rl = d.get('redlines', [])
    for need in ('不动 4.py / boot / 分区', '必回读才报成功', '降级只降不升', 'LX04 零 Key', '沙盒不编译 APK，编译在 MI9'):
        if need not in rl: E('redlines 缺 %s' % need)
    # 8 语音升级不得取消 400ms 兜底
    ups = d.get('voice_upgrade_from_shared_config', [])
    half = [u for u in ups if '播放头' in u.get('borrow', '')]
    if not half: E('缺半双工播放头判据升级项')
    elif '400ms' not in half[0].get('action', ''): E('播放头升级未保留 400ms 兜底')
    if not any('零 Key' in u.get('action', '') or '密钥分层' in u.get('borrow', '') for u in ups):
        E('缺密钥分层项')
    # 9 真机锚点
    a = d.get('real_device_anchor', {})
    if 'learn.json' not in a or 'on=false' not in a.get('learn.json', ''):
        E('真机锚点未记录 learn.json.on=false')
    if 'evo.json' not in a or 'world.json' not in a: E('缺 evo/world 锚点')
    # 10 验收项
    acc = d.get('acceptance', [])
    if not any('L3/L4' in x for x in acc): E('验收缺 L3/L4 拒绝项')
    if not any('trace_id' in x for x in acc): E('验收缺全链路 trace_id')

    return errs


def selftest():
    errs = check(load())
    if errs:
        for e in errs: print('[FAIL]', e)
        print('[SELFTEST] FAIL %d' % len(errs)); return 2
    print('[SELFTEST] PASS 10 groups / 0 errors')
    return 0


if __name__ == '__main__':
    if '--selftest' in sys.argv:
        sys.exit(selftest())
    p = sys.argv[1] if len(sys.argv) > 1 else P
    errs = check(load(p))
    for e in errs: print('[FAIL]', e)
    print('[GATE]', 'PASS' if not errs else 'FAIL', 'errors=%d' % len(errs))
    sys.exit(0 if not errs else 2)
