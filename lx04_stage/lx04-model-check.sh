#!/bin/sh
# lx04-model-check.sh —— Live2D model3.json 双层舞台清单校验（Termux / Android sh 均可跑）
# 用法: sh lx04-model-check.sh <model3.json> [资源根目录]
# 检查：JSON 合法 / 官方三字段 / 文件存在 / 贴图≤1024 / 图层≤3 / 总内存≤6MB
#       / HitAreas.index 整数 / interactions.do 键白名单 / 不开第二窗口 / 降级只降不升
# 退出码：0 全过；2 有 ERROR；1 用法错
set -u
M="${1:-}"; ROOT="${2:-}"
[ -n "$M" ] || { echo "usage: $0 <model3.json> [res_root]"; exit 1; }
[ -f "$M" ] || { echo "[ERROR] 清单不存在: $M"; exit 2; }
[ -n "$ROOT" ] || ROOT=$(dirname "$M")

PY=$(command -v python3 || command -v python)
[ -n "$PY" ] || { echo "[ERROR] 无 python3"; exit 2; }

"$PY" - "$M" "$ROOT" <<'PYEOF'
import json, os, struct, sys
m, root = sys.argv[1], sys.argv[2]
errs, warns = [], []
def E(s): errs.append(s)
def W(s): warns.append(s)

try:
    d = json.load(open(m, encoding='utf-8'))
except Exception as e:
    E('JSON 解析失败: %s' % str(e)[:120]); d = {}

# 1 官方必备字段（真机实测：Version 在顶层，Moc/Textures 在 FileReferences 内）
fr = d.get('FileReferences')
if not isinstance(fr, dict):
    E('缺少官方必备段 FileReferences（Version/Moc/Textures 的真实归属）'); fr = {}
if 'Version' not in d: E('缺少官方必备字段 Version')
elif int(d['Version']) < 3: W('Version=%s 非 Cubism 4 清单（moc3 通常需要 3）' % d['Version'])
for k in ('Moc', 'Textures'):
    if k not in fr and k not in d: E('缺少官方必备字段 %s' % k)

# 2 文件存在
def exists(p):
    if not p: return False
    q = p if os.path.isabs(p) else os.path.join(root, p)
    return os.path.isfile(q)
moc = fr.get('Moc') or d.get('Moc', '')
if moc and not exists(moc): E('Moc 指向的文件不存在: %s' % moc)
texs = fr.get('Textures') or d.get('Textures', []) or []
# 引用文件存在性（表情/动作/物理/姿态/DisplayInfo）
for k in ('Physics', 'Pose'):
    v = fr.get(k)
    if v and not exists(v): E('%s 指向的文件不存在: %s' % (k, v))
# DisplayInfo(cdi3) 官方程序会忽略；缺它不影响出人，但 HitAreas 的 Drawable 序号就没了来源
v = fr.get('DisplayInfo')
if v and not exists(v):
    W('%s 不存在：官方程序忽略此段，但 HitAreas 的 Drawable 序号失去来源（需 Cubism Viewer 核对或补 cdi3）' % v)
for e in fr.get('Expressions', []) or []:
    f = e.get('File') if isinstance(e, dict) else e
    if f and not exists(f): E('Expressions %s 文件不存在: %s' % (e.get('Name') if isinstance(e, dict) else '?', f))
for grp, arr in (fr.get('Motions') or {}).items():
    for e in arr or []:
        f = e.get('File') if isinstance(e, dict) else e
        if f and not exists(f): E('Motions.%s 文件不存在: %s' % (grp, f))
for i, t in enumerate(texs):
    if not exists(t): E('Textures[%d] 不存在: %s' % (i, t))

# 3 贴图尺寸 ≤1024（读 PNG IHDR，不依赖 PIL）
total_bytes = 0
for i, t in enumerate(texs):
    q = t if os.path.isabs(t) else os.path.join(root, t)
    if not os.path.isfile(q): continue
    total_bytes += os.path.getsize(q)
    try:
        with open(q, 'rb') as f: h = f.read(24)
        if h[:8] == b'\x89PNG\r\n\x1a\n' and h[12:16] == b'IHDR':
            w, hh = struct.unpack('>II', h[16:24])
            if w > 1024 or hh > 1024:
                E('Textures[%d] 尺寸 %dx%d 超过 1024（LX04 硬限）' % (i, w, hh))
            else:
                print('[TEX] %d %s %dx%d' % (i, os.path.basename(q), w, hh))
    except Exception: pass

# 4 舞台层
st = d.get('_capsule_stage')
if not st:
    W('无 _capsule_stage（官方程序忽略此段，只有你的舞台读它）')
else:
    layers = st.get('layers', []) or []
    if len(layers) > 3: E('图层 %d 层 > 3（LX04 硬限）' % len(layers))
    zs = [l.get('z', -1) for l in layers]
    if len(set(zs)) != len(zs): E('layers 的 z 有重复，叠放顺序不确定')
    for l in layers:
        src = l.get('src')
        if src and not exists(src): E('layer %s 的 src 不存在: %s' % (l.get('id'), src))
        if l.get('type') == 'live2d' and l.get('model') not in ('.', None, ''):
            E('layer %s 的 model 应为 "."（同一份清单同时是舞台清单与人物清单）' % l.get('id'))
    if st.get('second_window') or st.get('new_window'):
        E('禁止开第二窗口（会复现黑方块）')
    if st.get('fps') and int(st['fps']) > 30: W('fps>30，LX04 建议恒定 30')

