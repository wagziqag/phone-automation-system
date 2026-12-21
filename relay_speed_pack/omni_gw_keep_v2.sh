#!/system/bin/sh
# omni_gw_keep_v2.sh — 聚合网关看门狗 v2（MI9 常驻，60s 探活，失败重启+退避）
#
# 修 v1 的复现性缺陷（2026-12-21 冷启实证）：
#   v1 用目录锁 `mkdir $LOCKD || exit 0` + `trap 'rmdir' EXIT`。
#   ZeroTermux 重启时进程被强杀，trap 不执行 → 锁目录残留 →
#   每次冷启都 `exit 0` 秒退且 omni_gw_keep.out 为 0 字节（静默 FAIL）。
#   16:17 残留锁 → 16:33 冷启 → 7/8 OK、keep FAIL，已复现两次。
# v2 改为 pidfile 判活：kill -0 验活进程，陈旧 pidfile 直接接管并留痕，
#   强杀残留的只是普通文件，下次启动能自愈。
export HOME=/data/data/com.termux/files/home
export PREFIX=/data/data/com.termux/files/usr
export PATH=$PREFIX/bin:/system/bin
PIDF=$HOME/.omni_gw_keep.pid
LOG=$HOME/omni_gateway.log
stamp() { date '+%F %T'; }

if [ -f "$PIDF" ]; then
  old=$(cat "$PIDF" 2>/dev/null)
  if [ -n "$old" ] && kill -0 "$old" 2>/dev/null; then
    echo "$(stamp) KEEP v2 already running pid=$old, exit" >> "$LOG"
    exit 0
  fi
  echo "$(stamp) KEEP v2 stale pidfile pid=${old:-empty}, takeover" >> "$LOG"
fi
echo $$ > "$PIDF"
trap 'rm -f "$PIDF" 2>/dev/null; echo "$(date "+%F %T") KEEP v2 exit pid=$$" >> "$LOG"' EXIT
echo "$(stamp) KEEP v2 start pid=$$" >> "$LOG"

fails=0
while true; do
  if curl -s -m 6 http://127.0.0.1:18901/health >/dev/null 2>&1; then
    fails=0
  else
    fails=$((fails+1))
    echo "$(stamp) KEEP health fail #$fails -> restart gateway" >> "$LOG"
    cd "$HOME" || exit 1
    setsid nohup python3 "$HOME/omni_fallback_gateway.py" >> "$HOME/omni_gateway.out" 2>&1 < /dev/null &
    back=$((fails*10)); [ "$back" -gt 60 ] && back=60
    sleep "$back"
  fi
  sleep 60
done
