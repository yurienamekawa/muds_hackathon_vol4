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

## 記録を始める（Mac）
1. `.env` に次を入れる
   - `SUPABASE_URL`・`SUPABASE_ANON_KEY`（Supabase の Project Settings → API）
   - `USER_ID`・`SUPABASE_EMAIL`・`SUPABASE_PASSWORD`：自分の Supabase ユーザー（Authentication → Users。いなければ Add user で作る。1人1ユーザー）の UID とメールとパスワード
   - `KEYBOARD`（内蔵なら `builtin`、外付けなら `external`）
2. Macの許可を出す：**システム設定 → プライバシーとセキュリティ → 入力監視** を開き、
   コマンドを動かすアプリ（ターミナル、iTerm、VS Code など）をオンにする。
   一覧にないときは、先に下の 3 を一度実行すると、Macの確認が出て一覧に追加される
   - 許可を変えたら、そのアプリを **一度終了して開き直す**（開き直さないと反映されない）
   - それでもキーが記録されないときは、同じ画面の **アクセシビリティ** でも同じアプリをオンにする
3. 記録を始める（ターミナルは開いたままにする。Ctrl+C で終わる）
   ```bash
   source .venv/bin/activate
   python -m core.main
   ```
4. 別のターミナルで、行が増えているか確かめる
   ```bash
   python -m core.main status
   ```

## Supabase に送る
記録しているあいだ（`python -m core.main`）、起動直後と5分ごとに、まだ送っていない分を自動で Supabase に送る。
ネットにつながっていないときは記録だけ続けて、次の回にまとめて送る。今すぐ送りたいときは `python -m core.main sync`。
まだ送っていない行数は `python -m core.main status` の下に出る。

- 送るもの：sessions、gaps、self_reports、key_presses、mouse_clicks、mouse_scrolls、app_switches（mouse_moves は容量のため送らない）
- Supabase では自分の行しか読み書きできない（RLS）
- `.env` のメールとパスワードでログインして送る。ログインした ID と `USER_ID` が違うときは送らない
- **`data/` は消さない**（消すと番号が1から振り直しになり、送った記録とぶつかる。振り直しに気づいたら送るのを止める）
- メールのユーザーを使わないとき（`USER_ID`・メール・パスワードを全部空）は、初回の起動で匿名サインインして ID が自動で決まり、`data/supabase_session.json` に残る。
  この場合は Supabase の Authentication → Sign In / Providers →「Allow anonymous sign-ins」をオンにしておく

## メニューバー
記録（`python -m core.main`）を動かしたまま、**別のターミナル**で：
```bash
python -m menubar.app
```
画面上のメニューバーに、今の疲れ（アイコンと数字）が出る。1分ごとに更新。
- **左クリック**：アイコンの真下にパネル（`panel/web` の画面）が出る。外を押すと閉じる
- **右クリック**：メニュー（今の状態／パネルを開く／今の疲れを申告／一時停止・再開／終了）。終了してもメニューバーが消えるだけで、記録は続く
アイコンの画像（#14）は `menubar/icons/` に `calm.png`・`slightly_tired.png`・`tired.png`・`very_tired.png`・`exhausted.png`（5段階）などの名前で置く（くわしくは `menubar/view.py`）。画像がないうちは記号で出る。

## 自己申告（今の疲れ）
記録しているあいだ、だいたい30分おき（24〜36分。12/17 に1時間から短くした。`.env` の `SELF_REPORT_INTERVAL_MIN=60` で戻せる）に、画面の右上に「疲れ度合い」のバーの小さいウィンドウが出る。
つまみを 0〜100 の間で動かして「答える」（動かすまで押せない）。
バーのウィンドウが出せないとき（API が動いていない、など）は、Mac の選択ウィンドウ（10きざみ）で聞く。
答えたくないときはウィンドウを閉じる。放っておくと2分で閉じる（どちらも「反応なし」として残る）。
一時停止中・スリープ中・3分以上操作していないときは出ない。

- **スマホ（Slack）からも答えられる**：メニューバーの「スマホ（Slack）につなぐ…」で自分の Slack をつなぐと、同じときに Slack の DM にも届き、スマホで PC と同じバーで答えられる。くわしくは [docs/slack.md](docs/slack.md)
- 今すぐ1回試す：`python -m core.main ask`
- 間隔を短くして試す：`.env` に `SELF_REPORT_INTERVAL_MIN=2`（試したら消す）

## 一時停止と、保存するもの
一時停止は `python -m core.main pause`、再開は `python -m core.main resume`（止めている間は何も記録せず、止めていた時間だけが残る）。

保存するのは、キーの種類（文字／削除／Enter など）と押した・離した時刻、マウスの座標（50ミリ秒おき）・クリック・スクロール、最前面のアプリ名、スリープや停止の時間だけ。
**打った文字、ウィンドウのタイトル、URL、画面の内容は保存しない**（キーは位置の番号から種類を決めるだけで、文字には変換しない）。パスワードの入力欄では、Macの仕組みでキーそのものが届かない。

## ダミーデータ
本物の記録がたまるまで、画面や計算はダミーデータで作る。本物とは別のファイル（`data/dummy.db`、`user_id = dummy`）に入る。
```bash
python -m demo.make_dummy_data                  # 昨日までの3日分
python -m demo.make_dummy_data --days 5 --seed 7
```
時間がたつほどキー間隔・押している時間・デリート率・ばらつきが増え、休憩で戻る。答え合わせ用の分ごとの疲れは `data/dummy_truth.csv`。
アプリをダミーで動かすときは、`.env` を `DB_PATH=data/dummy.db`、`USER_ID=dummy` にする。

## テスト
```bash
python -m unittest discover tests
```

## フォルダの構成
| フォルダ | 中身 | 担当 |
|---|---|---|
| core/ | 本体（記録、保存、送信、計算、API） | あやか |
| menubar/ | メニューバーのアイコン（rumps） | あやか |
| panel/ | パネルの画面（pywebview＋HTML/CSS/JS、部品は panel/web/js/components/） | ゆめか |
| supabase/migrations/ | Supabaseのテーブルの定義（mainに合流すると自動で反映） | あやか |
| demo/ | デモの早送り再生 | ゆりえ |
| site/ | Web の体験版のサイト（ダミーのデータ。Netlify に置く。docs/site.md） | ゆりえ |
| notebooks/ | 検証の分析 | ゆりえ |
| docs/ | 仕様（api.md、recording.md、score.md） | ゆりえ |
| data/ | 記録のデータ。初回起動で自動で作られる（GitHubに上げない） | - |

## 約束
- `main` に直接上げない。ブランチは `feature/Issue番号-作業`（例：`feature/1-init`）
- Supabaseのテーブルを変えるときは、SQL Editorではなく `supabase/migrations/` に新しいファイルを足す
- `.env` と記録のデータはGitHubに上げない
