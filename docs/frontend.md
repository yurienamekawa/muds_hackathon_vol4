# パネルの画面の決まり（#15）

パネルは、メニューバーのアイコンを左クリックすると真下に出る吹き出し（ポップオーバー、#13）の中に表示する。
中身は `panel/web/`（素の HTML/CSS/JavaScript）。あとで React に移すとき、部品をそのまま置き換えられる形にしておく。

## 見る・試す
- 記録中なら：メニューバーのアイコンを左クリック、またはブラウザで `http://127.0.0.1:8765/ui/`
- API だけ動かす：`python -m core.api.server` → `http://127.0.0.1:8765/ui/`
- **仮のデータで作る**：`http://127.0.0.1:8765/ui/?mock=1`
  - `&mock_state=learning`（普段を覚えている）／`pending`（判定保留）／`paused`（一時停止）／`offline`（本体なし）で、それぞれの画面も見られる
- 大きさ：幅360×高さ530（体験モード・デモは帯の分だけ高く560。`menubar/app.py` の `PANEL_SIZE`・`DEMO_PANEL_SIZE`。画面の高さはパネルの窓に合わせる（CSS は `height: 100vh`））

## ファイル
```
panel/web/
  index.html            部品を置く場所（section）だけ
  css/style.css         見た目。クラス名は部品ごとに頭をそろえる
  js/api.js             API とのやりとり（fetch はここだけ）。仮のデータ（?mock=1）もここ
  js/store.js           画面の状態（1つのオブジェクト）と、ボタンから呼ぶ actions
  js/format.js          画面の言葉（段階・指標の日本語）と、時刻の直し方
  js/main.js            状態が変わったら部品を描き直す
  js/components/        部品（1つの部品 = 1つのファイル）
    ScoreCard.js        今のスコアと段階
    ReasonButton.js     一番の理由の1行 →「詳しく見る」
    TodayChart.js       今日の推移（今は SVG。Chart.js に替えるならこの中だけ）
    SuggestionCard.js   提案と「やってみる」
    RulerView.js        ものさしの画面
    StatusMessage.js    本体なし・一時停止・普段を覚えている・判定保留の案内
    FatigueBar.js       自己申告のバー（#5）：「疲れ度合い」0〜100。目盛りなし、両端に 0 と 100 だけ、つまみは0から、動かすまで「答える」を押せない
  self-report.html      自己申告だけの画面（?prompt_ms=聞いた時刻。試すときは ?mock=1）
```

## 決まり
1. **データの取得は `js/api.js` だけ**で行う。ほかのファイルから `fetch` を呼ばない
2. API の JSON の形は `docs/api.md` で固定。**api.js が画面用の形に変える**（例：`baseline_ready` → `baselineReady`）
3. **画面の状態は `store.js` の `state` 1つにまとめる**。状態が変わったら全部の部品を描き直す（状態 → 描画の一方向）
4. **部品は「データを受け取って描くだけ」の関数**：`renderScoreCard(el, props)`。部品の中で API を呼んだり、ほかの部品を書きかえたりしない
5. ボタンが押されたら、**部品から store の actions を呼ぶ**（main.js が関数を渡す）
6. 画面の切り替え（最初の画面／ものさし）は `state.view` で決める
7. CSS のクラス名は**部品ごとに頭をそろえる**（`.score-card__value`、`.ruler__dot`）
8. JavaScript は **ES modules**（import／export）
9. 時刻は API では UTC ミリ秒。**画面に出すときだけ日本時間**に直す（`format.js` の `hhmm`）
10. 画面の言葉（段階・指標の日本語）は `format.js` に集める。段階が増えたら `LEVEL_LABELS` に足す

## 部品を足すとき
1. `js/components/Xxx.js` に `export function renderXxx(el, props, onSomething)` を書く
2. `index.html` に `<section id="xxx" class="xxx" hidden></section>` を置く
3. `main.js` の `render` で呼ぶ。必要なデータは `state` に足し、取ってくるのは `store.js` の actions（API は api.js）

## React に移すとき
`renderXxx(el, props)` → `function Xxx(props)`、`state` と actions → `useState`／`useReducer`（または小さなストア）。api.js と format.js はそのまま使える。