# 5 HitAreas：官方规范用 Id/Name，文档建议的扩展是小写 id/name + index
#   "点击没反应"第一大坑：index 必须对上 Cubism Viewer 里的 Drawable 序号
has = d.get('HitAreas', []) or []
for h in has:
    hid = h.get('Id') or h.get('id')
    if not hid: E('HitAreas 缺 Id/id')
    if 'index' in h:
        if not isinstance(h['index'], int) or isinstance(h['index'], bool):
            E('HitAreas %s 的 index 非整数（必须填 moc3 里真实 Drawable 序号）' % hid)
    else:
        W('HitAreas %s 无 index：官方 model3.json 本就不带，需舞台层按 Name 映射或由 cdi3 提供 Drawable 序号' % hid)

# 6 interactions：触发源 + do 键白名单
ALLOW = {'motion', 'expression', 'stage_fx', 'stage_set', 'stage_pair', 'walk_to', 'camera_follow', 'deny'}
FX = {'heart_burst', 'bg_warm', 'none'}
SRC = {'tap', 'voice', 'scene'}
ix = d.get('interactions', []) or []
hit_ids = {h.get('Id') or h.get('id') for h in has}
layer_ids = {l.get('id') for l in (st or {}).get('layers', []) or []}
wp = (st or {}).get('weather_pair', {}) or {}
pairs = wp.get('pairs', {}) or {}
for n, it in enumerate(ix):
    on = it.get('on', {}); do = it.get('do', {})
    if on.get('source') not in SRC: E('interactions[%d].on.source 非法: %s' % (n, on.get('source')))
    if on.get('hit') and on['hit'] not in hit_ids:
        E('interactions[%d].on.hit=%s 不在 HitAreas.Id 里' % (n, on['hit']))
    bad = set(do) - ALLOW
    if bad: E('interactions[%d].do 含非白名单键 %s' % (n, sorted(bad)))
    if do.get('stage_fx') and do['stage_fx'] not in FX:
        E('interactions[%d].stage_fx=%s 不在特效白名单' % (n, do['stage_fx']))
    sp = do.get('stage_pair')
    if sp:
        if sp not in pairs: E('interactions[%d].stage_pair=%s 不在 weather_pair.pairs' % (n, sp))
        elif set(pairs[sp]) != {'bg_far', 'bg_near'}:
            E('interactions[%d] 配对 %s 未同时给两层背景（会穿帮）' % (n, sp))
        elif not all(exists(v) for v in pairs[sp].values()):
            E('interactions[%d] 配对 %s 有背景文件不存在' % (n, sp))
    ss = do.get('stage_set')
    if ss and ss.get('layer') not in layer_ids:
        E('interactions[%d].stage_set.layer 不在 layers 里' % n)
    if ss and ss.get('src') and not exists(ss['src']):
        E('interactions[%d].stage_set.src 不存在: %s' % (n, ss['src']))
    if ss and ss.get('width', 0) > 512: W('stage_set width>512，512×512 已是安全降档档位')
# 视差与语音纪律
pxx = (st or {}).get('parallax', {}) or {}
if pxx.get('enable') and not (float(pxx.get('near', 0)) > float(pxx.get('far', 1))):
    E('parallax.near 应大于 far（近处动得多）')
vg = (st or {}).get('voice_guard', {}) or {}
if vg and int(vg.get('post_speak_protect_ms', 0)) != 400:
    E('voice_guard.post_speak_protect_ms 应为 400')
wk = (st or {}).get('walk', {}) or {}
if wk.get('enable') and wk.get('invalid_target') != 'reject_whole_utterance':
    E('walk.invalid_target 应为 reject_whole_utterance（乱说去不存在的地方整句撤回）')

# 7 内存：取消写死 6MB 上限 → 开机现场测 MemAvailable，按阶梯降级，人物绝不黑屏
mp = (st or {}).get('memory_policy', {}) or {}
if (st or {}).get('max_mem_mb'):
    E('仍存在写死内存上限 max_mem_mb=%s（应改为开机现场测量）' % st['max_mem_mb'])
if mp:
    if not mp.get('measure_at_boot'): E('memory_policy.measure_at_boot 未开')
    if not mp.get('never_black_actor'): E('memory_policy.never_black_actor 未开（人物可能黑屏）')
    ladder = mp.get('degrade_ladder', []) or []
    want = ['disable_fx', 'bg_draw_once', 'texture_half', 'single_bg_layer', 'safe_stage']
    if ladder and ladder != want: E('降级阶梯顺序不符 %s' % ladder)
    print('[MEM] textures total %.2fMB, no hard cap, ladder=%s' % (total_bytes / 1048576.0, ladder))
else:
    print('[MEM] textures total %.2fMB（无 memory_policy，建议补运行测内存与降级阶梯）' % (total_bytes / 1048576.0))

# 8 降级只降不升 / 回执纪律
if st and st.get('degrade') == 'up': E('degrade=up 违反「降级只降不升」')
print('[SUMMARY] Version=%s Moc=%s Textures=%d HitAreas=%d interactions=%d layers=%d' %
      (d.get('Version'), moc, len(texs), len(has), len(ix), len((st or {}).get('layers', []) or [])))
for w in warns: print('[WARN] ' + w)
for e in errs: print('[ERROR] ' + e)
print('[VERDICT] %s errors=%d warns=%d' % ('PASS' if not errs else 'FAIL', len(errs), len(warns)))
sys.exit(2 if errs else 0)
PYEOF
