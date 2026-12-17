# Googleクラスルームの課題を提案に出す（Issue #36）

期限が近い、まだ出していない課題を、パネルの提案カードに1つ出します。
カードを押すと、その課題のクラスルームのページがいつものブラウザで開きます。

- 疲れ具合 × 〆切までの残り時間で言い方を変える（core/config.py の `ASSIGNMENT_TEXT`）
  - 元気・少し疲れ：「この課題が残っています。今やりませんか？」
  - 限界で〆切が近い（24時間以内）：「最低限で出しましょう。…提出前に見直しを」
  - かなり疲れ・限界で〆切に余裕がある：「先に15分休んでから取りかかりましょう」
- 提出済みの課題、期限が過ぎた課題、期限のない課題は出さない。期限が先の課題も全部取ってきて、〆切が一番早いものを1つ出す（元気なときは先の課題も進められるので。`ASSIGNMENT_DAYS_AHEAD` に日数を入れると、その日数までに絞れる）
- 1時間に1回取りなおす。ネットにつながらないときは前回の分を使う
- 課題名・授業名は `data/classroom_cache.json` に置くだけ。SQLite（Supabase に送るもの）には書かない

## まずダミーの課題で試す（Google の設定なし）
`.env` に次の1行を足して、いつもどおり起動する。
```
CLASSROOM=dummy
```
画面だけなら `http://127.0.0.1:8765/ui/?mock=1` でも課題つきのカードが見られる。

## 本物のクラスルームにつなぐ（1人1回）
Google Cloud の設定は**チームで1回**（誰か1人）、ログインは**各自1回**。

### 1. Google Cloud の設定（1人がやる）
1. <https://console.cloud.google.com/> を開き、上のプロジェクト名 → 「新しいプロジェクト」で作る（名前は何でもよい）
   - 大学のアカウントで作れないときは、個人の Gmail で作ってよい（ログインは大学のアカウントでする）
2. 「APIとサービス」→「ライブラリ」で **Google Classroom API** を探して「有効にする」
3. 「Google Auth Platform」（または「OAuth 同意画面」）を開いて「開始」
   - アプリ名：`fatigue-log` など、サポートメール：自分
   - 対象（Audience）：**外部**
   - 連絡先メール：自分 → 作成
4. 「対象」→「テストユーザー」に、3人の**大学のアカウント**（クラスルームで使っているもの）を追加
5. 「クライアント」→「クライアントを作成」
   - アプリケーションの種類：**デスクトップ アプリ**、名前は何でもよい → 作成
   - 「JSON をダウンロード」して、ファイル名を `credentials.json` に変える
6. `credentials.json` を3人に渡す（GitHub・チャット・AI には貼らない。USB や直接渡す）

### 2. ログイン（各自）
1. `credentials.json` を `data/credentials.json` に置く
2. ライブラリを入れる：`pip install -r requirements.txt`
3. `python -m core.classroom login`
   - ブラウザが開くので、**クラスルームで使っている大学のアカウント**でログイン
   - 「Google はこのアプリを確認していません」と出たら「続行」（テスト中のアプリなので出る）
   - 読み取りだけの権限（授業の一覧・自分の課題と提出状況）を許可する
   - `data/google_token.json` ができる（GitHub に上げない）
4. `python -m core.classroom list` で、期限が近い課題と「提出済み／未提出」が出れば成功
5. あとはいつもどおり `python -m core.main`。`data/credentials.json` があれば自動で使う

- `.app`（#41）を使う人は、自分で置かなくてよい。`.app` の中に入っているので、メニュー →「Google にログイン（クラスルーム）」だけ（docs/build-app.md）

### うまくいかないとき
- **「アクセスがブロックされました」「管理者がアクセスを制限しています」**：大学が外部アプリを止めている。
  この場合は Classroom API は使えないので、Mac のカレンダーアプリから期限だけ読む方法（提出済みは分からない）に切り替える
- **「access_denied」「テストユーザーではない」**：手順1-4 のテストユーザーにそのアカウントが入っているか確かめる
- **トークンが切れた**：`data/google_token.json` を消して、もう一度 `login`
- 使わないときは `.env` に `CLASSROOM=off`

## 仕組み
| ファイル | 中身 |
|---|---|
| core/classroom/__init__.py | 取り方の選択（api / dummy / off）、Classroom API、1時間ごとの取りなおし、課題を開く |
| core/analysis/suggest.py `pick_assignment` | まだ出していない一番〆切の近い課題を選び、言い方を決める |
| core/api/service.py | `/suggestion` に `assignment` を足す、`POST /assignments/open`、1分ごとの計算で取りなおし |
| panel/web/js/components/SuggestionCard.js | 課題名・授業・「〆切まであと○時間」、押すとクラスルームを開く |

使う権限（読むだけ）：`classroom.courses.readonly`、`classroom.student-submissions.me.readonly`（＝`classroom.coursework.me.readonly` の別名。自分の課題と提出状況）

- ログインで「Scope has changed」と出たら：最新を取ってきて、`data/google_token.json` があれば消して、もう一度 `login`
