#!/usr/bin/env bash
# fatigue-log.app を作る（Issue #41）。Mac で、リポジトリのいちばん上のフォルダから:
#   source .venv/bin/activate
#   bash scripts/build_app.sh
# data/credentials.json があれば、.app の中に入れる（GitHub には上げない。docs/build-app.md）
# できるもの：dist/fatigue-log.app（自分で試す）、dist/fatigue-log-mac.zip（GitHub の Releases に置いて配る）
set -euo pipefail
cd "$(dirname "$0")/.."

if [[ "$(uname)" != "Darwin" ]]; then
  echo "Mac で実行してください" >&2
  exit 1
fi

python -c "import PyInstaller" 2>/dev/null || pip install -r requirements-build.txt

# 1. 中に入れる設定（URL と公開キーだけ。Secret キーなら止まる）
python packaging/make_app_env.py

# 1.5 Google のログイン用ファイル（あれば .app に入れる）。中に入れてよいのは「デスクトップ アプリ」のものだけ
if [[ -f data/credentials.json ]]; then
  if ! python -c 'import json,sys; sys.exit(0 if "installed" in json.load(open("data/credentials.json")) else 1)'; then
    echo "止めました：data/credentials.json が「デスクトップ アプリ」のものではありません（docs/classroom.md の手順5）" >&2
    exit 1
  fi
  echo "data/credentials.json を .app に入れます（クラスルーム・Google カレンダー用）"
else
  echo "data/credentials.json がないので、クラスルーム・Google カレンダーなしで作ります"
fi

# 2. .app を作る
rm -rf build/fatigue-log dist/fatigue-log dist/fatigue-log.app dist/fatigue-log-mac.zip
pyinstaller --noconfirm --clean packaging/fatigue-log.spec

# 3. 中に Secret キーやパスワードが入っていないか確かめる
if grep -rIl -e "sb_secret_" -e "SUPABASE_PASSWORD=" -e "SUPABASE_EMAIL=" dist/fatigue-log.app >/dev/null 2>&1; then
  echo "止めました：.app の中に Secret キーかパスワードらしきものがあります" >&2
  grep -rIl -e "sb_secret_" -e "SUPABASE_PASSWORD=" -e "SUPABASE_EMAIL=" dist/fatigue-log.app >&2
  exit 1
fi

# 4. 署名をつけ直す（ad-hoc 署名。Apple の開発者登録はいらない）
#    署名が壊れたままだと、ダウンロードした人の Mac で「"fatigue-log" は壊れているため開けません」と出て開けない。
#    つけ直すと「開発元を確認できません」になり、システム設定の「このまま開く」で開けるようになる
codesign --force --deep --sign - dist/fatigue-log.app
codesign --verify --deep --strict dist/fatigue-log.app

# 5. 配る用の zip（ditto で固めると、.app の中の作りが壊れない）
ditto -c -k --keepParent dist/fatigue-log.app dist/fatigue-log-mac.zip
echo
echo "できました：dist/fatigue-log.app と dist/fatigue-log-mac.zip"
echo "試すとき：open dist/fatigue-log.app（ターミナルで動かしている記録は先に止める）"
