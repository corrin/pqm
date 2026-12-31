# -*- mode: python ; coding: utf-8 -*-
from pathlib import Path
import json

profile = Path(SPECPATH) / "private" / "profile.json"
settings = json.loads(profile.read_text(encoding="utf8")) if profile.exists() else {}
root = Path.home()/".pqm-activity"
installed = root / "dist" / "PQM Collector.app"
if installed.exists() and Path(DISTPATH).resolve() == installed.parent.resolve():
    raise SystemExit("Protecting the enrolled PQM Collector signature. Build in a separate output directory.")
a = Analysis(
    ['pqm_collector.py'],
    binaries=[(str(root/"pqm-display"),".")],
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
    info_plist=dict(LSUIElement=True, NSLocalNetworkUsageDescription="PQM reads enrolled Home Assistant sensors on this network.", NSContactsUsageDescription="PQM Collector matches message senders and saves verified contact details in your Google address book."),
    bundle_identifier=settings.get("bundle_id", "org.example.pqm.collector"),
)
