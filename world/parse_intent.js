/* parse_intent.js —— 文本 → 声明式 WorldOp[]（最小可用版）
 * 覆盖五类：下雨 / 天黑 / 去公园 / 停电 / 开灯
 * 设计要点（全部对齐既有 world_core / world_rules 契约）：
 *  1. 只做「理解」，不做「裁决」。输出 ops 交给 WorldCore.propose()，白名单/范围/前置条件仍在 rules 层。
 *  2. 纯 ES5、零依赖、无正则回溯风险；确定性：同输入永远同输出（可当回归基线）。
 *  3. 否定词（不/别/不要/没/勿/不用）对「二值类意图」做极性翻转；对「移动类」使意图失效。
 *  4. 多分句（然后/接着/再/，/。/；…）拆成多 op；同一 path 被写两次 → contradiction（整句撤回，世界不变）。
 *  5. 查询类（天气怎么样…）→ intent=QUERY，ops=[]，不改世界。
 *  6. 无法识别 / 白名单外地点（如月球）→ 仍产出 op，交由 rules 层拒绝（世界不变），保持「理解」与「裁决」分层。
 */
(function (root) {
  'use strict';

  // ---- 文本规范化：全角→半角、去空白、去首尾 ----
  function normalize(s) {
    if (typeof s !== 'string') return '';
    var out = '';
    for (var i = 0; i < s.length; i++) {
      var c = s.charCodeAt(i);
      if (c === 0x3000) c = 32;                       // 全角空格
      else if (c >= 0xFF01 && c <= 0xFF5E) c = c - 0xFEE0; // 全角可见字符→半角
      out += String.fromCharCode(c);
    }
    return out.replace(/\s+/g, '').toLowerCase();
  }

  // ---- 否定词与双重否定 ----
  var NEG = ['不要', '不用', '别', '不', '没', '没有', '勿', 'stop', 'dont', "don't"];
  var DOUBLE_NEG = ['不是不', '不能不', '不得不', '不会不', '没有不', '未必不', '莫不', '无不'];

  function hasDoubleNeg(t) {
    for (var i = 0; i < DOUBLE_NEG.length; i++) if (t.indexOf(DOUBLE_NEG[i]) >= 0) return true;
    return false;
  }
  function negated(t) {
    if (hasDoubleNeg(t)) return false; // 双重否定=肯定
    for (var i = 0; i < NEG.length; i++) if (t.indexOf(NEG[i]) >= 0) return true;
    return false;
  }

  // ---- 地点词典（只保证「公园」在列；其余是白名单内的合法地点，方便扩展）----
  var PLACES = {
    '公园': 'park', '花园': 'park',
    '卧室': 'bedroom', '房间': 'bedroom', '屋里': 'bedroom',
    '浴室': 'bathroom', '卫生间': 'bathroom',
    '餐厅': 'dining', '书房': 'study', '舞台': 'stage',
    '商场': 'mall', '街道': 'street', '街上': 'street',
    '厨房': 'kitchen', '阳台': 'balcony'
  };

  // ---- 分句 ----
  var SPLIT = /(?:然后|接着|之后|完了|再|，|,|。|;|；|、|\n)+/;

  // ---- 单分句解析 → {intent, ops[]} 或 null ----
  // 优先级：查询 > 天气 > 昼夜 > 用电 > 移动。先命中先返回，避免「下雨天去公园」这类被拆句处理。
  function parseClause(raw) {
    var t = normalize(raw);
    if (!t) return null;
    var neg = negated(t);

    // 0) 查询类（不改世界）
    if (/天气怎么样|什么天气|天气如何|几度|几点|now天气|天气呢|今天天气/.test(t)) {
      return { intent: 'QUERY_WEATHER', ops: [] };
    }
    if (/在哪|在哪儿|哪里|在干嘛|在干什么|状态/.test(t)) {
      return { intent: 'QUERY_STATE', ops: [] };
    }

    // 1) 天气：雨/雪/晴
    //    停雨/出太阳/天晴 → clear（正向）；下雨 → rain；否定「下雨」→ clear
    if (/停雨|雨停|不下了|出太阳|天晴|放晴|晴天/.test(t)) {
      return { intent: 'SET_WEATHER_CLEAR', ops: [opSet('weather', 'clear')] };
    }
    if (/下雨|落雨|雨天|大雨|暴雨|小雨|阵雨|毛毛雨/.test(t)) {
      return { intent: neg ? 'SET_WEATHER_CLEAR' : 'SET_WEATHER_RAIN',
               ops: [opSet('weather', neg ? 'clear' : 'rain')] };
    }
    if (/下雪|雪天|大雪|飘雪/.test(t)) {
      return { intent: neg ? 'SET_WEATHER_CLEAR' : 'SET_WEATHER_SNOW',
               ops: [opSet('weather', neg ? 'clear' : 'snow')] };
    }

    // 2) 昼夜/天黑：天黑→夜晚(hour=22)；天亮→白天(hour=8)
    if (/天黑|黑了|天暗|暗了|夜晚|晚上|夜里|睡觉/.test(t)) {
      // 「别天黑」语义怪异 → 视为否定后取白天
      return { intent: neg ? 'SET_DAY' : 'SET_NIGHT',
               ops: [opSet('hour', neg ? 8 : 22)] };
    }
    if (/天亮|亮了|天明|早上|早晨|白天|起床|天晴了/.test(t)) {
      return { intent: neg ? 'SET_NIGHT' : 'SET_DAY',
               ops: [opSet('hour', neg ? 22 : 8)] };
    }

    // 3) 用电：停电/断电(off) · 开灯/来电(on)。否定翻转极性。
    if (/停电|断电|没电|关灯|关电|把灯关|熄灯|灯关掉/.test(t)) {
      if (neg) return { intent: 'POWER_KEEP', ops: [] }; // 否定不改动供电状态（安全）
      var offWant = false;
      return { intent: offWant ? 'POWER_ON' : 'POWER_OFF',
               ops: [opSet('power', offWant)] };
    }
    if (/开灯|来电|通电|开电|亮灯|把灯开|灯打开|开下灯|打开灯/.test(t)) {
      if (neg) return { intent: 'POWER_KEEP', ops: [] };
      var onWant = true;
      return { intent: onWant ? 'POWER_ON' : 'POWER_OFF',
               ops: [opSet('power', onWant)] };
    }

    // 4) 移动：去/到 + 地点。否定「别去X」→ 意图失效（不明确）
    var lead = /^(?:我要|我想|我要|请帮我|请|帮我|帮|给我|我|咱们|我们|带我)+/;
    var tt = t.replace(lead, '');
    var mv = /^(?:去到|前往|走去|过去|去|到|回到|回)(.*)$/;
    var m = tt.match(mv);
    if (m) {
      var rest = m[1];
      if (neg) return { intent: 'MOVE_CANCELLED', ops: [] }; // 「别去公园」→ 不做
      // 最长地点键「包含匹配」，兼容「到公园去」「去公园玩吧」等词序/尾缀
      var keys = Object.keys(PLACES).sort(function (a, b) { return b.length - a.length; });
      var place = null;
      for (var pi = 0; pi < keys.length; pi++) {
        if (rest.indexOf(keys[pi]) >= 0) { place = PLACES[keys[pi]]; break; }
      }
      if (place) return { intent: 'MOVE', ops: [opSet('place', place)] };
      // 目的地不在词典（含「月球」等）→ 仍产出 op，让 rules 层以 not_in_enum 拒绝（世界不变）
      var dest = rest.replace(/(玩玩|玩|走走|看看|转转|一下|待着|待|吧|啦|咯|去)+$/, '');
      if (!dest) dest = rest;
      return { intent: 'MOVE_UNKNOWN_PLACE', ops: [opSet('place', dest)] };
    }

    return null; // 完全无法理解
  }

  function opSet(path, value) { return { op: 'set', path: path, value: value }; }

  // ---- 入口：整句 → {ok, intent, ops, reason} ----
  function parseIntent(text) {
    if (typeof text !== 'string' || !text.trim()) {
      return { ok: false, intent: 'EMPTY', ops: [], reason: 'empty_input' };
    }
    var clauses = text.split(SPLIT);
    var ops = [], intents = [];

    for (var i = 0; i < clauses.length; i++) {
      var seg = clauses[i];
      if (!seg || !seg.trim()) continue;
      var r = parseClause(seg);
      if (!r) {
        // 单分句无法理解：若整句只有这一句→NOT_UNDERSTOOD；多句则跳过该句继续
        if (clauses.length === 1) {
          return { ok: false, intent: 'NOT_UNDERSTOOD', ops: [], reason: 'no_intent', echo: text };
        }
        continue;
      }
      if (r.ops && r.ops.length) {
        for (var j = 0; j < r.ops.length; j++) ops.push(r.ops[j]);
      }
      intents.push(r.intent);
    }

    if (ops.length === 0) {
      // 全是查询或空 → 合法但无副作用
      var it = intents.length ? intents[0] : 'NOOP';
      return { ok: true, intent: it, ops: [], reason: 'no_side_effect' };
    }

    // 同一 path 多次写入 → 矛盾（整句撤回，世界不变）。这覆盖「停电然后开灯」。
    var seen = {};
    for (var k = 0; k < ops.length; k++) {
      var p = ops[k].path;
      if (seen[p]) {
        return { ok: false, intent: 'CONTRADICTION', ops: [], reason: 'conflicting_ops:' + p, echo: text };
      }
      seen[p] = true;
    }

    return { ok: true, intent: intents[0], ops: ops, reason: 'parsed' };
  }

  root.parseIntent = parseIntent;
  // 暴露内部件便于测试/复用
  root.parseIntentInternals = { normalize: normalize, negated: negated, PLACES: PLACES };
})(typeof window !== 'undefined' ? window : global);
