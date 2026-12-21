#!/bin/sh
# run on MI9 (ZeroTermux). /tmp absent -> relative names.
# LX04 has Magisk + /data/adb/modules, root adb, but NO unzip -> extract on MI9, adb push directory.
D=192.168.43.103:5555
U=https://api.github.com/repos/wagziqag/phone-automation-system/contents/modules/lx04_overlay_gate.zip
echo [0]MAGISK
timeout 7 adb -s $D shell "id | head -c 80; ls -d /data/adb/magisk /data/adb/modules 2>&1 | head -c 120; which unzip" </dev/null 2>&1 | head -c 300
echo [1]MI9_GH
timeout 10 curl -s "$U?nc=$(date +%s)" -o gate.json </dev/null 2>&1
python3 -c "import json,base64,zipfile,io;d=base64.b64decode(json.load(open('gate.json'))['content']);zipfile.ZipFile(io.BytesIO(d)).extractall('lx04_overlay_gate');print('ZIP_BYTES',len(d),'ENTRIES',len(zipfile.ZipFile(io.BytesIO(d)).namelist()))" 2>&1 | head -c 250
echo [2]PUSH
timeout 20 adb -s $D push lx04_overlay_gate /data/adb/modules/ </dev/null 2>&1 | tail -c 300
echo [3]PERMS
timeout 9 adb -s $D shell "cd /data/adb/modules/lx04_overlay_gate; mkdir -p state logs; chmod 0755 gate_ctl.sh service.d/overlay_gate.sh uninstall.sh post-fs-data.sh META-INF/com/google/android/update-binary; ls | head -c 260; echo; echo DISABLE=$( [ -f disable ] && echo yes || echo no )" </dev/null 2>&1 | head -c 450
echo [4]SELFTEST
timeout 9 adb -s $D shell "GATE_MOD=/data/adb/modules/lx04_overlay_gate sh /data/adb/modules/lx04_overlay_gate/gate_ctl.sh selftest" </dev/null 2>&1 | tail -c 300
echo [5]STATUS
timeout 9 adb -s $D shell "sh /data/adb/modules/lx04_overlay_gate/gate_ctl.sh status" </dev/null 2>&1 | head -c 800
echo [6]END
