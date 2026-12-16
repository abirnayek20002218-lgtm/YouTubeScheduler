# -*- mode: python ; coding: utf-8 -*-
from PyInstaller.utils.hooks import collect_all

g_datas, g_bins, g_hidden = collect_all('greenlet')
p_datas, p_bins, p_hidden = collect_all('playwright')
m_datas, m_bins, m_hidden = collect_all('mutagen')

a = Analysis(
    ['desktop_app.py'],
    pathex=['.'],
    binaries=g_bins + p_bins + m_bins,
    datas=[('static', 'static')] + g_datas + p_datas + m_datas,
    hiddenimports=['main', 'database', 'config', 'scheduler', 'uploader', 'caption_gen', 'app_updater', 'greenlet', 'greenlet._greenlet', 'mutagen', 'mutagen.mp4'] + g_hidden + p_hidden + m_hidden,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)
splash = Splash(
    'splash.png',
    binaries=a.binaries,
    datas=a.datas,
    text_pos=None,
    text_size=12,
    minify_script=True,
)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    splash,
    splash.binaries,
    [],
    name='YouTubeScheduler',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=['app.ico'],
)
