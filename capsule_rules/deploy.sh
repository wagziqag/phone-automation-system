#!/bin/sh
# deploy.sh —— 在 MI9 ZeroTermux 的 $HOME 落盘讯飞增量规则层
# 走 api.github.com contents API 匿名 GET（公开仓库，不内嵌 PAT、不经 Gitee 队列传密钥）
# 纪律：不动 4.py/APK/boot，不重启任何服务，不改现有组件；必回读（git blob sha 校验）才报成功
# 用法: cd $HOME && sh deploy_rules.sh
set -e
R=https://api.github.com/repos/wagziqag/phone-automation-system/contents/capsule_rules
cd "$HOME"

pull() {
  python3 -c '
import sys, urllib.request as u, json, base64, hashlib, time
url, name = sys.argv[1], sys.argv[2]
# GitHub contents API 匿名 GET 会命中 CDN 缓存：必须 no-cache + 时间戳破缓存，否则 sha 回读"OK"但拉的是旧版
url = url + ("&" if "?" in url else "?") + "t=" + str(int(time.time()))
r = u.Request(url, headers={"User-Agent": "lx04-rules", "Cache-Control": "no-cache"})
d = json.load(u.urlopen(r, timeout=30))
b = base64.b64decode(d["content"])
open(name, "wb").write(b)
local = hashlib.sha1(b"blob " + str(len(b)).encode() + b"\0" + b).hexdigest()
print("[PULL]", name, "remote=" + d["sha"][:8], "local=" + local[:8], "READBACK=" + ("OK" if local == d["sha"] else "MISMATCH"))
if local != d["sha"]: sys.exit(3)
' "$R/$1" "$1"
}

for f in xfyun_incremental_rules.json capsule_rules.py capsule_rules_bridge.py; do pull "$f"; done

echo "[SELFTEST]"
python3 capsule_rules.py --selftest
python3 capsule_rules_bridge.py --selftest
echo "[STATUS]"
python3 capsule_rules_bridge.py --status
echo "[SHADOW_PASS]"
if [ -d "$HOME/spool/receipts" ]; then python3 capsule_rules_bridge.py --spool; else echo "[SKIP] spool/receipts 不存在，影子跑待回执到达"; fi

echo "[AUDIT]"
echo "{\"ts\":$(date +%s),\"op\":\"rules_deploy\",\"result\":\"ok\",\"cfg_hash\":\"$(python3 capsule_rules_bridge.py --status | python3 -c 'import sys,json;print(json.load(sys.stdin)["rules_cfg_hash"])')\"}" >> "$HOME/rules_deploy_audit.jsonl"
echo "[END] rules deployed, no service restarted"
