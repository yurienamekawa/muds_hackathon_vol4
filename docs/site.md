# 体験版のサイト（Issue #54）

審査員・友達がリンクを開くだけで、Mac がなくても（スマホでも）みまもりんとパネルを触れるページ。
**全部ダミーのデータで動き、何も記録・送信しない。**

## 中身
```
site/
  index.html          ページ（体験版の帯、メニューバー風の画面、段階のボタン、パネル、一番下に小さくダウンロード）
  css/site.css        見た目
  js/demo.js          8秒ごとに段階を変えて、パネルに今の段階を渡す。zip の場所（DOWNLOAD_URL）もここ
  img/                みまもりんの絵（メニューバーと同じ人型の5段階×2コマ）
  data/levels.json    段階ごとのスコア・理由・提案・課題・予定（scripts/make_site_levels.py で作る）
```
- パネルは本物の `panel/web` を、体験モード（`?mock=1&trial=1&web=1`）で動かしている。`scripts/build_site.sh` が `_site/panel/` に入れるので、**パネルを直せば体験版にもそのまま反映される**
- `web=1` のときだけ、今の段階を `/demo/now`（.app）ではなく、ページから受け取る（予定は .app と同じく出さない）
- 段階ごとの言葉は .app の体験モード（`menubar/app.py` の `trial_panel_now`）と同じ関数で作る。
  `core/config.py` や `menubar/app.py` の言葉を変えたら `python -m scripts.make_site_levels` で作り直す（忘れると `tests/test_site_levels.py` が落ちる）

## 手元で見る
```bash
bash scripts/build_site.sh
python3 -m http.server -d _site 8000     # → http://localhost:8000/
```

## Netlify に置く（1回だけ）
リポジトリが非公開なので GitHub Pages ではなく Netlify に置く（無料プランで非公開のリポジトリもつなげる）。
スマホの自己申告バー（`mobile/`、docs/slack.md）とは**別のサイト**にする（同じにすると Slack のバーのアドレス `BAR_URL` が変わるため）。

1. <https://app.netlify.com/> にログイン →「Add new project」→「Import an existing project」→「GitHub」
2. `muds_hackathon_vol4` を選ぶ（出てこなければ「Configure Netlify on GitHub」でこのリポジトリを許可する）
3. Branch は `main`。Base directory・Build command・Publish directory は `netlify.toml` から自動で入る（`site`／`bash ../scripts/build_site.sh`／`../_site`）→「Deploy」
   - base を `site` にしているのは、一番上の `requirements.txt`（Mac 専用の pyobjc が入っている）を Netlify が入れようとして失敗するのを避けるため。画面で Base directory を空にしたり変えたりしないでください
4. 「Project configuration」→「Change project name」で短い名前にする（例：`mimamorin` → `https://mimamorin.netlify.app/`）

これで main に入るたびに、自動で作り直される。

## zip を載せる
`site/js/demo.js` の `DOWNLOAD_URL` に zip の場所（今は Google ドライブの共有リンク）を入れる。空のあいだは「準備中です」と出る。zip を作り直したら、ドライブの同じファイルを「版を管理」→「新しい版をアップロード」で置き換えると、リンクが変わらない。
