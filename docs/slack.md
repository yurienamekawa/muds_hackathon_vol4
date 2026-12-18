# スマホ（Slack）から自己申告に答える

自己申告（だいたい30分おき）のときに、PC のウィンドウと同時に **Slack の自分あての DM** にもボタンが届く。
スマホの Slack で 0〜100 のボタンを押せば、PC を開かなくても記録される。

- 先に答えたほうだけを残す。スマホで押すと PC のウィンドウは閉じ、PC で答えると Slack のメッセージは「PC で答えました」に変わる
- PC のウィンドウは2分で閉じるが、スマホは **10分** まで受け付ける（`.env` の `SLACK_TIMEOUT_MIN` で変えられる）
- 細かく答えたいときは「細かく入力」を押すと小窓が開き、0〜100 を1きざみで入れられる（Slack のメッセージにはバーを置けないため、PC と同じバーは出せない）
- 「今は答えない」を押すと、その回は「反応なし」になる
- 押したら、メッセージが「✅ 記録しました：60」に変わってボタンが消える
- 聞くタイミングは今までと同じ（Mac が起きていて、記録中で、直近3分に操作があるとき）。**Mac がスリープ中や電源が切れているときは届かない**
- ボタンの押下は Socket Mode で受け取る。Mac から Slack へつなぎに行くだけなので、公開 URL やサーバーはいらない
- Slack に送るのは「今の疲れ度合いは？」と押した値だけ。キーやマウスの記録は送らない

## 設定（1人1回・5分くらい）
**Slack アプリは1人1つ作る**（同じアプリを2人で使うと、押したボタンが相手の Mac に届くことがある）。

1. https://api.slack.com/apps を開き **Create New App → From a manifest** → 使うワークスペースを選ぶ
2. YAML のタブに、下をそのまま貼って **Create**
   ```yaml
   display_information:
     name: 疲れログ
   features:
     bot_user:
       display_name: tsukare-log    # 英数字とハイフンだけ（日本語だとエラーになる）
       always_online: true
     app_home:
       messages_tab_enabled: true
       messages_tab_read_only_enabled: true
   oauth_config:
     scopes:
       bot:
         - chat:write
         - im:write
   settings:
     interactivity:
       is_enabled: true
     socket_mode_enabled: true
     org_deploy_enabled: false
     token_rotation_enabled: false
   ```
3. **Basic Information → App-Level Tokens → Generate Token and Scopes**
   名前は何でもよい（例 `socket`）。スコープに `connections:write` を足して **Generate**。出てきた `xapp-` で始まる値が `SLACK_APP_TOKEN`
4. **Install App → Install to Workspace → 許可する**。出てきた `xoxb-` で始まる値（Bot User OAuth Token）が `SLACK_BOT_TOKEN`
   （ワークスペースによっては管理者の承認が必要）
5. 自分のメンバーID：Slack で自分のアイコン → **プロフィール** → **︙（その他）** → **メンバーIDをコピー**（`U` で始まる）。これが `SLACK_USER_ID`
6. `.env` に入れる（GitHub には上げない。AI にも貼らない）
   ```
   SLACK_BOT_TOKEN=xoxb-...
   SLACK_APP_TOKEN=xapp-...
   SLACK_USER_ID=U...
   ```
7. ライブラリを入れて、試す
   ```bash
   source .venv/bin/activate
   pip install -r requirements.txt
   python -m core.notify.slack      # 自分あてに1回送る。スマホで押すと、受け取った値が出る（DB には保存しない）
   ```
8. 記録を起動し直す（`python -m core.main`）。ログに「Slack：つなぎました」と出れば OK
   - 今すぐ本番どおり1回聞く：`python -m core.main ask`（PC とスマホの両方に出る）

## スマホでもバーで答える（おすすめ）
上のままだと、Slack では 10きざみのボタンで答える（Slack のメッセージにはバーを置けないため）。
PC と同じバーで答えたいときは、バーのページ（`mobile/index.html`）をネットに置いて、その URL を `.env` に入れる。

- Slack のメッセージが「バーで答える」ボタンに変わる。押すとスマホのブラウザで PC と同じバーが開く
- 「記録する」を押すと、答えが Supabase に置かれ、PC が数秒以内に受け取って記録する。Slack のメッセージも「記録しました」に変わる
- 答えたら自動で Slack のアプリに戻る（スマホのブラウザは、ページから自分のタブを閉じられないため。開いたタブはブラウザに残る）
  初めてのときは「Slack で開きますか？」と聞かれることがある

設定：
1. Supabase に受け取る場所を作る：`supabase/migrations/20261218150000_mobile_answers.sql`。main に合流すると自動で反映される
   （合流する前に試すときは、この SQL を Supabase の SQL Editor で1回流す）
2. バーのページを置く：https://app.netlify.com/drop を開き、リポジトリの **`mobile` フォルダ** をドラッグする
   （Netlify にログインしておく。ログインしないと1時間で消える）。出てきた `https://〜.netlify.app` が URL
   - ページには鍵やパスワードは入っていない。Supabase の URL と公開キー、毎回ちがう鍵は、Slack のリンクの `#` のあとに PC が入れる
3. `.env` に足す（`SUPABASE_URL`・`SUPABASE_ANON_KEY` も入っている必要がある）
   ```
   SLACK_BAR_URL=https://〜.netlify.app/
   ```
4. `python -m core.notify.slack` で試す。「バーで答える」を押して答え、ターミナルに値が出れば OK

しくみ：PC は毎回ランダムな鍵を作ってリンクに入れる。ページは `submit_mobile_answer(鍵, 値)` で答えを置き、
PC は `take_mobile_answer(鍵)` で受け取る（受け取ると消える）。テーブルは直接は誰も読めず、鍵を知らないと答えは読めない。
受け取られなかった答えは1日で消える。

スマホに通知が来ないときは、Slack アプリの通知設定で DM の通知がオンになっているかを見る。
Slack を使わないときは、3つの値を空にすれば今までどおり PC だけで聞く。

## 仕組み（コード）
- `core/notify/slack.py`：DM にボタンを送る・押されたら受け取る・メッセージを書き換える・バーのページの答えを Supabase に見に行く
- `mobile/index.html`：スマホのバーのページ（1ファイル）
- `supabase/migrations/20261218150000_mobile_answers.sql`：バーのページの答えを受け取る場所
- `core/logger/self_report.py` の `ask_anywhere`：PC のウィンドウと Slack を同時に出して、先に答えたほうを返す
- メニューバーの「今の疲れを申告」（自分から申告するとき）は PC だけ
