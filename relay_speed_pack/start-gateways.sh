#!/data/data/com.termux/files/usr/bin/bash
# -*- coding: utf-8 -*-
# start-gateways.sh — ZeroTermux 启动时「聚合网关 + 全部端口服务」统一后台自启入口
#
# 落点说明（2026-12-21 真机）：
#   ~/.bashrc 已有 [ -f "$HOME/start-gateways.sh" ] && bash "$HOME/start-gateways.sh"
#   但该文件此前不存在 → bashrc 自启链空转，六端口长期 000。
#   本文件补齐该落点，无需改动 .bashrc；同时由 ~/.termux/boot/90-lx04-unified-autostart.sh
#   在 Termux:Boot 场景复用同一实现，避免两处逻辑漂移（bootvoice.sh v7 事故教训）。
#
# 纪律：
#   - 幂等：先探活再拉起，已运行一律 SKIP，绝不重复起
#   - 全部 setsid nohup 后台，脚本自身秒级返回，不卡住 bashrc
#   - 日志 /tmp 一律不用（MI9 /tmp 不可写），全部落 $HOME
#   - 外部命令带 timeout + </dev/null，不用 pkill、不 force-stop、不改现有 boot 脚本
#   - ★ 必回读：起完再探一遍，逐条打 [OK]/[SKIP]/[FAIL]，不许"日志谎报启动成功"
#   - ★ 唯一 KWS 仲裁者：只起 19050 + mic_upstream_bridge 这条带增益的链；
#     19051 + micpull.sh 是同 seg 的第二消费者，默认 CONFLICT 跳过（需人审才启用）
#
# 用法：
#   bash ~/start-gateways.sh            # 幂等拉起全部
#   bash ~/start-gateways.sh --status   # 只读体检，不拉起
#   bash ~/start-gateways.sh --list     # 列服务清单与冲突裁决

set -u
H=/data/data/com.termux/files/home
P=/data/data/com.termux/files/usr
export HOME=$H PREFIX=$P PATH=$P/bin:/system/bin:$PATH
LOG=$H/autostart-services.log
cd "$H" || exit 1

MODE=${1:-start}

log() { echo "$(date '+%F %T') $*" >> "$LOG"; }
say() { echo "$*"; log "$*"; }

# ---------- 探活工具 ----------
http_ok() { curl -s -m 3 -o /dev/null "http://127.0.0.1:$1$2" </dev/null 2>/dev/null; }
proc_ok() { pgrep -f "$1" >/dev/null 2>&1; }

# ---------- 后台拉起 ----------
spawn() {
  # $1=标签 $2=命令 $3=日志文件
  setsid nohup sh -c "$2" >> "$H/$3" 2>&1 < /dev/null &
  say "[SPAWN] $1 pid=$! cmd=$2"
}

# ---------- 陈旧锁自愈 ----------
# v1 看门狗目录锁在 ZeroTermux 强杀后残留；仅当「锁在、且无任何 keep 活进程」时清。
# 不删 pidfile（v2 自己判活），不动任何运行中的进程。
preclean() {
  local lockd=$H/.omni_gw_keep.lock
  if [ -d "$lockd" ] && ! pgrep -f "omni_gw_keep" >/dev/null 2>&1; then
    rmdir "$lockd" 2>/dev/null && say "[PRECLEAN] stale .omni_gw_keep.lock removed (no live keep)"
  fi
}

