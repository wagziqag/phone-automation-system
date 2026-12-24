#!/data/data/com.termux/files/usr/bin/bash
# build_float_haru.sh  [设计态骨架 / 不执行 / 在 MI9 侧跑 / 沙盒不编译]
# Termux:Float 源码级重构的 构建 -> 回读 -> A1灰度 -> 回滚 骨架。
# 与 capsule/build_vosk.sh 同构；v18 教训：versionCode 不递增一律不装机。
# GPLv3：改 com.termux.window 源码即衍生作品，LICENSE 与源码必须随包可得。

set -u
T=$(date +%s)
HOME_DIR=/data/data/com.termux/files/home
SRC="$HOME_DIR/float_haru_src"
OUT="$HOME_DIR/float_haru_build"
OLD_APK="$HOME_DIR/backup/com.termux.window.apk"
BAK="$HOME_DIR/backup/com.termux.window.apk.bak_FLOAT_$T"
NEW_APK="$OUT/termux-float-haru.apk"
KEYSTORE="$HOME_DIR/signing/lx04.keystore"

echo "FLOAT_HARU_BUILD_BEGIN ts=$T"

# ---- 0 只读预检（任一不满足即停，不改任何东西） ----
echo "[0] PRECHECK"
# TODO S1 探针产出后填实：已安装 versionCode / 证书 SHA-256 / 签名兼容 / 权限
INSTALLED_VC=0
OLD_CERT=""
echo "installed_vc=$INSTALLED_VC old_cert=$OLD_CERT"

# ---- 1 备份（红线：原包备份） ----
mkdir -p "$HOME_DIR/backup" "$OUT"
if [ -f "$OLD_APK" ]; then cp -a "$OLD_APK" "$BAK"; echo "BACKUP $BAK"; fi

# ---- 2 源码获取（GitHub Contents API base64；禁 raw.githubusercontent.com） ----
echo "[2] FETCH_SRC via Contents API (base64 decode, no raw domain)"
# pull() { curl -fsSL -H "Authorization: Bearer $GITHUB_TOKEN" "$R/$1" -o _p.json \
#   && python3 -c "import json,base64;open('$2','wb').write(base64.b64decode(json.load(open('_p.json'))['content']))"; }

# ---- 3 编译链（依赖 jar 显式 classpath，重演 build8.sh 缺 org.vosk 即失败） ----
echo "[3] BUILD aapt2 -> javac -> d8 -> zipalign -> apksigner"
# aapt2 compile ... ; aapt2 link ...
# javac -classpath "$ANDROID_JAR:$DEPS_JAR" -d "$OUT/classes" $(find "$SRC" -name '*.java')
# d8 --lib "$ANDROID_JAR" --output "$OUT" "$OUT/classes"/*.class
# zipalign -p 4 "$OUT/unsigned.apk" "$OUT/aligned.apk"
# apksigner sign --ks "$KEYSTORE" --out "$NEW_APK" "$OUT/aligned.apk"

# ---- 4 装前回读五件（v18 正是卡在 versionCode=40 == installed） ----
echo "[4] READBACK"
NEW_VC=0
NEW_CERT=""
CLASS_OK=0
PERM_OK=0
SIG_SAME=0
[ -f "$NEW_APK" ] && NEW_VC=$(aapt dump badging "$NEW_APK" 2>/dev/null | sed -n "s/.*versionCode='\([0-9]*\)'.*/\1/p" | head -1)
# NEW_CERT=$(apksigner verify --print-certs "$NEW_APK" | ...)
# CLASS_OK: dexdump/unzip -l grep -c HaruStageView
# PERM_OK: aapt dump permissions | grep SYSTEM_ALERT_WINDOW
[ "$NEW_CERT" = "$OLD_CERT" ] && SIG_SAME=1
echo "vc=$NEW_VC installed=$INSTALLED_VC sig_same=$SIG_SAME class=$CLASS_OK perm=$PERM_OK"
if [ "$NEW_VC" -le "$INSTALLED_VC" ] || [ "$SIG_SAME" != "1" ] || [ "$CLASS_OK" = "0" ] || [ "$PERM_OK" = "0" ]; then
  echo "FLOAT_HARU_BUILD_BLOCKED by A1 gray (signature+versionCode+class+perm)"
  echo "FLOAT_HARU_BUILD_END"
  exit 2
fi

# ---- 5 A1 灰度装包（需人审点头后才解注释） ----
# adb -s 192.168.43.103:5555 install -r "$NEW_APK"
# adb -s 192.168.43.103:5555 shell "dumpsys package com.termux.window | grep -E 'versionCode|signatures'"
# 影子跑四档：只装不启 / 只启 W3 NOT_TOUCHABLE / W2 scale=0.5 静态帧 / 全量只上报不动作

# ---- 6 一键回滚（五级） ----
rollback() {
  echo "ROLLBACK_BEGIN"
  # 1 属性还原
  [ -f "$HOME_DIR/.termux/termux.float.properties.bak_FLOAT_"* ] && \
    cp -a "$HOME_DIR/.termux/termux.float.properties.bak_FLOAT_"* "$HOME_DIR/.termux/termux.float.properties"
  # 2/3 停舞台窗口与 W2（由通知/隐藏舞台入口触发，不杀终端会话）
  # 4 还原原包
  [ -f "$BAK" ] && adb -s 192.168.43.103:5555 install -r "$BAK"
  # 5 schema_ver 兼容分支降级
  echo "ROLLBACK_END"
}
# trap rollback ERR

echo "FLOAT_HARU_BUILD_END (design skeleton; no command executed)"
