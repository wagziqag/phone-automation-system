#!/data/data/com.termux/files/usr/bin/bash
# deploy.sh —— 在 MI9 (ZeroTermux) 用户态执行；不写 boot 层、不动 ~/.termux/boot、不动 Magisk service.d、不改分区
# 阶段：A 补全 kotlinc  B 改 capsule 去幽灵端口  C 重编译  D 产物/签名校验
# 安装到 LX04 由后续单独命令执行（需签名一致 + 必回读 + 一键回滚）
set -u
H=$HOME
P=$PREFIX
LOG=$H/capsule_portclean.log
exec >"$LOG" 2>&1
echo "[0] START $(date -u +%FT%TZ)  boot_layer=UNTOUCHED  prefix=$P"

# ============ A. 补全 kotlinc（绕开 dpkg 前端锁，纯解包） ============
echo "[A] KOTLINC"
cd "$H/kotlinc_dl" || { echo "[A] NO_DIR"; exit 1; }
for i in $(seq 1 25); do grep -q '^DL_RC=' dl.log 2>/dev/null && break; sleep 2; done
echo "[A] dl.log:"; tail -3 dl.log 2>/dev/null
DEB=$(ls kotlin_*.deb 2>/dev/null | head -1)
echo "[A] DEB=$DEB size=$(stat -c%s "$DEB" 2>/dev/null || echo 0)"
if [ -n "$DEB" ]; then
  rm -rf "$H/kotlinc_dl/root"; mkdir -p "$H/kotlinc_dl/root"
  dpkg-deb -x "$DEB" "$H/kotlinc_dl/root" && echo "[A] EXTRACT_OK"
  SRC="$H/kotlinc_dl/root/data/data/com.termux/files/usr"
  if [ -d "$SRC/opt/kotlin" ]; then
    cp -a "$SRC/opt/kotlin" "$P/opt/" 2>/dev/null || { mkdir -p "$P/opt"; cp -a "$SRC/opt/kotlin" "$P/opt/"; }
    for f in "$SRC"/bin/*; do [ -e "$f" ] || continue; b=$(basename "$f"); ln -sf "$P/opt/kotlin/bin/$b" "$P/bin/$b" 2>/dev/null; done
    echo "[A] LINKED $(ls "$P/opt/kotlin/bin" 2>/dev/null | tr '\n' ' ')"
  else echo "[A] NO_OPT_KOTLIN"; fi
fi
echo "[A] kotlinc=$($P/bin/kotlinc -version 2>&1 | head -1)"
echo "[A] command -v: $(command -v kotlinc || echo NO)"

# ============ B. 改 capsule（幽灵端口清理，可回滚） ============
echo "[B] CAPSULE_PATCH"
TS=$(date +%s)
BK="$H/capsule_backup_portclean_$TS.tgz"
tar czf "$BK" -C "$H/capsule" src AndroidManifest.xml skills 2>/dev/null && echo "[B] BACKUP=$BK size=$(stat -c%s "$BK")"
python3 - "$H/capsule" <<'PY'
import sys, pathlib
root = pathlib.Path(sys.argv[1])
P = root/'src'/'com'/'lx04'/'capsule'
# 真机实测端口表：LX04 18916/18911/18917 活着；MI9 18914/19050/18901 活着
# 幽灵（配置/文档里有、无任何监听）：8083 / 18912 / 18913 / 18900 / 1883 / 18765 / 8000 / 8080
REPL = {
 'MenuEditActivity.java': [
   ('http://192.168.43.103:8083/', 'http://127.0.0.1:18917/health'),
 ],
 'VoiceHudActivity.java': [
   ('new Dev("MI9 算力", "192.168.43.166", 18913)',
    'new Dev("MI9 ASR", "192.168.43.166", 18914)'),
   ('http://192.168.43.166:18912/say?text=',
    'http://127.0.0.1:18917/face?state=speak&text='),
   ('http://192.168.43.166:18913/listen?seg=2&back=1',
    'http://192.168.43.166:18914/last'),
 ],
}
for fn, pairs in REPL.items():
    f = P/fn
    if not f.exists(): print('[B] MISS', fn); continue
    s = f.read_text(encoding='utf-8', errors='replace')
    for old, new in pairs:
        n = s.count(old)
        if n: s = s.replace(old, new)
        print('[B] %s x%d  %s' % (fn, n, old[:55]))
    f.write_text(s, encoding='utf-8')
# versionCode 递增（红线 v2）
m = root/'AndroidManifest.xml'
s = m.read_text(encoding='utf-8', errors='replace')
if 'android:versionCode="17"' in s:
    s = s.replace('android:versionCode="17"', 'android:versionCode="18"', 1)
    m.write_text(s, encoding='utf-8'); print('[B] versionCode 17->18')
else: print('[B] versionCode NOT_17 abort_check')
# 更新 skills 里"唯一权威"端口表为实测表
sk = root/'skills'/'capsule-voice-loop.md'
if sk.exists():
    s = sk.read_text(encoding='utf-8', errors='replace')
    s = s.replace('| ASR+TTS | MI9 voice_srv.py | 18912 `/asr` `/say?text=` `/health` |',
                  '| ASR | MI9 asrd | 18914 `/listen?seg=` `/last`（现网真在跑） |')
    s = s.replace('| 回合编排 | MI9 voice_turn.py | 18913 `/turn?text=` `/last` |',
                  '| 回合编排 | MI9 编排器/网关 | 19050 `/health` · 18901 `/v1/*`（现网真在跑） |')
    s = s.replace('| 思考 | MI9 ofm 网关 | 18900 `/v1/chat/completions` |',
                  '| 思考 | MI9 聚合网关 | 18901 `/v1/chat/completions`（18900 已核销） |')
    s = s.replace('1. 先 `/health` 全量探活：18916、18911、18917、18912、18913、18900。缺哪环补哪环，禁止猜。',
                  '1. 先探活：LX04 18916/18911/18917（`/health` 只有 CtlServer 18917 提供）、MI9 18914/19050/18901。旧 18912/18913/18900/1883/8083 均为幽灵端口，已核销，禁止再当故障点。')
    s = s.replace('4. 出字不执行 → `curl 18913/last` 看 `src`',
                  '4. 出字不执行 → 看 18914 `/last` 与 19050 `/health` 的 `hits`')
    s = s.replace('5. 执行不说话 → 18913 走 `speak()`，失败会退化 `/face?state=speak`；检查 `SAY_FAIL` 行。',
                  '5. 执行不说话 → 走 18917 `/face?state=speak` 或讯飞语记 TTS；检查 `SAY_FAIL` 行。')
    sk.write_text(s, encoding='utf-8'); print('[B] skills table updated')
PY
echo "[B] READBACK ghost_refs:"
grep -rnE '18912|18913|18900|:8083|1883|18765' "$H/capsule/src" "$H/capsule/AndroidManifest.xml" "$H/capsule/skills" 2>/dev/null | head -20
echo "[B] versionCode=$(grep -o 'android:versionCode="[0-9]*"' "$H/capsule/AndroidManifest.xml" | head -1)"

# ============ C. 重编译（build8.sh 原链，javac 路线，不依赖 kotlinc） ============
echo "[C] BUILD"
bash "$H/capsule/build8.sh" > "$H/capsule_build8.log" 2>&1
echo "[C] BUILD_RC=$?"
tail -18 "$H/capsule_build8.log"

# ============ D. 产物与签名校验（必回读） ============
echo "[D] VERIFY"
APK="$H/capsule/build/capsule.apk"
if [ -f "$APK" ]; then
  echo "[D] SIZE=$(stat -c%s "$APK")  SHA256=$(sha256sum "$APK" | cut -c1-16)"
  "$H/android-sdk/build-tools/34.0.0/apksigner" verify --print-certs "$APK" 2>&1 | grep -E 'SHA-256|Signer #' | head -6
  "$P/bin/aapt" dump badging "$APK" 2>/dev/null | head -2
  unzip -l "$APK" 2>/dev/null | grep -E 'classes.dex|resources.arsc' | head -4
  echo "[D] KEYSTORE_USED=$(grep '^KEYSTORE=' "$H/capsule_build8.log" | tail -1)"
else echo "[D] NO_APK"; fi
# 现网 APK 签名对照（只读 pull）
A="adb -s 192.168.43.103:5555"
$A connect 192.168.43.103:5555 >/dev/null 2>&1
CUR="$H/lx04_current_base.apk"
$A pull /data/app/com.lx04.capsule-zUDX47xF54x3OT8uPWJaOQ==/base.apk "$CUR" >/dev/null 2>&1
echo "[D] CUR_APK_SIZE=$(stat -c%s "$CUR" 2>/dev/null || echo 0)"
"$H/android-sdk/build-tools/34.0.0/apksigner" verify --print-certs "$CUR" 2>/dev/null | grep 'SHA-256' | head -3
echo "[D] END"
echo "[9] DONE $(date -u +%FT%TZ)  boot_layer=UNTOUCHED"
