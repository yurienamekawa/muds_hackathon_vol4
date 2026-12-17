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

# Google のログイン用ファイル（クラスルーム #36・カレンダー #37）。data/credentials.json があるときだけ中に入れる
# GitHub には上げない（.gitignore 済み）。作る人の Mac にあるものを、作るときだけ入れる
GOOGLE_CREDENTIALS = ROOT / "data" / "credentials.json"
if GOOGLE_CREDENTIALS.exists():
    datas.append((str(GOOGLE_CREDENTIALS), "."))
    print("Google のログイン用ファイル（data/credentials.json）を .app に入れます")
else:
    print("data/credentials.json がないので、クラスルーム・Google カレンダーなしで作ります")



def own_modules(*packages: str) -> list[str]:
    """自分たちのコードの全部のモジュール名を、ファイルから数える。
    名前で後から読み込むもの（app.launch の ROLES で起動する core.main、core.api.service の _optional）は
    PyInstaller が見つけられないので、全部入れておく（collect_submodules はここでは自分たちのコードを見つけられない）。"""
    names = []
    for pkg in packages:
        for f in sorted((ROOT / pkg).rglob("*.py")):
            if "__pycache__" in f.parts:
                continue
            parts = f.relative_to(ROOT).with_suffix("").parts
            names.append(".".join(parts[:-1] if parts[-1] == "__init__" else parts))
    return names


hiddenimports = (
    own_modules("core", "app", "menubar", "panel")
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
        # Mac の「カレンダー」を読む許可の画面に出す説明（#37）。これがないと Mac は許可の画面を出さずに断る
        "NSCalendarsFullAccessUsageDescription": "今日と明日の予定を見て、「次の予定まであと○分」の提案と明日の疲れ予測に使います。予定は外に送りません。",
        "NSCalendarsUsageDescription": "今日と明日の予定を見て、提案と明日の疲れ予測に使います。予定は外に送りません。",
        "LSMinimumSystemVersion": "12.0",
        "NSHighResolutionCapable": True,
    },
)
