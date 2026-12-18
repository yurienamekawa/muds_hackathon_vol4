"""設定（ファイルの場所、記録の間隔など）。.env から読み込む。

.env の例は .env.example を見る。記録に使うのは次の値。
  USER_ID   自分の Supabase ユーザーの UID
            （USER_ID・メール・パスワードが全部空なら、初回の起動で匿名サインインして自動で決まり、data/supabase_session.json に残る）
  SUPABASE_URL / SUPABASE_ANON_KEY   送り先の Supabase（Project Settings → API）
  SUPABASE_EMAIL / SUPABASE_PASSWORD Supabase に送るときのログイン（USER_ID のユーザー）
  KEYBOARD  builtin（内蔵）か external（外付け）
  DB_PATH   SQLite のファイル。空なら data/fatigue.db
            ダミーデータで画面を作るときは DB_PATH=data/dummy.db、USER_ID=dummy にする
  CLASSROOM クラスルームの課題の取り方（api / dummy / off）。空なら data/credentials.json（.app なら中に入れたものも）があれば api
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

try:
    from dotenv import load_dotenv
except ImportError:  # python-dotenv が入っていなくても動くようにする
    load_dotenv = None

APP_NAME = "fatigue-log"
# .app（Issue #41。PyInstaller で1つにまとめたもの）として動いているか
FROZEN: bool = bool(getattr(sys, "frozen", False))

if FROZEN:
    # 画面・アイコン・schema.sql などの同梱ファイルは .app の中。記録のデータは、その人の Mac のアプリ用フォルダ
    ROOT_DIR = Path(getattr(sys, "_MEIPASS", Path(sys.executable).resolve().parent))
    DATA_DIR = Path(os.getenv("FATIGUE_DATA_DIR") or Path.home() / "Library" / "Application Support" / APP_NAME)
else:
    ROOT_DIR = Path(__file__).resolve().parents[1]
    DATA_DIR = ROOT_DIR / "data"

if load_dotenv is not None:
    if FROZEN:
        # 先に読んだ値が勝つ：その人が自分で置いた .env → .app を作るときに入れた app.env（URL と公開キーだけ）
        load_dotenv(DATA_DIR / ".env")
        load_dotenv(ROOT_DIR / "app.env")
    else:
        load_dotenv(ROOT_DIR / ".env")

# 初めて開いたときに決めたこと（同意した時刻、データを送るか）。.app で使う
SETTINGS_PATH: Path = DATA_DIR / "settings.json"


def load_settings() -> dict:
    try:
        return json.loads(SETTINGS_PATH.read_text(encoding="utf-8"))
    except (FileNotFoundError, ValueError):
        return {}


def save_settings(values: dict) -> None:
    SETTINGS_PATH.parent.mkdir(parents=True, exist_ok=True)
    merged = {**load_settings(), **values}
    tmp = SETTINGS_PATH.with_suffix(".tmp")
    tmp.write_text(json.dumps(merged, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(SETTINGS_PATH)


def _path(value: str | None, default: Path) -> Path:
    if not value:
        return default
    p = Path(value).expanduser()
    return p if p.is_absolute() else ROOT_DIR / p


USER_ID: str = os.getenv("USER_ID", "").strip()

# Supabase（送り先）。鍵は .env にだけ書く。service_role の鍵は絶対に入れない
SUPABASE_URL: str = os.getenv("SUPABASE_URL", "").strip()
SUPABASE_ANON_KEY: str = os.getenv("SUPABASE_ANON_KEY", "").strip()
SUPABASE_EMAIL: str = os.getenv("SUPABASE_EMAIL", "").strip()
SUPABASE_PASSWORD: str = os.getenv("SUPABASE_PASSWORD", "")
# 匿名サインインのログイン情報（自分のIDと、ログインし直すための鍵）。GitHub に上げない data/ に置く
SUPABASE_SESSION_PATH: Path = DATA_DIR / "supabase_session.json"
# Supabase に送るか。.env の SYNC_ENABLED=0、または初めて開いたときに「送らない」を選ぶと送らない（記録と計算はパソコンの中で続く）
SYNC_ENABLED: bool = os.getenv("SYNC_ENABLED", "1").strip() != "0" and load_settings().get("sync", True) is not False
# 送らないときの、このパソコンだけの ID（Supabase の ID の代わり）
LOCAL_USER_ID_PATH: Path = DATA_DIR / "local_user_id"
KEYBOARD: str = os.getenv("KEYBOARD", "builtin").strip() or "builtin"
DB_PATH: Path = _path(os.getenv("DB_PATH"), DATA_DIR / "fatigue.db")

# 一時停止の印のファイル。このファイルがある間は記録しない（python -m core.main pause / resume）
PAUSE_FLAG_PATH: Path = DATA_DIR / "PAUSED"

# 記録の間隔
MOUSE_MOVE_INTERVAL_MS = 50   # マウスの移動は50ミリ秒おきに間引く
SCROLL_BIN_MS = 50            # スクロールは50ミリ秒ごとに合計して1行にする
FLUSH_INTERVAL_S = 1.0        # メモリにためた記録を SQLite に書く間隔
PAUSE_CHECK_INTERVAL_S = 1.0  # 一時停止の印を確かめる間隔
APP_OFF_MIN_MS = 1000         # 前回の最後の記録からこれ以上あいていたら app_off として残す

# 1分ごとの特徴の計算（Issue #8）
FEATURE_WINDOW_MIN = 15       # 窓の長さ（分）。1分ごとに「直近この分数」を見る
LONG_PAUSE_MS = 5000          # アプリ用：これ以上あいたキー間隔は「長い停止」。キー間隔の計算からは外す
                              # 検証用の iki_mean_ms は論文と同じく「これより長い」間隔を外す
MIN_KEYS_PER_WINDOW = 100     # 窓の中の打鍵がこれより少なければ「判定保留」

# Supabase への送信
SYNC_INTERVAL_S = 300         # 送る間隔（秒）。記録中は、起動直後とこの間隔ごとに送る
SYNC_BATCH_SIZE = 1000        # 1回に送る行数（テーブルごと）

# 自己申告のかんたん版（Issue #5）。間隔は .env の SELF_REPORT_INTERVAL_MIN で変えられる（試すときは 2 などにする）
# 12/17：重みの回帰（#10）のサンプルを早くためるため、60分 → 30分にした（チームで決める。戻すなら "60"）
SELF_REPORT_INTERVAL_MIN = float(os.getenv("SELF_REPORT_INTERVAL_MIN", "30"))   # 聞く間隔（分）
SELF_REPORT_JITTER_MIN = float(os.getenv("SELF_REPORT_JITTER_MIN", "10"))       # ±この分だけばらつかせる（間隔の2割まで。30分なら24〜36分）
SELF_REPORT_IDLE_S = 180      # 直近この秒数に操作がなければ「使っていない」とみなし、出さずに待つ
SELF_REPORT_TIMEOUT_S = 120   # 反応がなければこの秒数で自動で閉じ、ignored として残す

# スマホ（Slack）からも自己申告に答える（docs/slack.md）
#   Slack に送るのは Supabase（supabase/functions/slack-prompt）。Slack の鍵は Mac には置かない
#   メニューバーの「スマホ（Slack）につなぐ…」で自分の Slack をつなぐと、PC のウィンドウと同時に DM にも届く
SLACK_OFF: bool = os.getenv("SLACK", "").strip().lower() == "off"   # .env に SLACK=off で使わない
# Slack の答えを待つ時間（分）。PC のウィンドウは2分で閉じるが、スマホはこの時間まで受け付ける
SLACK_TIMEOUT_MIN = float(os.getenv("SLACK_TIMEOUT_MIN") or "10")
SLACK_BAR_POLL_S = 3          # スマホの答えが Supabase に届いたかを見る間隔（秒）

# 提案（Issue #11）。チームで調整してよい
# 疲れの段階は5つ（12/14 チームで決定）。元気な順に並べる。段階の名前と区切りは #10 の SCORE_LEVELS
# 段階の数を変えるときは、SUGGEST_BY_LEVEL に段階を、SUGGEST_TEXT に種類を足すだけでよい
SUGGEST_BY_LEVEL = {          # 疲れの段階（#10 の SCORE_LEVELS と同じ名前）→ 提案の種類
    "calm": "deep",                # 元気 → 深く考える
    "slightly_tired": "think",     # 少し疲れ → 考える・まとめる
    "tired": "hands_on",           # 疲れ → 手を動かす
    "very_tired": "tidy",          # かなり疲れ → 片付ける
    "exhausted": "rest",           # 限界 → 休む
}
SUGGEST_TEXT = {              # 画面に出す言葉と例
    "deep": {"title": "深く考える作業", "detail": "頭がいちばん冴えている今は、難しいことや新しいことに向いています",
             "examples": ["レポートの構成を考える", "難しい問題を解く", "新しいことを学ぶ"]},
    "think": {"title": "考える・まとめる作業", "detail": "落ち着いて考えられる状態です。書く・まとめる作業がはかどります",
              "examples": ["考察を書く", "資料の文章をまとめる", "調べたことを整理する"]},
    "hands_on": {"title": "手を動かす作業", "detail": "決まった手順で進められる作業がはかどる状態です",
                 "examples": ["図やグラフを作る", "コードを書き写す・直す", "資料の見た目を整える"]},
    "tidy": {"title": "片付ける作業", "detail": "疲れが出ています。軽い作業で区切りをつけましょう",
             "examples": ["メールやチャットの返信", "ファイルの整理", "明日やることを書き出す"]},
    "rest": {"title": "休む", "detail": "かなり疲れています。少し画面から離れましょう",
             "examples": ["5分目を閉じる", "水を飲む", "少し歩く"]},
}
SUGGEST_HOLD_MIN = 10         # 一度出した提案は、この分数は変えない（「休む」に変わるときだけはすぐ変える）

# 普段の基準（ベースライン）の計算（Issue #9）
BASELINE_MIN_DAYS = 1         # 最初の記録からこの日数たつまでは基準を作らない（最初の1〜2日）
BASELINE_MIN_MINUTES = 120    # 判定保留でない分がこれより少なければ基準を作らない
BASELINE_WINDOW_DAYS = 7      # 基準を作るときに見る日数（直近7日）
BASELINE_UPDATE_MIN = 60      # 記録中に基準を作り直す間隔（分）。API の1分ごとの計算の中で呼ぶ
# チームの基準（12/19）：自分の基準ができるまで（1日＋120分）は、チーム3人の基準の真ん中で比べる。
#   使い始めてすぐスコアと段階が出る。自分の基準ができたら自動で自分の基準に切り替わる
#   値は scripts/team_baseline.sql（Supabase の SQL Editor）の結果。None なら今までどおり「準備中」
TEAM_BASELINE: dict | None = {   # 12/19、記録が多い上位3人の基準（15分ごとの区切りの中央値・MAD）の真ん中
    "delete_rate": {"median": 0.0780, "mad": 0.0283},
    "iki_iqr_ms": {"median": 138.75, "mad": 15.75},
    "iki_median_ms": {"median": 156.0, "mad": 10.0},
    "hold_median_ms": {"median": 72.0, "mad": 5.0},
    "long_pause_count": {"median": 11.0, "mad": 4.0},
    "app_switch_count": {"median": 18.0, "mad": 8.0},
}

# 疲労スコアの計算（Issue #10）
# 最初の重み（チームの重み）：12/19、チームで自己申告が10件以上たまった3人（A・B・C、58件）の記録から回帰で決めた
#   人ごとに自己申告の平均を引いてから回帰（点数のつけ方のクセを除く）、リッジ 10、係数は 0 以上
#   （scripts/analyze_team.sql → scripts/team_weights.py。手で決めた 0.30・0.20… はやめた。docs/score.md「重みの決め方」）
#   打つ間隔（ゆっくりになる）は、3人では自己申告と一緒に動かなかったので 0
SCORE_WEIGHTS = {             # 指標ごとの重み（足して1）。どれも「大きいほど疲れ」の向き
    "delete_rate": 0.22,           # 打ち間違い（デリート率）
    "iki_iqr_ms": 0.18,            # リズムの乱れ（キー間隔のばらつき）
    "iki_median_ms": 0.00,         # 打つ速さ（キー間隔。長いほどゆっくり）
    "hold_median_ms": 0.08,        # キーを押している時間
    "long_pause_count": 0.21,      # 手が止まる回数（5秒以上の間）
    "app_switch_count": 0.31,      # アプリの切り替え
}
# パーソナライズ（core/analysis/weights.py）：自分の自己申告がたまるほど、自分の回帰の重みに近づける
#   重み = 自分の割合 × 自分の回帰の重み ＋（1 − 自分の割合）× チームの重み
#   自分の割合 = n ÷（n ＋ WEIGHTS_BLEND_N）。n = 使えた自己申告の数
WEIGHTS_FROM_REGRESSION = True   # False にすると、いつもチームの重み（SCORE_WEIGHTS）を使う
WEIGHTS_MIN_SAMPLES = 12      # 自分の回帰を混ぜ始める数。線形回帰は変数1つあたり2件で係数を推定できる（Austin & Steyerberg 2015）× 6つ
WEIGHTS_BLEND_N = 60          # この件数で自分とチームが半分ずつ（論文の根拠はない。安全側の目安。データが増えたら決め直す）
WEIGHTS_MATCH_MIN = 5         # 自己申告を聞いた時刻から、この分数前までの features_1min を使う
WEIGHTS_RIDGE = 10.0          # 係数を小さく引き戻す強さ（ブレーキ）。12/19、チーム3人で「その人を抜いて当てる」が一番よかった中で一番弱い値
SCORE_DIRECTION = {m: 1 for m in SCORE_WEIGHTS}   # +1 = 大きいほど疲れ。逆の向きにしたい指標は -1 にする
SCORE_MIN_SCALE = {           # MAD がこれより小さいときは、この値で割る（MAD = 0 で割らないため）
    "delete_rate": 0.01,           # 1%
    "iki_iqr_ms": 10.0,            # 10ミリ秒
    "iki_median_ms": 10.0,
    "hold_median_ms": 5.0,
    "long_pause_count": 1.0,       # 1回
    "app_switch_count": 1.0,
}
SCORE_Z_CLIP = 3.0            # ズレ（z）はこの範囲（−3〜+3）に切る。1つの指標だけでスコアが振り切れないように
SCORE_SIGMOID_CENTER = 1.0    # ズレの合計がこの値のとき、スコア 50
SCORE_SIGMOID_SLOPE = 1.5     # 大きいほど、ズレに対してスコアが急に上がる（普段どおり＝ズレ0 で約18）
SCORE_SMOOTH_MIN = 5          # 直近この分数のスコアを平均して、アイコンがチカチカ変わらないようにする
SCORE_REASON_Z = 1.0          # ズレがこれ以上（普段の範囲 中央値±MAD の外）の指標だけを理由に出す

# 疲れの段階：(英語の名前, この値より小さければこの段階)。0〜100 を 20 ずつ5つに分ける
#   画面の日本語は menubar/view.py の LEVEL_LABELS、提案は #11 の SUGGEST_BY_LEVEL
# 起動した直後で、まだスコアが出ていないときに出しておく段階（12/17 チームで決定：立っている子＝少し疲れ）
START_LEVEL = "slightly_tired"

SCORE_LEVELS = [
    ("calm", 20),             # 0〜20   元気
    ("slightly_tired", 40),   # 20〜40  少し疲れ
    ("tired", 60),            # 40〜60  疲れ
    ("very_tired", 80),       # 60〜80  かなり疲れ
    ("exhausted", 100.0001),  # 80〜100 限界
]

# 理由の1行（一番ズレた指標ごと）。言葉は「眠気」ではなく「疲れ」にそろえる
SCORE_REASONS = {
    "delete_rate": "普段より打ち間違いが多め",
    "iki_iqr_ms": "普段より打つリズムが乱れ気味",
    "iki_median_ms": "普段より打つのがゆっくり",
    "hold_median_ms": "普段よりキーを長く押している",
    "long_pause_count": "普段より手が止まることが多め",
    "app_switch_count": "普段よりアプリの切り替えが多め",
}
SCORE_REASON_NORMAL = "普段どおりのペース"

# 詳細画面（Issue #17）：疲れ方のタイプ・疲れやすい時間・明日の予測。どれも記録から計算するだけで、DB には書かない
LOCAL_TZ = "Asia/Tokyo"       # 時間帯・曜日はこの時刻で数える（画面の format.js と同じ）
DETAIL_TIRED_VAS = 60         # 自己申告（0〜100）がこれ以上なら、答える前の15分を「疲れているとき」とみなす
DETAIL_REPORT_WINDOW_MIN = 15 # 自己申告の前、何分を「疲れているとき」に入れるか（特徴の窓と同じ15分）
# 疲れ方のタイプ（#71。12/19 決定）：「疲れた（DETAIL_TIRED_VAS 以上）」と答えた前15分だけを「疲れているとき」にする
#   （スコアの高い分は使わない。スコアは重みの大きい指標ほど上がりやすく、その指標のタイプに偏るため）
#   そのときの6つのズレの平均で、いちばん大きい指標がタイプ。いちばん大きくても DETAIL_TYPE_STABLE_Z 未満なら「安定型」
DETAIL_TYPE_DAYS: int | None = None   # タイプを決めるときに見る日数。None なら全部の記録
DETAIL_TYPE_MIN_REPORTS = 5   # 「疲れた」の回答がこれより少ないうちは「判定中」（目安。データが増えたら決め直す）
DETAIL_TYPE_STABLE_Z = 1.0    # 普段の範囲（真ん中 ± いつものばらつき）を超えた指標がなければ安定型（理由の言葉の SCORE_REASON_Z と同じ線）
# 疲れやすい時間（#64。docs/score.md「疲れやすい時間」）：全部の記録で、0〜24時の帯にする。ピークは決めず、濃い・薄いだけ
#   その日ごとに1時間ずつ平均 → 日をまたいで平均（長く使った日に引っぱられない）
DETAIL_PEAK_DAYS: int | None = None   # 見る日数。None なら全部の記録
DETAIL_PEAK_HOURS = list(range(24))   # 0時〜23時（24本分。画面ではグラデーションでつなぐ）
DETAIL_HOUR_MIN_MINUTES = 5   # その日のその時間に、スコアが出た分がこれより少なければ、その日のその時間は数えない
DETAIL_PEAK_MIN_DAYS = 2      # その時間を使った日がこれより少なければ「データなし」（たまたまの1日で決まらないように）
DETAIL_PEAK_MIN_MINUTES = 60  # スコアが出た分が全部でこれより少ないうちは「データをためています」
DETAIL_FORECAST_WEEKS = 8     # 明日の予測：同じ曜日を何週さかのぼって見るか
DETAIL_FORECAST_HOURS = list(range(9, 22))   # 明日の予測のグラフの時間（9時〜21時）
DETAIL_FORECAST_MIN_MINUTES = 60   # スコアの分がこれより少ないうちは「データをためています」
# 明日の予測は全部の日を使い、明日と同じ曜日の日だけ重みを大きくする（#37）。3倍は仮の値
DETAIL_FORECAST_WEEKDAY_WEIGHT = 3.0
DETAIL_FORECAST_WEEKDAY_MIN_DAYS = 2   # 同じ曜日のデータがこの日数あれば、画面を「いつもの○曜日」にする（なければ「これまでの平均」）
DETAIL_BREAK_MIN = 5          # これ以上の長さの記録の止まり（gaps）を「休憩」として出す
# 明日の予測の「ここで休憩」（おすすめの休憩）：ピークがこのスコア以上（「疲れ」の始まり）なら、
# ピークの1〜3時間前のうち、予定の入っていない一番ピークに近い時間をすすめる（#37）
DETAIL_REST_SUGGEST_MIN_SCORE = 40
DETAIL_REST_SUGGEST_BEFORE_H = 3

# クラスルームの課題（Issue #36）。取り方は .env の CLASSROOM（api / dummy / off。core/classroom を見る）
# 課題名・授業名は data/classroom_cache.json に置くだけ（SQLite・Supabase には入れない）
# Google Cloud で作ったログイン用ファイル（デスクトップ アプリの OAuth クライアント）。カレンダー（#37）も同じものを使う
# 自分で data/ に置いたものが優先。なければ .app を作るときに中に入れたもの（scripts/build_app.sh、docs/build-app.md）
GOOGLE_CREDENTIALS_USER_PATH: Path = DATA_DIR / "credentials.json"
GOOGLE_CREDENTIALS_BUNDLED_PATH: Path = ROOT_DIR / "credentials.json"   # .app の中（Contents/Resources）。ふだんの実行では使わない
CLASSROOM_CREDENTIALS_PATH: Path = (
    GOOGLE_CREDENTIALS_BUNDLED_PATH
    if FROZEN and not GOOGLE_CREDENTIALS_USER_PATH.exists() and GOOGLE_CREDENTIALS_BUNDLED_PATH.exists()
    else GOOGLE_CREDENTIALS_USER_PATH
)
GOOGLE_TOKEN_PATH: Path = DATA_DIR / "google_token.json"            # ログインしたあとのトークン（自動で作る）
# クラスルーム・カレンダーそれぞれ、どの Google アカウントでつないだか（メールアドレス。メニューバーに出すだけ。#62）
GOOGLE_ACCOUNTS_PATH: Path = DATA_DIR / "google_accounts.json"
CLASSROOM_CACHE_PATH: Path = DATA_DIR / "classroom_cache.json"      # 前回取ってきた課題
# 期限がこの日数より先の課題は取らない。None なら、期限がまだ来ていない課題を全部取る（12/17 チームで決定）。
# 元気なときは先の課題も進められるので全部取り、提案には〆切が一番早いものを1つ出す
ASSIGNMENT_DAYS_AHEAD: int | None = None
ASSIGNMENT_REFRESH_MIN = 60   # 取りなおす間隔（分）
ASSIGNMENT_RETRY_MIN = 10     # 取れなかったとき、次に試すまでの分数（その間は前回の分を使う）
ASSIGNMENT_URGENT_HOURS = 24  # 〆切までこれより短ければ「〆切が近い」として言い方を変える
# いつ課題を出すか（#63。12/18 あやか・ゆめかで決定。docs/classroom.md「いつ課題を出すか」）
#   今日・明日〆切（日本時間の日付で数える）の課題は、どの段階でも出す
#   明後日より先の課題は、ASSIGNMENT_LATER_LEVELS（元気・少し疲れ）のときだけ出す。疲れているときに先の課題は勧めない
ASSIGNMENT_ALWAYS_DAYS = 1    # 今日を0日目として、この日までの〆切はいつも出す（1 = 今日・明日）
ASSIGNMENT_LATER_LEVELS = ("calm", "slightly_tired")
# 疲れの段階 × 〆切が近いか で、課題の勧め方を変える（{"urgent": 近いとき, "relaxed": 余裕があるとき}）
ASSIGNMENT_TEXT = {
    "calm": {"urgent": "〆切が近いです。頭が冴えている今のうちに仕上げましょう",
             "relaxed": "この課題が残っています。今やりませんか？"},
    "slightly_tired": {"urgent": "〆切が近いです。落ち着いている今のうちに進めましょう",
                       "relaxed": "この課題が残っています。今やりませんか？"},
    "tired": {"urgent": "〆切が近いです。手順が決まっている部分から進めましょう",
              "relaxed": "この課題が残っています。手を動かす部分から少し進めませんか？"},
    "very_tired": {"urgent": "〆切が近いです。まずは提出できる形にするところまで進めましょう",
                   "relaxed": "〆切まで余裕があります。先に15分休んでから取りかかりましょう"},
    "exhausted": {"urgent": "最低限で出しましょう。疲れでミスが出やすいので、提出前に見直しを",
                  "relaxed": "〆切まで余裕があります。先に15分休んでから取りかかりましょう"},
}

# カレンダーの予定（Issue #37）。Mac の「カレンダー」アプリから読む（Google カレンダーも、Mac に追加してあれば読める）
# 取り方は .env の CALENDAR（mac / dummy / off。core/schedule を見る）。予定の名前は data/calendar_cache.json に置くだけ（SQLite・Supabase には入れない）
CALENDAR_CACHE_PATH: Path = DATA_DIR / "calendar_cache.json"   # 前回取ってきた予定
# Google カレンダーから読むときのログイン（クラスルームと同じ data/credentials.json を使う。トークンは別のファイル）
GOOGLE_CALENDAR_TOKEN_PATH: Path = DATA_DIR / "google_calendar_token.json"
CALENDAR_REFRESH_MIN = 10     # 取りなおす間隔（分）。Mac の中から読むだけなので軽い
CALENDAR_SOON_MIN = 60        # 次の予定がこの分数以内なら、提案に「次の予定まであと○分」を出す
CALENDAR_URGENT_MIN = 15      # 次の予定までこれより短ければ「準備を」の言い方にする
# 予定の名前にこの文字が入っていたら外す（休講・お休み・中止 など）
CALENDAR_EXCLUDE_WORDS = ["休", "中止", "キャンセル", "延期"]
# ただし、こちらも入っていたら外さない（休日出勤・休日バイト など、休みではなく予定がある）
CALENDAR_KEEP_WORDS = ["出勤", "バイト", "仕事", "シフト"]
# このカレンダーの予定は使わない（名前に入っていたら）。.env の CALENDAR_NAMES で使うカレンダーを指定したときは、そちらが優先
CALENDAR_SKIP_CALENDARS = ["祝日", "Holiday", "holiday", "誕生日", "Birthday", "birthday"]
