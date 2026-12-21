set -u; echo BEGIN
H=$HOME
W=$(find $H -type d -name world -path "*phone-automation*" 2>/dev/null | head -1); echo "W=$W"
# 去重：同内容不再重复推送/注入
MD5=$(find $W -type f -exec md5sum {} \; 2>/dev/null | md5sum)
mkdir -p $H/lx04_real
echo "RUN_SEQ=$(cat $H/lx04_real/runseq 2>/dev/null; printf x) x" >/dev/null
PREV=$(cat $H/lx04_real/last_md5 2>/dev/null); echo "$MD5" > $H/lx04_real/last_md5
ENG=$(command -v node || command -v nodejs || command -v qjs || echo none); echo "MI9_ENGINE=$ENG"
if [ -n "$W" ] && [ "$ENG" != none ] && [ "$PREV" != "$MD5" ]; then
  (cd $W && timeout 60 $ENG deploy/lx04_verify.js > $H/lx04_real/suite.txt 2>&1); echo "SUITE_RC=$?"
fi
grep -E "RESULT|^FAIL" $H/lx04_real/suite.txt 2>/dev/null | head -20
echo "--- ADB ---"
timeout 20 adb connect 192.168.43.103:5555 </dev/null 2>&1 | tail -1
timeout 20 adb devices </dev/null | tail -n +2
MODULE_DIR=/data/data/com.lx04.capsule/files/www
if [ -n "$W" ] && timeout 5 adb shell true </dev/null 2>/dev/null; then
  timeout 60 adb push $W $MODULE_DIR/ </dev/null 2>&1 | tail -2
  INJ=$MODULE_DIR/world/deploy_inject.sh
  [ -f "$INJ" ] || INJ=$MODULE_DIR/world/inject_one.sh
  for T in 下雨了 天黑了 去公园 停电 开灯 我要去月球 停电然后开灯 别开灯 现在天气怎么样; do
    echo "=== INJECT: $T"
    timeout 25 sh $INJ "$T" 2>&1 | tail -8
    sleep 2
    timeout 10 adb shell cat $MODULE_DIR/../world_bus/last_inject.json 2>/dev/null | head -c 800; echo
    timeout 10 adb shell cat $MODULE_DIR/../world_last.json 2>/dev/null | head -c 800; echo
  done
  echo "--- RESOLVE ---"
  timeout 15 adb shell cmd package resolve-activity -n com.lx04.capsule/.StageReceiver 2>&1 | head -5
  echo "--- LOGCAT ---"
  timeout 8 adb logcat -d -s CapsuleStage STAGE WorldBridge WORLD </dev/null 2>&1 | tail -40
  TS=$(date +%s); timeout 20 adb exec-out screencap -p > $H/lx04_real/after_$TS.png </dev/null 2>&1; echo "SHOT=$(ls -l $H/lx04_real/after_$TS.png 2>/dev/null)"
fi
echo END_ALL
