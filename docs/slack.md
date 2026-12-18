# スマホ（Slack）から自己申告に答える

自己申告（だいたい30分おき）のときに、PC のウィンドウと同時に **Slack の自分あての DM** にも届く。
「バーで答える」を押すとスマホのブラウザで PC と同じバーが開き、答えると自動で Slack に戻る。PC を開かなくても記録される。

- 先に答えたほうだけを残す。スマホで答えると PC のウィンドウは閉じ、PC で答えると Slack のメッセージは「PC で答えました」に変わる
- PC のウィンドウは2分で閉じるが、スマホは **10分** まで受け付ける（`.env` の `SLACK_TIMEOUT_MIN` で変えられる）
- バーの下の「今は答えない」を押すと、その回は「反応なし」になる
- 聞くタイミングは今までと同じ（Mac が起きていて、記録中で、直近3分に操作があるとき）。**Mac がスリープ中や電源が切れているときは届かない**

## みんながやること（1分）
1. メニューバーのアイコンを右クリック →「**スマホ（Slack）につなぐ…**」
2. 自分の Slack のメンバーIDを貼って「つなぐ」
   メンバーIDは、Slack で自分のアイコン → **プロフィール** → **︙** → **メンバーIDをコピー**（`U` で始まる）
3. Slack に「疲れログを、この Slack につなぎますか？」が届くので、スマホで「つなぐ」を押す

これで終わり。Slack アプリ作り・トークン・`.env` の書き換えはいらない。
ターミナルからなら `python -m core.notify.slack link U01ABCDEF`（`status`・`unlink`・`test` もある）。
使わないときは、メニューの同じところから「つなぐのをやめる」か、`.env` に `SLACK=off`。

## 最初の1回だけ（チームで1人）
Slack に送るのは Supabase の Edge Function（`supabase/functions/slack-prompt`）。**Slack の鍵（トークン）は Supabase にだけ置き、みんなの Mac には置かない**。

1. **Slack アプリ**（チームで1つ）：https://api.slack.com/apps → Create New App → From a manifest → YAML に貼る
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
     socket_mode_enabled: false
     org_deploy_enabled: false
     token_rotation_enabled: false
   ```
   もう作ってあるアプリを使うときは、**App Manifest** を開いて上と同じ中身に置き換える（Socket Mode と Interactivity はいらなくなった）。
   **Install App → Install to Workspace** で出る `xoxb-` のトークンを控える（`.env` には入れない。前の版で入れた `SLACK_BOT_TOKEN`・`SLACK_APP_TOKEN`・`SLACK_USER_ID` は `.env` から消す）
2. **バーのページ**：https://app.netlify.com/drop に、リポジトリの `mobile` フォルダをドラッグする（Netlify にログインしてから。ページを変えたら、もう一度ドラッグする）
3. **Supabase のテーブル**：`supabase/migrations/20261218150000_mobile_answers.sql`（main に合流すると自動で反映。その前に試すときは SQL Editor で中身を1回流す）
4. **Edge Function**：Supabase の **Edge Functions → Deploy a new function → Via Editor**。名前を `slack-prompt` にして、`supabase/functions/slack-prompt/index.ts` の中身を貼って Deploy
5. **Edge Function の Secrets**（Edge Functions → Secrets）に2つ足す
   - `SLACK_BOT_TOKEN`：1 の `xoxb-` のトークン
   - `BAR_URL`：2 の `https://〜.netlify.app/`
6. 自分も「みんながやること」をやって、`python -m core.notify.slack test` で届くか確かめる

## 安全のために
- Slack の鍵は Supabase の Secrets にだけある。`.app` を配っても、リポジトリを見られても漏れない
- Slack に送れるのは、Supabase にログインしている本人だけ。送り先は、その人が自分でつないだ Slack だけ
- つなぐときは、そのメンバー本人の Slack に届いた「つなぐ」を押す必要がある（他人のメンバーIDを入れても、その人に通知は送れない）
- 答えを置くには、DM のリンクにだけ入っている毎回ちがう長い鍵がいる。締め切り後・2回目は置けない
- 答えを受け取れるのは、その問いを頼んだ本人のログインだけ。テーブルは直接は誰も読めない（RLS）
- 同じ人には1分に1回までしか送らない（いたずらの連打よけ）。問いは1日で消える
- Slack に送るのは「今の疲れ度合いは？」と答えの値だけ。キーやマウスの記録は送らない

## 仕組み（コード）
- `core/notify/slack.py`：Edge Function に頼む・答えを Supabase に受け取りに行く（Mac 側）
- `core/logger/self_report.py` の `ask_anywhere`：PC のウィンドウと Slack を同時に出して、先に答えたほうを返す
- `core/api/server.py` の `/slack/...` と `menubar/app.py` の「スマホ（Slack）につなぐ…」
- `supabase/functions/slack-prompt/index.ts`：Slack に送る・メッセージを書き換える（鍵を持つのはここだけ）
- `supabase/migrations/20261218150000_mobile_answers.sql`：つなぎ先（slack_links）と問い（mobile_prompts）
- `mobile/index.html`：スマホのバーのページと「つなぐ」のページ（1ファイル）
- メニューバーの「今の疲れを申告」（自分から申告するとき）は PC だけ
