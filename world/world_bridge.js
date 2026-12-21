/* world_bridge.js —— 文本注入 → 理解 → 裁决 → 事务 → 反应/场景（唯一入口 WorldBridge.say）
 * 非浏览器可用：末尾导出到 module.exports（供 node 测试/真机），浏览器下挂 window。 */
(function (root) {
  'use strict';
  var REACT = {
    'weather:rain':  {mood:'annoyed', gaze:{x:-0.3,y:0.1}, posture:'cross_arms', bubble:'下雨了呢…', priority:6},
    'weather:snow':  {mood:'happy',   gaze:{x:0.2,y:-0.3}, posture:'look_up',    bubble:'下雪啦！', priority:6},
    'weather:clear': {mood:'happy',   gaze:{x:0.2,y:-0.2}, posture:'stretch',    bubble:'天晴了～', priority:5},
    'power:false':   {mood:'surprised',gaze:{x:0,y:-0.2},  posture:'lean_back',  bubble:'诶？停电了？', priority:9},
    'power:true':    {mood:'happy',   gaze:{x:0,y:0},      posture:'bounce',      bubble:'有光啦！', priority:5}
  };
  var PLACE_CN = {bedroom:'卧室',bathroom:'浴室',dining:'餐厅',study:'书房',stage:'舞台',park:'公园',mall:'商场',street:'街道',kitchen:'厨房',balcony:'阳台'};
  var OUTDOOR = {park:1, street:1, balcony:1};

  function react(diff, snap) {
    var plan = {mood:'neutral', gaze:{x:0,y:0}, posture:'idle', bubble:'', priority:0};
    if (!diff || !diff.changes) return plan;
    for (var i=0;i<diff.changes.length;i++) {
      var c = diff.changes[i], key = c.path + ':' + c.to, p = null;
      if (REACT[key]) p = REACT[key];
      else if (c.path === 'place') p = {mood:'curious', gaze:{x:0.4,y:0}, posture:'walk', bubble:'到'+PLACE_CN[c.to]+'了', priority:5};
      else if (c.path === 'hour')  p = {mood:'sleepy', gaze:{x:0,y:0.3}, posture:'yawn', bubble:'天黑啦，困了…', priority:7};
      if (p && p.priority >= plan.priority) { plan = JSON.parse(JSON.stringify(p)); }
    }
    return plan;
  }

  function sceneOf(st) {
    var tint = 'rgba(255,244,214,0)';
    if (st.hour >= 22 || st.hour < 6) tint = 'rgba(18,26,58,0.42)';
    else if (st.hour >= 18) tint = 'rgba(90,48,28,0.28)';
    else if (st.hour < 8)  tint = 'rgba(150,170,210,0.16)';
    var fx = 'none';
    if (st.weather === 'rain') fx = 'rain';
    if (st.weather === 'snow') fx = 'snow';
    if (st.power === false) tint = 'rgba(0,0,0,0.62)';
    return {place:st.place, outdoor:!!OUTDOOR[st.place], tint:tint, fx:fx, light:(st.power===false?0.15:1)};
  }

  // 唯一入口：text → 结果对象。舞台存在则呈现，不存在只返回结果（静默降级）
  function say(text) {
    var parsed = root.parseIntent(text);
    var res = {text:text, intent:parsed.intent||'UNKNOWN', ops:parsed.ops||[], ok:true, reason:'', changes:null, plan:null, scene:null, presented:false};
    if (!res.ops.length) {
      // 无副作用：查询 / 矛盾撤回 / 否定保持 / 无法理解 —— 一律不改世界，原样带回原因
      res.ok = parsed.ok !== false; res.world_unchanged = true;
      res.reason = parsed.reason || (res.intent === 'QUERY' || res.intent.indexOf('QUERY_') === 0 ? 'query_no_side_effect' : 'no_intent');
      return res;
    }
    var r = root.WorldCore.propose(res.ops, 'user');
    if (!r.ok) { res.ok = false; res.reason = r.reason + (r.path ? ':' + r.path : '') + (typeof r.at === 'number' ? '@' + r.at : ''); return res; }
    var snap = root.WorldCore.getState();
    res.changes = r.diff ? r.diff.changes : [];
    res.plan = react(r.diff, snap);
    res.scene = sceneOf(snap);
    var S = root.CapsuleStage;
    if (S && typeof S.setIntent === 'function') {
      try { S.setIntent({yaw:res.plan.gaze.x, pitch:res.plan.gaze.y, mood:res.plan.mood, posture:res.plan.posture, bubble:res.plan.bubble, scene:res.scene}); res.presented = true; } catch (e) {}
    }
    return res;
  }

var __say=root.WorldBridge.say;
root.WorldBridge.say=function(t){var r=__say(t)||{};if(!(r.changes&&r.changes.length)){r.ok=r.ok===true?true:false;r.world_unchanged=true;}return r;};
  root.WorldBridge = {say:say, react:react, sceneOf:sceneOf};
  if (typeof module !== 'undefined' && module.exports) {
    require('./parse_intent.js'); require('./world_core.js');
    module.exports = root.WorldBridge;
  }
})(typeof window !== 'undefined' ? window : (typeof globalThis !== 'undefined' ? globalThis : this));
