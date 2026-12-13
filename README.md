# muds_hackathon_vol4

PCのタイピングとマウスの操作の仕方から疲労度を推定し、メニューバーに常駐して、今の状態に合う作業を1つ提案するアプリ。
打った文字の中身は一切保存せず、キーの種類と時刻だけを記録する。

## 環境を作る（Mac）
Pythonは **3.12** にそろえる（`.python-version` に記載。pyenvを使っていれば、このフォルダで自動で3.12になる）。

```bash
git checkout main
git pull origin main
python3.12 -m venv .venv          # 仮想環境は各自のMacで作る（GitHubには上げない）
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env              # .env に自分の値を入れる
```

確認：`git status` を実行して、`.env` と `data/` が表示されなければOK。

OSはMacのみ。新しいライブラリは、バージョンつきで `requirements.txt` に足して2人に知らせる。

キーとマウスを記録するには、Macの「システム設定 → プライバシーとセキュリティ」で、
Pythonを動かすアプリ（ターミナルなど）に **入力監視** と **アクセシビリティ** を許可する。

## フォルダの構成
| フォルダ | 中身 | 担当 |
|---|---|---|
| core/ | 本体（記録、保存、送信、計算、API） | あやか |
| menubar/ | メニューバーのアイコン（rumps） | あやか |
| panel/ | パネルの画面（pywebview＋HTML/CSS/JS、部品は panel/web/js/components/） | ゆめか |
| supabase/migrations/ | Supabaseのテーブルの定義（mainに合流すると自動で反映） | あやか |
| demo/ | デモの早送り再生 | ゆりえ |
| notebooks/ | 検証の分析 | ゆりえ |
| docs/ | 仕様（api.md、recording.md、score.md） | ゆりえ |
| data/ | 記録のデータ。初回起動で自動で作られる（GitHubに上げない） | - |

## 約束
- `main` に直接上げない。ブランチは `feature/Issue番号-作業`（例：`feature/1-init`）
- Supabaseのテーブルを変えるときは、SQL Editorではなく `supabase/migrations/` に新しいファイルを足す
- `.env` と記録のデータはGitHubに上げない
