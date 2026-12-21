/* 在「真机 JS 引擎」里跑：五类句式端到端 + 否定/撤回/查询/越界；并打印最终世界态。
 * 用法: node lx04_verify.js [句子 ...]  （不带句子则跑内置套件） */
var path=require('path'); ['parse_intent.js','world_core.js','world_bridge.js'].forEach(function(f){require(path.join(__dirname,f));});
var WB=require('./world_bridge.js'), WC=global.WorldCore||require('./world_core.js');
var cases=[
 ['下雨了','weather','rain'],['天黑了','hour',22],['去公园','place','park'],['停电','power',false],['开灯','power',true],
 ['外面下雨呢','weather','rain'],['把灯关了','power',false],['我要去月球','place','moon'],['停电然后开灯','power',true],
 ['别开灯','power',true],['现在天气怎么样',null,null],['今天天气不错啊，随便聊聊',null,null]
];
var pass=0,fail=0;
function show(r){return 'intent='+r.intent+' ok='+r.ok+(r.reason?' reason='+r.reason:'')+' changes='+JSON.stringify(r.changes)+' mood='+(r.plan&&r.plan.mood)+' bubble='+(r.plan&&r.plan.bubble)+' scene='+(r.scene&&(r.scene.fx+'/'+(r.scene.light<1?'dark':'light')));}
cases.forEach(function(c){
  WC.reset();
  var r=WB.say(c[0]);
  var st=WC.getState(), good=true;
  if(c[1]){ if(st[c[1]]!==c[2]) good=false; }
  else { if(r.ok && r.changes && r.changes.length) good=false; }
  if(good){pass++;console.log('PASS | '+c[0]+' | '+show(r));}else{fail++;console.log('FAIL | want '+c[1]+'='+c[2]+' | '+show(r));}
});
// 组合序列：下雨→去公园→停电（舞台外可停电）→开灯
WC.reset();
['下雨了','去公园','停电','开灯'].forEach(function(t){var r=WB.say(t);console.log('SEQ | '+t+' | '+show(r)+' | state='+JSON.stringify({w:WC.getState().weather,p:WC.getState().place,pw:WC.getState().power,h:WC.getState().hour}));});
console.log('RESULT pass='+pass+' fail='+fail);
process.exit(fail>0?1:0);
