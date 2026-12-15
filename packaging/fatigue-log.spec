# PyInstaller の設定（Issue #41）。scripts/build_app.sh から使う。
# 作ったものは dist/fatigue-log.app（と、配る用の dist/fatigue-log-mac.zip）。
# -*- mode: python -*-

from pathlib import Path

from PyInstaller.utils.hooks import collect_data_files, collect_submodules

ROOT = Path(SPECPATH).resolve().parent
APP_ENV = ROOT / "build" / "app.env"
if not APP_ENV.exists():
    raise SystemExit("build/app.env がありません。先に python packaging/make_app_env.py を実行してください")

# 画面・アイコン・テーブルの作り方・送り先の設定（URL と公開キーだけ）
datas = [
    (str(ROOT / "panel" / "web"), "panel/web"),
    (str(ROOT / "menubar" / "icons"), "menubar/icons"),
    (str(ROOT / "core" / "storage" / "schema.sql"), "core/storage"),
    (str(APP_ENV), "."),
]
datas += collect_data_files("webview")

# 名前で後から読み込むもの（core.api.service の _optional、app.launch の ROLES）も入れる
hiddenimports = (
    collect_submodules("core")
    + collect_submodules("app")
    + collect_submodules("menubar")
    + ["panel", "panel.self_report_window"]
    + collect_submodules("uvicorn")
    + collect_submodules("supabase")
    + collect_submodules("webview.platforms.cocoa")
    + ["AppKit", "Foundation", "Quartz", "WebKit", "PyObjCTools.AppHelper", "rumps"]
)

a = Analysis(
    [str(ROOT / "app_main.py")],
    pathex=[str(ROOT)],
    datas=datas,
    hiddenimports=hiddenimports,
    # 検証用（notebooks）だけで使うものは入れない
    excludes=["jupyter", "notebook", "IPython", "ipykernel", "matplotlib", "tkinter", "pytest"],
    noarchive=False,
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz, a.scripts, [],
    exclude_binaries=True,
    name="fatigue-log",
    console=False,
    argv_emulation=False,
)
coll = COLLECT(exe, a.binaries, a.datas, name="fatigue-log")
app = BUNDLE(
    coll,
    name="fatigue-log.app",
    icon=None,
    bundle_identifier="jp.muds.fatigue-log",
    info_plist={
        "CFBundleName": "fatigue-log",
        "CFBundleDisplayName": "fatigue-log",
        "CFBundleShortVersionString": "0.1.0",
        "LSUIElement": True,              # Dock に出さず、メニューバーだけに出す
        "LSMinimumSystemVersion": "12.0",
        "NSHighResolutionCapable": True,
    },
)
