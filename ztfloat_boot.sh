#!/data/data/com.termux/files/usr/bin/sh
# ztfloat_boot.sh
# Foreground-only launcher for ZeroTermux:Float. No nohup/setsid, no boot install, no orphan service.
# Place at /data/data/com.termux/files/home/ztfloat/ztfloat_boot.sh and run inside Float.

HOME_DIR=/data/data/com.termux/files/home
PY=/data/data/com.termux/files/usr/bin/python3
ZTDIR="$HOME_DIR/ztfloat"
SHIM="$ZTDIR/ztfloat_capsule_shim.py"

export HOME="$HOME_DIR"
mkdir -p "$ZTDIR" 2>/dev/null || true

echo "ZTFLOAT_BOOT_BEGIN"
echo "HOME=$HOME PY=$PY SHIM=$SHIM"
echo "mode=tui --loop read-only by default; write keys disabled"

if [ ! -x "$PY" ]; then
  echo "ZTFLOAT_BOOT_ERR python_not_found"
  exit 1
fi
if [ ! -f "$SHIM" ]; then
  echo "ZTFLOAT_BOOT_ERR shim_not_found"
  exit 1
fi

exec "$PY" "$SHIM" tui --loop --interval 2
