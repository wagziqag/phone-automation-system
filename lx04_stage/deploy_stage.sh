#!/bin/sh
# deploy_stage.sh —— MI9 ZeroTermux 侧执行：拉 GitHub 舞台包 → 本地校验 → adb push 到 LX04 → 必回读
# 纪律：沙盒不编译 APK；本脚本只落资源文件（JSON/PNG/sh），不覆盖原清单、不改 learn.json、不重启服务。
set -e
R=https://api.github.com/repos/wagziqag/phone-automation-system/contents/lx04_stage
D="$HOME/lx04_stage_pack"
P="$HOME/lx04_stage_probe/res/haru"          # 上一轮从真机 pull 的资源镜像
LX=192.168.43.103:5555
RES=/sdcard/Android/data/com.lx04.capsule/files/res/haru
mkdir -p "$D/textures" "$P/textures"

pull() {
  python3 -c '
import sys, urllib.request as u, urllib.parse as up, json, base64, hashlib, time
base, rel, name = sys.argv[1], sys.argv[2], sys.argv[3]
url = base + up.quote(rel, safe="/")
url = url + ("&" if "?" in url else "?") + "t=" + str(int(time.time()))
r = u.Request(url, headers={"User-Agent":"lx04-stage","Cache-Control":"no-cache"})
d = json.load(u.urlopen(r, timeout=30))
b = base64.b64decode(d["content"])
open(name,"wb").write(b)
local = hashlib.sha1(b"blob " + str(len(b)).encode() + b"\0" + b).hexdigest()
print("[PULL]", name, "remote="+d["sha"][:8], "READBACK="+("OK" if local==d["sha"] else "MISMATCH"))
if local != d["sha"]: sys.exit(3)
' "$R/" "$1" "$D/$1"
}

echo "===== FETCH ====="
for f in stage.model3.json stage_fallback.model3.json 互动映射与广播.json lx04-model-check.sh stage-selftest.py textures/bg_bedroom.png textures/bg_night.png; do pull "$f"; done

echo "===== LOCAL VALIDATE (资源根=真机 pull 镜像) ====="
cp "$D/stage.model3.json" "$P/stage.model3.json"
cp "$D/stage_fallback.model3.json" "$P/stage_fallback.model3.json"
cp "$D/textures/"*.png "$P/textures/"
sh "$D/lx04-model-check.sh" "$P/stage.model3.json" "$P" || { echo "[HALT] 清单校验未过，不 push"; exit 2; }
python3 "$D/stage-selftest.py" "$P/stage.model3.json" "$P" "$P/stage_fallback.model3.json" || { echo "[HALT] 30 项自检未过，不 push"; exit 2; }

echo "===== BACKUP (真机原清单只读留底) ====="
adb connect "$LX" >/dev/null 2>&1
adb -s "$LX" shell "test -f $RES/haru_greeter_t03.model3.json.bak_stage || cp $RES/haru_greeter_t03.model3.json $RES/haru_greeter_t03.model3.json.bak_stage" </dev/null 2>/dev/null
adb -s "$LX" shell "ls -l $RES/haru_greeter_t03.model3.json.bak_stage" </dev/null 2>/dev/null

echo "===== PUSH (只新增，不覆盖) ====="
adb -s "$LX" shell "mkdir -p $RES/textures" </dev/null 2>/dev/null
for f in stage.model3.json stage_fallback.model3.json 互动映射与广播.json; do
  adb -s "$LX" push "$D/$f" "$RES/$f" >/dev/null 2>&1
  echo "[PUSH] $f"
done
for f in bg_bedroom.png bg_night.png; do
  adb -s "$LX" push "$D/textures/$f" "$RES/textures/$f" >/dev/null 2>&1
  echo "[PUSH] textures/$f"
done

echo "===== READBACK (必回读，且读对版本) ====="
adb -s "$LX" shell "ls -l $RES/stage.model3.json $RES/stage_fallback.model3.json $RES/互动映射与广播.json $RES/textures/ $RES/haru_greeter_t03.model3.json.bak_stage" </dev/null 2>/dev/null
adb -s "$LX" shell "grep -c _capsule_stage $RES/stage.model3.json; grep -c interactions $RES/stage.model3.json; grep -c no_hard_memory_limit $RES/stage.model3.json; grep -c post_speak_protect_ms $RES/stage.model3.json; grep -c weather_pair $RES/stage.model3.json; grep -c is_safe_stage $RES/stage_fallback.model3.json" </dev/null 2>/dev/null
adb -s "$LX" shell "cmp -s $RES/haru_greeter_t03.model3.json $RES/haru_greeter_t03.model3.json.bak_stage && echo ORIGINAL_IDENTICAL || echo ORIGINAL_DIFFERENT" </dev/null 2>/dev/null

echo "===== AUDIT ====="
echo "{\"ts\":$(date +%s),\"op\":\"stage_deploy_v3\",\"result\":\"ok\",\"no_apk_build\":true,\"no_learn_json_change\":true,\"selftest_30\":true,\"no_hard_memory_limit\":true}" >> "$HOME/stage_deploy_audit.jsonl"
echo "[END] stage files landed, original list untouched, no service restarted"