# ---------- 服务表：name|probe类型|判据|启动命令|日志 ----------
# probe: http=端口+路径, proc=pgrep 串
SERVICES=(
  "omni-gateway|http|18901:/health|python3 $H/omni_fallback_gateway.py|omni_gateway.out"
  "omni-gw-keep|proc|omni_gw_keep_v2.sh|sh $H/omni_gw_keep_v2.sh|omni_gw_keep.out"
  "mqtt-broker|proc|mosquitto -c|mosquitto -c $H/mqtt.conf -d|mosquitto_boot.out"
  "deskbus|proc|devbus.py|python3 $H/devbus.py|devbus_boot.out"
  "kws-19050|http|19050:/health|python3 $H/kws_server.py --port 19050 --lx04 192.168.43.103:18917|kws_run.log"
  "mic-upstream-bridge|proc|mic_upstream_bridge.py|python3 $H/mic_upstream_bridge.py --loop --interval 2 --max-rounds 100000 --gain 16 --thr 30 --floor 3 --limit 3|mic_bridge_run.log"
  "lx04-asrd|http|18914:/health|ASR_PORT=18914 python3 $H/lx04/asrd.py|asrd_boot.out"
  "worldgen|proc|worldgen.py|python3 $H/worldgen.py --loop 300|worldgen_boot.log"
)

# ---------- 冲突/缺失裁决（只报告，不拉起） ----------
NOTES=(
  "CONFLICT 19051-kws + micpull.sh: 与 19050/bridge 同为 seg 消费者，违反唯一 KWS 仲裁者，默认跳过"
  "AUDIT   lx04_desk.sh: 会 force-stop/start LX04 服务改设备状态，属人审动作，不进自启"
  "MISSING ofm-guard.sh / omniroute / aigloo / mi9_watch.sh: 文件不存在，现有 boot 脚本空转"
  "AUDIT   keywords.txt 现为 小爱小爱/豆包豆包/你好豆包；'小爱小爱' 与系统 '小爱同学' 声学近，需人审"
  "FIXED   omni_gw_keep_v2.sh: pidfile 判活替代 v1 目录锁（强杀残留导致冷启必 FAIL），preclean 清历史脏锁"
)

probe() {
  local kind=$1 key=$2
  case "$kind" in
    http) local port=${key%%:*}; local path=${key#*:}; http_ok "$port" "$path" ;;
    proc) proc_ok "$key" ;;
  esac
}

status_line() {
  local name=$1 kind=$2 key=$3
  if probe "$kind" "$key"; then echo "  [UP]   $name ($key)"; else echo "  [DOWN] $name ($key)"; fi
}

if [ "$MODE" = "--list" ]; then
  say "== 服务清单 =="
  for s in "${SERVICES[@]}"; do IFS='|' read -r n k v c l <<< "$s"; echo "  $n  probe=$k:$v"; done
  say "== 裁决 =="
  for x in "${NOTES[@]}"; do echo "  $x"; done
  exit 0
fi

if [ "$MODE" = "--status" ]; then
  echo "[STATUS] $(date '+%F %T')"
  for s in "${SERVICES[@]}"; do
    IFS='|' read -r n k v c l <<< "$s"
    status_line "$n" "$k" "$v"
  done
  echo "[NOTES]"
  for x in "${NOTES[@]}"; do echo "  $x"; done
  exit 0
fi

say "===== AUTOSTART BEGIN mode=$MODE ====="
termux-wake-lock >/dev/null 2>&1
preclean

# 第一遍：幂等拉起
for s in "${SERVICES[@]}"; do
  IFS='|' read -r name kind key cmd lg <<< "$s"
  if probe "$kind" "$key"; then
    say "[SKIP] $name already up"
  else
    spawn "$name" "$cmd" "$lg"
  fi
done

# 等启动窗口（网关/ASR 冷起需数秒），再回读
sleep 8
say "===== READBACK ====="
fail=0
for s in "${SERVICES[@]}"; do
  IFS='|' read -r name kind key cmd lg <<< "$s"
  if probe "$kind" "$key"; then
    say "[OK]   $name"
  else
    say "[FAIL] $name  (tail $lg: $(tail -2 "$H/$lg" 2>/dev/null | head -c 180))"
    fail=$((fail+1))
  fi
done
for x in "${NOTES[@]}"; do say "$x"; done
say "===== AUTOSTART END fail=$fail ====="
echo "[AUTOSTART] fail=$fail 详见 $LOG"
exit 0
