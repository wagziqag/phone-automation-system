#!/system/bin/sh
# omni_gw_keep_v3.sh —— 网关看门狗快速自愈版
# v2 根因：curl -m6 + sleep 60 + 失败再 sleep(fails*10 封 60) → 最坏 126s 才拉回
# v3：6s 巡检 / curl -m2 / 立即 spawn(前再探一次防双开) / 短退避 3-6-12 封顶 15
# 保留：pidfile kill -0 判活、陈旧 pidfile 接管、日志、无 pkill、无 boot 层
export HOME=/data/data/com.termux/files/home
export PREFIX=/data/data/com.termux/files/usr
export PATH=$PREFIX/bin:/system/bin
PIDF=$HOME/.omni_gw_keep_v3.pid
LOG=$HOME/omni_gateway.log
OUT=$HOME/omni_gw_keep.out
G=$HOME/omni_fallback_gateway.py
INTERVAL=6
stamp(){ date '+%F %T'; }
log(){ echo "$(stamp) $*" >> "$LOG"; echo "$(stamp) $*" >> "$OUT"; }
alive(){ curl -s -m 2 http://127.0.0.1:18901/health >/dev/null 2>&1; }

if [ -f "$PIDF" ]; then
  old=$(cat "$PIDF" 2>/dev/null)
  if [ -n "$old" ] && kill -0 "$old" 2>/dev/null; then
    log "KEEP v3 already running pid=$old, exit"; exit 0
  fi
  log "KEEP v3 stale pidfile pid=${old:-empty}, takeover"
fi
echo $$ > "$PIDF"
trap 'rm -f "$PIDF" 2>/dev/null; log "KEEP v3 exit pid=$$"' EXIT
log "KEEP v3 start pid=$$ interval=${INTERVAL}s"

fails=0
while true; do
  if alive; then
    fails=0
  else
    # 双检：避免与 start-gateways.sh 的 spawn 竞态造成 Address already in use
    sleep 1
    if alive; then
      log "KEEP v3 race avoided (gateway appeared during 1s recheck)"
    else
      fails=$((fails+1))
      log "KEEP v3 health fail #$fails -> restart gateway"
      cd "$HOME" || exit 1
      setsid nohup python3 "$G" >> "$HOME/omni_gateway.out" 2>&1 < /dev/null &
      log "KEEP v3 spawned pid=$!"
      back=$((fails*3)); [ "$back" -gt 15 ] && back=15
      sleep "$back"
    fi
  fi
  sleep "$INTERVAL"
done
