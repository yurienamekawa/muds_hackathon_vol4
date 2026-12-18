# fatigue-log.app の作り方（Issue #41）

3人以外の人が、ターミナルも Python も使わずに入れられるように、アプリを1つの .app にまとめる。
作るのは Mac で（PyInstaller は、動かす OS の上でしか .app を作れない）。

## 作る
```bash
source .venv/bin/activate
bash scripts/build_app.sh
```
1. `packaging/make_app_env.py` が、自分の `.env` から **SUPABASE_URL と公開キーだけ** を `build/app.env` に書き出す
   - Secret キー（`sb_secret_…`、role が `service_role` の JWT）なら止まる
   - USER_ID・メール・パスワードは入れない（入れた人はそれぞれ匿名サインインか、このパソコンだけの ID になる）
2. PyInstaller（`packaging/fatigue-log.spec`）で `dist/fatigue-log.app` を作る
   - `data/credentials.json`（Google のログイン用ファイル、#36）があれば、`.app` の中（`Contents/Resources`）に入れる。下の「Google のログイン用ファイル」を見る
3. 中に Secret キーやパスワードらしきものがないか確かめる
4. 署名をつけ直す（`codesign --sign -`。ad-hoc 署名なので Apple の開発者登録はいらない）。これがないと、ダウンロードした人の Mac で「壊れているため開けません」と出る
5. 配る用の `dist/fatigue-log-mac.zip` を作る

`build/` と `dist/` は GitHub に上げない（.gitignore 済み）。

## Google のログイン用ファイル（クラスルーム・Google カレンダー）
入れた人が自分で `credentials.json` を用意しなくても、クラスルームの課題（とカレンダー #37）が使えるようにする。

- 作る人の Mac の `data/credentials.json` を、**作るときだけ** `.app` に入れる。GitHub には上げない（.gitignore 済み）
- 入れてよいのは「デスクトップ アプリ」の OAuth クライアント（JSON の中が `"installed"`）だけ。Web アプリ用なら止まる
  - デスクトップ アプリのクライアントは、アプリの中に入れて配る前提で作られている（Google もそう説明している）。
    これだけでは誰かのアカウントには入れない。ログインはそれぞれが自分のアカウントでする
- 使う人は、メニューバーのメニュー →「クラスルーム：つないでいません」→「クラスルームにログイン…」→ ブラウザでアカウントを選んで許可する。
  カレンダーも同じように「カレンダー：…」の下から、別のアカウントでつなげる（#62。docs/classroom.md の「別々のアカウントでつなぐ」）。
  トークンは `~/Library/Application Support/fatigue-log/google_token.json`（カレンダーは `google_calendar_token.json`）に入る（.app の中ではない）
- 読む順：`~/Library/Application Support/fatigue-log/credentials.json`（自分で置いたもの）→ `.app` の中のもの
- Google Cloud の「OAuth 同意画面」が**テスト中**のあいだは、使う人を「テストユーザー」に足しておく（足していないと `access_denied`）。
  テスト中は7日ほどでログインが切れるので、そのときはメニューから「別のアカウントでつなぎ直す…」で同じアカウントを選び直す
- `data/credentials.json` がなければ、クラスルームなしの `.app` ができる（ほかの機能はそのまま）

## 自分の Mac で試す
1. ターミナルで動かしている記録を止める（`pkill -f core.main; pkill -f menubar.app`）
2. `open dist/fatigue-log.app`
3. 初めてなら：同意 →「送る／送らない」→「入力監視」の案内 → 設定で fatigue-log をオン → 自動で記録が始まる（最大10分待つ）
   - 作り直したあとは、前の .app の許可が残っていて、オンにしても始まらないことがある。そのときは下の「最初からやり直す」の `tccutil reset` をしてから開く
4. メニューバーにアイコンが出て、記録が始まる

.app のデータは `~/Library/Application Support/fatigue-log/` に入る（ターミナルで動かすときの `data/` とは別）。
ログは同じ場所の `logs/app.log`（メニューバー側）と `logs/core.log`（記録・API）。

最初からやり直したいとき（同意・許可・データを消す）:
```bash
rm -rf ~/Library/Application\ Support/fatigue-log ~/Library/LaunchAgents/jp.muds.fatigue-log.plist
tccutil reset ListenEvent jp.muds.fatigue-log
```

## .app の中の作り
| 部品 | 起動のされ方 |
|---|---|
| メニューバー | .app を開いたプログラムそのもの（`app/launcher.py`） |
| 記録・API・送信 | .app 自身を `--role core run` で別のプログラムとして起動。落ちたら3回まで起動し直す |
| 自己申告のバーの窓 | .app 自身を `--role self-report` で起動（`app/launch.py` の `role_cmd`） |

- 入り口は `app_main.py`。`python app_main.py` で、.app にしなくても同じ流れを試せる（データはふだんの `data/`）
- 記録は2つ同時に動かない（`core/single_instance.py`。ターミナルで `python -m core.main` を2回起動したときも止まる）
- 「ログイン時に起動」は `~/Library/LaunchAgents/jp.muds.fatigue-log.plist`。初めて同意したときにオン、メニューで外せる
- 「送らない」を選ぶと、Supabase には何も送らず、ID もこのパソコンだけのもの（`local-…`）になる

## 気をつけること
- Apple の開発者登録（有料）をしていないので、ダウンロードした人は最初に「開けません」と出る（入れ方は docs/install.md）
- 作り直すと署名が変わるので、「入力監視」の許可をやり直す必要があることがある
- 作った Mac と同じ種類の Mac（Apple シリコン か Intel か）でしか動かない。3人の Mac の種類を確かめる
