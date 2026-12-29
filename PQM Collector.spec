# -*- mode: python ; coding: utf-8 -*-
from pathlib import Path
import json

profile = Path(SPECPATH) / "private" / "profile.json"
settings = json.loads(profile.read_text(encoding="utf8")) if profile.exists() else {}
from PyInstaller.utils.hooks import collect_data_files, collect_submodules
from PyInstaller.utils.hooks import copy_metadata

datas = []
datas += collect_data_files('sigexport')
datas += copy_metadata('signal-export')


root = Path.home()/".pqm-activity"
a = Analysis(
    ['pqm_collector.py'],
    pathex=[str(root/"strava-sync")],
    binaries=[(str(root/"facebook-env/bridge-updated"),"."), (str(root/"pqm-display"),".")],
    datas=datas,
    hiddenimports=collect_submodules("fbchat_v2") + ["playwright.sync_api"],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name='PQM Collector',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)
coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=True,
    upx_exclude=[],
    name='PQM Collector',
)
app = BUNDLE(
    coll,
    name='PQM Collector.app',
    icon=None,
    info_plist=dict(LSUIElement=True, NSLocalNetworkUsageDescription="PQM reads enrolled Home Assistant sensors on this network.", NSContactsUsageDescription="PQM resolves observed call and message handles to contact IDs."),
    bundle_identifier=settings.get("bundle_id", "org.example.pqm.collector"),
)
