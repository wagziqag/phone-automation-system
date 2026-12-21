/* world_rules.js + world_core.js —— 与上一轮契约一致的最小实现，供 parseIntent 端到端自测。
 * 真实设备沿用已部署版本；此处仅保证「理解→裁决→事务→diff」链路可离线验证。 */
(function (root) {
  'use strict';

  var SPEC = {
    hour:    {kind:'num', min:0, max:24},
    day:     {kind:'num', min:1, max:9999},
    weather: {kind:'enum', vals:['clear','cloud','rain','snow']},
    place:   {kind:'enum', vals:['bedroom','bathroom','dining','study','stage','park','mall','street','kitchen','balcony']},
    power:   {kind:'bool'},
    mood:    {kind:'num', min:-1, max:1},
    energy:  {kind:'num', min:0, max:100},
    hunger:  {kind:'num', min:0, max:100},
    social:  {kind:'num', min:0, max:100}
  };
  // 外部可写字段。hour 允许「天黑/天亮」类指令直接改（值域 0..24 已由 SPEC 约束）；
  // 但 op.op==='sys' 的写法仍仅 tick 可用（见下方 isSys 防伪），两层互不冲突。
  var EXT = {weather:1, place:1, power:1, hour:1, mood:1, energy:1, hunger:1, social:1};

  function applyOne(draft, op, cause) {
    var spec = SPEC[op.path];
    if (!spec) return {ok:false, reason:'not_in_whitelist'};
    var isSys = (op.op === 'sys');
    if (isSys && cause !== 'tick') return {ok:false, reason:'sys_write_forbidden'};
    if (!isSys && !EXT[op.path])  return {ok:false, reason:'field_not_writable'};

    if (op.path === 'power' && op.value === false && draft.place === 'stage')
      return {ok:false, reason:'cannot_cut_power_on_stage'};

    var v = op.value, from = draft[op.path];
    if (spec.kind === 'num') {
      if (typeof v !== 'number' || !isFinite(v)) return {ok:false, reason:'not_a_number'};
      if (v < spec.min || v > spec.max) return {ok:false, reason:'out_of_range'};
    } else if (spec.kind === 'bool') {
      if (typeof v !== 'boolean') return {ok:false, reason:'not_a_bool'};
    } else if (spec.kind === 'enum') {
      if (spec.vals.indexOf(v) < 0) return {ok:false, reason:'not_in_enum'};
    }
    draft[op.path] = v;
    return {ok:true, from:from, to:v};
  }
  root.WorldRules = { applyOne: applyOne, SPEC: SPEC };

  // ---------- store ----------
  var defaults = {t:0, day:1, hour:8, weather:'clear', place:'bedroom', power:true,
                  mood:0.2, energy:80, hunger:30, social:60};
  var state = clone(defaults);
  var listeners = [];
  function clone(o){ return JSON.parse(JSON.stringify(o)); }

  function _commit(ops, cause) {
    var draft = clone(state), changes = [], seen = {};
    for (var i=0;i<ops.length;i++){
      var op = ops[i];
      if (!op || !op.path) return {ok:false, reason:'bad_op', at:i};
      if (seen[op.path]) return {ok:false, reason:'dup_path', at:i, path:op.path};
      seen[op.path] = 1;
      var r = applyOne(draft, op, cause);
      if (!r.ok) return {ok:false, reason:r.reason, at:i, path:op.path};
      changes.push({path:op.path, from:r.from, to:r.to});
    }
    if (changes.length === 0) return {ok:true, diff:null};
    var diff = {t:draft.t, cause:cause, changes:changes};
    state = draft;
    for (var k=0;k<listeners.length;k++){ try{ listeners[k](diff); }catch(e){} }
    return {ok:true, diff:diff};
  }

  root.WorldCore = {
    getState: function(){ return clone(state); },
    // 文本入口：理解→事务。拒绝时世界完全不变。
    say: function(text, cause){
      var p = root.parseIntent(text);
      if (!p.ok) return {ok:false, stage:'parse', reason:p.reason, intent:p.intent};
      var r = _commit(p.ops, cause || 'user');
      return {ok:r.ok, stage:'commit', intent:p.intent, reason:r.reason, diff:r.diff||null, at:r.at, path:r.path};
    },
    propose: function(ops, cause){ return _commit(ops, cause); },
    onDiff: function(fn){ listeners.push(fn); },
    reset: function(s){ state = clone(s || defaults); }
  };
})(typeof window !== 'undefined' ? window : global);
