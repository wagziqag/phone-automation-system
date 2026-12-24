#!/data/data/com.termux/files/usr/bin/sh
# ztgui_host_boot.sh  [设计态 / 不执行]
# ZeroTermux:GUI Haru 渲染宿主的前台启动器。
# 在 Float / ZeroTermux 会话内 exec 拉起，关会话即销毁 Activity；无 nohup/setsid、不写 boot、不留孤儿。
# 落地前 S1 必须完成：com.termux.gui 签名兼容 / JS 预授权 / overlay 开关。

HOME_DIR=/data/data/com.termux/files/home
PY=/data/data/com.termux/files/usr/bin/python3
ZT="$HOME_DIR/ztfloat"
HOST="$ZT/ztgui_haru_host.py"

export HOME="$HOME_DIR"
export ZT_HOST_MODE="${ZT_HOST_MODE:-webview}"
export ZT_ALLOW_JS="${ZT_ALLOW_JS:-0}"      # 必须 S1 预授权后才置 1
export ZT_CTL_HOST=127.0.0.1
export ZT_CTL_PORT=18917
export ZT_MI9=192.168.43.166

echo "ZTGUI_HOST_BOOT_BEGIN mode=$ZT_HOST_MODE allow_js=$ZT_ALLOW_JS"
echo "ctl=$ZT_CTL_HOST:$ZT_CTL_PORT mi9=$ZT_MI9"
echo "NOTE: termuxgui missing -> fallback to ztfloat_capsule_shim.py probe"

mkdir -p "$ZT" 2>/dev/null || true
[ -x "$PY" ] || { echo "ZTGUI_HOST_BOOT_ERR python_not_found"; exit 1; }
[ -f "$HOST" ] || { echo "ZTGUI_HOST_BOOT_ERR host_not_found"; exit 1; }

exec "$PY" "$HOST"
