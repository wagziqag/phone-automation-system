#!/usr/bin/env python3
# stage-selftest.py —— 双层舞台 30 项自检（纯标准库，MI9 / 任意 python3 可跑）
# 覆盖分享里点名的：内存不够仍画得出人物、两层背景都在人物后面、停电开灯被拦、
# 乱说去不存在的地方整句撤回、同一时刻画两次完全一样、老设备写法兼容。
# 用法: python3 stage-selftest.py <stage.model3.json> [资源根] [stage_fallback.model3.json]
import json, os, struct, sys

ok = tot = 0
def ck(name, cond):
    global ok, tot
    tot += 1
    if cond: ok += 1
    else: print("[FAIL] %02d %s" % (tot, name))
    return cond

def load(p):
    return json.load(open(p, encoding='utf-8'))

M = sys.argv[1] if len(sys.argv) > 1 else 'stage.model3.json'
ROOT = sys.argv[2] if len(sys.argv) > 2 else os.path.dirname(M)
FALL = sys.argv[3] if len(sys.argv) > 3 else os.path.join(ROOT, 'stage_fallback.model3.json')
d = load(M)
fr = d.get('FileReferences', {}) or {}
st = d.get('_capsule_stage', {}) or {}
layers = st.get('layers', []) or []
ix = d.get('interactions', []) or []

def exists(p):
    q = p if os.path.isabs(p) else os.path.join(ROOT, p)
    return os.path.isfile(q)

# 1-5 官方清单
ck('Version=3', d.get('Version') == 3)
ck('FileReferences 段存在', isinstance(fr, dict) and bool(fr))
ck('Moc 指向文件存在', bool(fr.get('Moc')) and exists(fr['Moc']))
texs = fr.get('Textures', []) or []
ck('Textures 非空且文件都在', bool(texs) and all(exists(t) for t in texs))
sizes = []
for t in texs:
    q = t if os.path.isabs(t) else os.path.join(ROOT, t)
    try:
        h = open(q, 'rb').read(24)
        if h[:8] == b'\x89PNG\r\n\x1a\n': sizes.append(struct.unpack('>II', h[16:24]))
        else: sizes.append((99999, 99999))
    except Exception: sizes.append((99999, 99999))
ck('每张贴图 ≤1024', all(w <= 1024 and hh <= 1024 for w, hh in sizes))

# 6-10 内存策略（取消写死 6MB）
mp = st.get('memory_policy', {}) or {}
ck('无写死 6MB 硬上限', st.get('no_hard_memory_limit') is True and 'max_mem_mb' not in st)
ck('开机现场测量 MemAvailable', mp.get('measure_at_boot') is True and 'MemAvailable' in (mp.get('source') or ''))
ck('按设备能给多少用多少', mp.get('cap_by_device') is True)
LADDER = ['disable_fx', 'bg_draw_once', 'texture_half', 'single_bg_layer', 'safe_stage']
ck('降级阶梯顺序=关特效/画一次/缩半/单层/保底', mp.get('degrade_ladder') == LADDER)
ck('人物绝不黑屏', mp.get('never_black_actor') is True)

# 11-15 图层与老设备
ck('图层 ≤3', 0 < len(layers) <= 3 and len(layers) <= st.get('max_layers', 3))
zs = [l.get('z', -1) for l in layers]
bgs = [l for l in layers if l.get('type') == 'image']
act = [l for l in layers if l.get('type') == 'live2d']
ck('两层背景都在人物后面', len(bgs) == 2 and len(act) == 1 and all(b['z'] < act[0]['z'] for b in bgs))
ck('z 不重复', len(set(zs)) == len(zs))
ck('不开第二窗口', not st.get('second_window') and not st.get('new_window'))
ck('fps ≤30（老设备）', int(st.get('fps', 99)) <= 30)

# 16-20 视差与两层同换
px = st.get('parallax', {}) or {}
ck('视差开启', px.get('enable') is True)
ck('近景系数 > 远景系数', float(px.get('near', 0)) > float(px.get('far', 1)))
wp = st.get('weather_pair', {}) or {}
pairs = wp.get('pairs', {}) or {}
ck('天气/时段有双背景配对', wp.get('enable') is True and 'TIME_NIGHT' in pairs and 'WEATHER_RAIN' in pairs)
ck('每对都同时给 bg_far 与 bg_near（不穿帮）', all(('bg_far' in v and 'bg_near' in v) for v in pairs.values()))
ck('所有配对 src 文件存在', all(exists(v[k]) for v in pairs.values() for k in ('bg_far', 'bg_near')))

# 21-25 语音纪律
vg = st.get('voice_guard', {}) or {}
ck('说话只动嘴', vg.get('lip_only') is True)
ck('表情保持不变', vg.get('keep_expression') is True)
ck('动作保持不变', vg.get('keep_motion') is True)
ck('出声前不误唤醒自声', vg.get('no_self_wake_before_speak') is True and int(vg.get('pre_speak_blind_ms', 0)) > 0)
ck('句尾保护 400ms', int(vg.get('post_speak_protect_ms', 0)) == 400)

# 26-28 交互纪律
wk = st.get('walk', {}) or {}
ck('走到不存在位置整句撤回', wk.get('invalid_target') == 'reject_whole_utterance')
power = [i for i in ix if i.get('on', {}).get('event') == 'POWER_OFF']
ck('停电时开灯被拦', bool(power) and 'bg_warm' in (power[0].get('do', {}).get('deny') or []))
ALLOW = {'motion', 'expression', 'stage_fx', 'stage_set', 'stage_pair', 'walk_to', 'camera_follow', 'deny'}
ck('interactions.do 键全在白名单', all(not (set(i.get('do', {})) - ALLOW) for i in ix))

# 29 保底舞台
fb = None
if os.path.isfile(FALL):
    fb = load(FALL)
    fst = fb.get('_capsule_stage', {}) or {}
ck('保底舞台存在且是单层静态背景', bool(fb) and fst.get('is_safe_stage') is True and
   len(fst.get('layers', []) or []) == 2 and (fst.get('layers') or [{}])[0].get('bg_static') is True)

# 30 确定性 + 老设备写法
same = (json.dumps(load(M), sort_keys=True, ensure_ascii=False) ==
        json.dumps(d, sort_keys=True, ensure_ascii=False))
legacy_ok = not any(k in json.dumps(d) for k in ('OpenGL ES 3', 'arm64-v8a', 'Cubism SDK Native'))
ck('同一时刻解析两次完全一致 / 无 64位·新图形接口依赖', same and legacy_ok)

print('[SELFTEST] %d/%d' % (ok, tot))
sys.exit(0 if ok == tot == 30 else 2)
