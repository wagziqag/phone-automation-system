/* parse_selftest.js —— parseIntent × world 端到端自测（离线，无 DOM）
 * 运行： node parse_selftest.js
 */
require('./parse_intent.js');
require('./world_core.js');

var pass = 0, fail = 0, log = [];
function eq(got, want, msg) {
  var ok = JSON.stringify(got) === JSON.stringify(want);
  if (ok) { pass++; log.push('  PASS  ' + msg); }
  else { fail++; log.push('  FAIL  ' + msg + '\n         got =' + JSON.stringify(got) + '\n         want=' + JSON.stringify(want)); }
}
function truthy(v, msg){ if (v) { pass++; log.push('  PASS  '+msg);} else { fail++; log.push('  FAIL  '+msg+' (got '+v+')');} }

// 每例前重置世界，保证互相独立
function fresh(){ global.WorldCore.reset(); }

/* ---------- 1. 五类·正向 ---------- */
fresh();
eq(global.parseIntent('下雨了').ops, [{op:'set',path:'weather',value:'rain'}], '[下雨] 解析出 weather=rain');
eq(global.WorldCore.say('下雨了').diff.changes, [{path:'weather',from:'clear',to:'rain'}], '[下雨] 事务落地 clear→rain');
eq(global.WorldCore.getState().weather, 'rain', '[下雨] 世界态 weather=rain');

fresh();
eq(global.parseIntent('天黑了').ops, [{op:'set',path:'hour',value:22}], '[天黑] 解析出 hour=22');
truthy(global.WorldCore.say('天黑了').ok, '[天黑] 事务成功');

fresh();
eq(global.parseIntent('去公园').ops, [{op:'set',path:'place',value:'park'}], '[去公园] place=park');
eq(global.WorldCore.say('去公园玩吧').diff.changes, [{path:'place',from:'bedroom',to:'park'}], '[去公园] 尾缀噪声被剥离并落地');

fresh();
eq(global.parseIntent('停电').ops, [{op:'set',path:'power',value:false}], '[停电] power=false');
eq(global.WorldCore.say('停电').diff.changes, [{path:'power',from:true,to:false}], '[停电] 事务 true→false');

fresh();
global.WorldCore.propose([{op:'set',path:'power',value:false}],'user'); // 先停电
var rOn = global.WorldCore.say('开灯');
eq(rOn.diff.changes, [{path:'power',from:false,to:true}], '[开灯] 停电后开灯 false→true');
eq(global.WorldCore.getState().power, true, '[开灯] 世界态 power=true');

/* ---------- 2. 五类·同义/近义说法 ---------- */
fresh(); eq(global.parseIntent('要下大雨了').ops[0].value, 'rain', '[同义] 要下大雨了→rain');
fresh(); eq(global.parseIntent('今天晚上').ops[0].value, 22, '[同义] 今天晚上→night');
fresh(); eq(global.parseIntent('到公园去').ops[0].value, 'park', '[同义] 到公园去→park');
fresh(); eq(global.parseIntent('断电').ops[0].value, false, '[同义] 断电→off');
fresh(); eq(global.parseIntent('把灯打开').ops[0].value, true, '[同义] 把灯打开→on');
fresh(); eq(global.parseIntent('出太阳了').ops[0].value, 'clear', '[同义] 出太阳了→clear');

/* ---------- 3. 否定翻转 ---------- */
fresh(); eq(global.parseIntent('别开灯').ops[0].value, false, '[否定] 别开灯→power=false');
fresh(); eq(global.parseIntent('不要下雨').ops[0].value, 'clear', '[否定] 不要下雨→clear');
fresh(); var rDbl = global.parseIntent('不是不停电'); // 双否定=肯定→停电
eq(rDbl.ops[0].value, false, '[双否定] 不是不停电→仍为停电(off)');
fresh(); eq(global.parseIntent('别去公园').ops.length, 0, '[否定·移动] 别去公园→无 op');

/* ---------- 4. 矛盾 → 整句撤回（世界不变）---------- */
fresh();
var rC = global.WorldCore.say('停电然后开灯');
eq(rC.ok, false, '[矛盾] 停电然后开灯 → 不落地');
eq(rC.reason, 'conflicting_ops:power', '[矛盾] reason=conflicting_ops:power');
eq(global.WorldCore.getState().power, true, '[矛盾] 世界态 power 保持 true（原样）');

/* ---------- 5. 越界地点 → 理解成功但裁决拒绝（世界不变）---------- */
fresh();
eq(global.parseIntent('去月球').ops, [{op:'set',path:'place',value:'月球'}], '[越界] 去月球→op 产出(交由裁决)');
var rMoon = global.WorldCore.say('去月球');
eq(rMoon.ok, false, '[越界] 裁决拒绝');
eq(rMoon.reason, 'not_in_enum', '[越界] reason=not_in_enum');
eq(global.WorldCore.getState().place, 'bedroom', '[越界] 世界态 place 不变');

/* ---------- 6. 查询 → 无副作用 ---------- */
fresh();
var rQ = global.WorldCore.say('现在天气怎么样');
eq(rQ.ok, true, '[查询] 合法');
eq(rQ.ops === undefined && rQ.diff === null, true, '[查询] 无 ops 级改动 / diff=null');
eq(global.WorldCore.getState().weather, 'clear', '[查询] 世界态不变');

/* ---------- 7. 完全无法理解 ---------- */
fresh();
var rU = global.WorldCore.say('asdkf 你好啊xyz');
eq(rU.ok, false, '[无法理解] ok=false');
eq(rU.reason, 'no_intent', '[无法理解] reason=no_intent');

/* ---------- 8. 确定性：同输入两次同输出 ---------- */
eq(JSON.stringify(global.parseIntent('下雨了')), JSON.stringify(global.parseIntent('下雨了')), '[确定性] 同输入同输出');

/* ---------- 9. 多分句合法序列 ---------- */
fresh();
var rSeq = global.WorldCore.say('天黑了，然后下雨');
truthy(rSeq.ok, '[序列] 天黑+下雨 均落地');
eq(global.WorldCore.getState().hour, 22, '[序列] hour=22');
eq(global.WorldCore.getState().weather, 'rain', '[序列] weather=rain');

/* ---------- 汇总 ---------- */
console.log(log.join('\n'));
console.log('\n[SUM] pass=%d fail=%d total=%d', pass, fail, pass+fail);
process.exit(fail ? 1 : 0);
