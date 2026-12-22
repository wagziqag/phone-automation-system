#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""MI9 侧精确补丁：编辑菜单末尾插开关 + manifest versionCode 递增。
UTF-8 读写，不动任何中文原文；全量备份；幂等；失败非零退出。"""
import os, re, shutil, pathlib, sys, time

H = os.environ.get('HOME', '/data/data/com.termux/files/home')
P = pathlib.Path(H) / 'capsule'
S = P / 'src/com/lx04/capsule'
E = S / 'MenuEditActivity.java'
M = P / 'AndroidManifest.xml'
L = S / 'LauncherCmd.java'
TS = str(int(time.time()))

def die(msg):
    print('[FAIL]', msg); sys.exit(2)

print('[0] PATCH_START ts=' + TS)
if not L.exists() or L.stat().st_size < 1000:
    die('LauncherCmd.java missing/too small')
print('[0] NEW_JAVA bytes=' + str(L.stat().st_size))

shutil.copy(E, P / ('MenuEditActivity.java.bak_cmd_' + TS))
shutil.copy(M, P / ('AndroidManifest.xml.bak_cmd_' + TS))
print('[1] BACKUP ok bak_cmd_' + TS)

# --- 1) 编辑菜单最底部：ResetDefault 按钮行之后插一行 ---
s = E.read_text(encoding='utf-8')
lines = s.splitlines(True)
idx = [i for i, l in enumerate(lines) if 'new ResetDefault()' in l]
if len(idx) != 1:
    die('anchor new ResetDefault() count=' + str(len(idx)))
if 'LauncherCmd.build' in s:
    print('[2] MENU_ALREADY_PATCHED')
else:
    lines.insert(idx[0] + 1, '        root.addView(LauncherCmd.build(this));\n')
    E.write_text(''.join(lines), encoding='utf-8')
    print('[2] MENU_PATCHED after line ' + str(idx[0] + 1))
s2 = E.read_text(encoding='utf-8')
print('[2] VERIFY LauncherCmd.build=' + str('LauncherCmd.build' in s2)
      + ' root.addView line=' + str([l.strip() for l in s2.splitlines()
                                     if 'LauncherCmd.build' in l]))

# --- 2) versionCode 递增 ---
m = M.read_text(encoding='utf-8')
mo = re.search(r'android:versionCode="(\d+)"', m)
if not mo:
    die('versionCode not found')
old = int(mo.group(1)); new = old + 1
m2 = m[:mo.start(1)] + str(new) + m[mo.end(1):]
M.write_text(m2, encoding='utf-8')
print('[3] VERSION ' + str(old) + ' -> ' + str(new))
print('[4] PATCH_OK')
