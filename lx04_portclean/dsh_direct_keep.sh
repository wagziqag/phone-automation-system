#!/data/data/com.termux/files/usr/bin/bash
# dsh_direct_keep.sh —— tier0-dsh 真模型上游的冷启自启 + 看护
# 对齐 omni_gw_keep_v2.sh 范式：判活 / 陈旧锁清理 / 强杀后自愈
# 不做：不改策略、不动 boot 层、不改 settings.json（forward 已落盘持久化）、不 pkill
set -u
H=/data/data/com.termux/files/home
P=/data/data/com.termux/files/usr
export HOME=$H PREFIX=$P PATH=$P/bin:/system/bin:$PATH
DSHD=$H/dsh-our-free-model
LOCK=$H/.our-free-model/service.lock
OUT=$H/dsh_direct_boot.out
KLOG=$H/dsh_direct_keep.log
PIDF=$H/.dsh_direct_keep.pid
INTERVAL=20

log(){ echo "$(date -u +%FT%TZ) $*" >> "$KLOG"; }
http_alive(){ curl -s -m 3 -o /dev/null http://127.0.0.1:18900/health </dev/null 2>/dev/null; }
proc_alive(){ pgrep -f "node packages/standalone/cli.mjs" >/dev/null 2>&1; }
alive(){ http_alive || proc_alive; }

start_dsh(){
  if [ -f "$LOCK" ] && ! proc_alive; then
    cp "$LOCK" "$H/service.lock.bak_keep_$(date +%s)" 2>/dev/null
    rm -f "$LOCK" && log "[STALE_LOCK_REMOVED] no live standalone, cleared service.lock"
  fi
  setsid nohup sh -c "cd '$DSHD' && node packages/standalone/cli.mjs" </dev/null >>"$OUT" 2>&1 &
  echo $! > "$PIDF"
  log "[SPAWN] pid=$! cmd=node packages/standalone/cli.mjs (port 18900)"
}

if [ -f "$PIDF" ]; then
  OLD=$(cat "$PIDF" 2>/dev/null)
  if [ -n "$OLD" ] && kill -0 "$OLD" 2>/dev/null; then
    log "[STALE_PIDFILE_ALIVE] pid=$OLD takeover (no double spawn)"
  else
    log "[STALE_PIDFILE_TAKEOVER] old=$OLD"
  fi
fi
log "[KEEP_START] interval=${INTERVAL}s boot_layer=UNTOUCHED"
if ! alive; then start_dsh; else log "[UP_AT_START] dsh already alive, keep only"; fi

while true; do
  sleep "$INTERVAL"
  if ! alive; then
    log "[DOWN] 18900 not responding, respawn"
    start_dsh
  fi
done
