#!/data/data/com.termux/files/usr/bin/bash
# 单条文本注入：文本(base64 传入) → parseIntent → 裁决 → 事务 → 反应 → 胶囊舞台广播
# 用法: inject_one.sh <base64(utf8 文本)>
set -e
B64="$1"; OUT=$HOME/world_bus/last_inject.json; mkdir -p $HOME/world_bus
C=$(cd $(dirname $0) && pwd)
echo "$B64" | base64 -d > $HOME/world_bus/_t.txt
TEXT=$(cat $HOME/world_bus/_t.txt)
node -e "
var WB=require('$C/world_bridge.js');
var r=WB.say(process.argv[1]);
require('fs').writeFileSync('$OUT',JSON.stringify(r,null,1));
console.log(JSON.stringify({text:r.text,intent:r.intent,ok:r.ok,reason:r.reason,changes:r.changes,mood:r.plan&&r.plan.mood,bubble:r.plan&&r.plan.bubble,fx:r.scene&&r.scene.fx,light:r.scene&&r.scene.light,presented:r.presented},null,1));
" "$TEXT"
# 显式广播（Android 8.0+ 只认 -n），结果回写总线供页面/日志消费
ACT=com.lx04.capsule/.StageReceiver
RCV=$(adb -s 192.168.43.103:5555 shell "cmd package query-receivers -c android.intent.action.BOOT_COMPLETED 2>/dev/null | grep -o 'com.lx04.capsule/[A-Za-z0-9_.]*' | head -1" | tr -d '\r')
B64O=$(base64 $OUT | tr -d '\n')
adb -s 192.168.43.103:5555 shell "am broadcast -n $ACT --es intent WORLD_INJECT --es text_b64 '$B64' --es result_b64 '$B64O' </dev/null" 2>&1 | head -5 || echo "[BCAST_FAIL] StageReceiver 未编入？"
echo END
