#!/bin/sh
# run on MI9 (ZeroTermux). Uses RELATIVE filenames: /tmp does not exist on this Termux.
# Pulls the zip via api.github.com (raw.githubusercontent.com TLS fails here), pushes via adb.
D=192.168.43.103:5555
U=https://api.github.com/repos/wagziqag/phone-automation-system/contents/modules/lx04_overlay_gate.zip
echo [0]MAGISK
timeout 7 adb -s $D shell "id; ls -d /data/adb/magisk /data/adb/modules /data/adb/ksu 2>&1 | head -c 180; which unzip; which md5sum" </dev/null 2>&1 | head -c 350
echo [1]MI9_GH
timeout 10 curl -s "$U" -o lx04_gate.json </dev/null 2>&1
python3 -c "import json,base64;open('lx04_gate.zip','wb').write(base64.b64decode(json.load(open('lx04_gate.json'))['content']))" 2>&1 | head -c 150
echo ZIP_BYTES=$(wc -c < lx04_gate.zip)
echo [2]PUSH
timeout 12 adb -s $D push lx04_gate.zip /sdcard/lx04_gate.zip </dev/null 2>&1 | head -c 220
echo [3]UNZIP
timeout 9 adb -s $D shell "mkdir -p /data/adb/modules/lx04_overlay_gate/state /data/adb/modules/lx04_overlay_gate/logs; cd /data/adb/modules/lx04_overlay_gate; unzip -o /sdcard/lx04_gate.zip >/dev/null 2>&1; echo UNZIP_RC=$?; chmod 0755 gate_ctl.sh service.d/overlay_gate.sh uninstall.sh post-fs-data.sh; ls | head -c 260" </dev/null 2>&1 | head -c 400
echo [4]SELFTEST
timeout 9 adb -s $D shell "GATE_MOD=/data/adb/modules/lx04_overlay_gate sh /data/adb/modules/lx04_overlay_gate/gate_ctl.sh selftest" </dev/null 2>&1 | tail -c 260
echo [5]STATUS
timeout 9 adb -s $D shell "sh /data/adb/modules/lx04_overlay_gate/gate_ctl.sh status" </dev/null 2>&1 | head -c 800
echo [6]END
