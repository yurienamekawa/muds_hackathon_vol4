#!/bin/bash
# 体験版のサイトを _site/ にまとめる（GitHub Pages などにそのまま置ける静的なファイル）
#   site/      … サイトの本体（体験版・しくみ・ダウンロード）
#   panel/web/ … 本物のパネルの画面。_site/panel/ に入れて、ダミーデータ（?mock=1&mock_state=demo）で動かす
# 手元で見る：bash scripts/build_site.sh && python3 -m http.server -d _site 8000 → http://localhost:8000/
set -euo pipefail
cd "$(dirname "$0")/.."
rm -rf _site
cp -R site _site
cp -R panel/web _site/panel
echo "_site/ にまとめました"
