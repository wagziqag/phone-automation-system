var p=require('path'), fs=require('fs');
var root=typeof window!=='undefined'?window:global;
/* 本地与真机同一份判定：句子 → 期望(selftest_matrix.txt)；带参数则逐句执行 */
['parse_intent.js','world_core.js','world_bridge.js'].forEach(function(f){ require(p.join(__dirname,'..',f)); });
var WB=root.WorldBridge, WC=root.WorldCore;
function show(r){r=r||{};return 'ok='+r.ok+' intent='+r.intent+' reason='+(r.reason||'')+' changes='+JSON.stringify(r.changes||[])+' undo='+(r.world_unchanged===true?1:0)+' fx='+((r.scene||{}).fx||'-')+' light='+((r.scene||{}).light);}
var args=process.argv.slice(2);
if(args.length){ args.forEach(function(t){ if(WC.reset)WC.reset(); console.log('IN | '+t+' | '+show(WB.say(t))); }); process.exit(0); }
var cases=fs.readFileSync(p.join(__dirname,'selftest_matrix.txt'),'utf8').split(/\r?\n/).filter(function(l){return l&&l.charAt(0)!=='#';}).map(function(l){var a=l.split('\t');var v=a[2]==='-'?null:(a[2]==='true'?true:(a[2]==='false'?false:(isNaN(a[2])?a[2]:+a[2])));return [a[0],a[1]||null,v];});
var pass=0,fail=0;
cases.forEach(function(c){ if(WC.reset)WC.reset(); var r=WB.say(c[0]); var st=WC.getState(), good=true;
  if(!c[1]){ if(!((r.world_unchanged===true||r.ok===false) && (!r.changes||!r.changes.length))) good=false; } else if(st[c[1]]!==c[2]) good=false;
  if(good){pass++;console.log('PASS | '+c[0]+' | '+show(r));}else{fail++;console.log('FAIL | want '+JSON.stringify(c)+' | '+show(r));} });
if(WC.reset)WC.reset();
['下雨了','去公园','停电','开灯'].forEach(function(t){var r=WB.say(t);var s=WC.getState();console.log('SEQ | '+t+' | '+show(r)+' | state='+JSON.stringify({w:s.weather,p:s.place,pw:s.power,h:s.hour}));});
console.log('RESULT pass='+pass+' fail='+fail); process.exit(fail>0?1:0);
