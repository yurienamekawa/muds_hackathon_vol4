// 画面に出す言葉と、時刻の直し方。画面の言葉は全部ここにまとめる（ゆめかが自由に変えてよい）。

// 疲れの段階（API の level）→ 画面の言葉。元気な順の5段階
export const LEVEL_LABELS = {
  calm: "元気",
  slightly_tired: "少し疲れ",
  tired: "疲れ",
  very_tired: "かなり疲れ",
  exhausted: "限界",
};

// 指標（API の metric）→ 画面の言葉（#17）
export const METRIC_LABELS = {
  delete_rate: { name: "打ち間違い", unit: "%", scale: 100, digits: 1 },
  iki_median_ms: { name: "キーの間隔", unit: "ms", scale: 1, digits: 0 },
  iki_iqr_ms: { name: "リズムの乱れ", unit: "ms", scale: 1, digits: 0 },
  hold_median_ms: { name: "キーを押す長さ", unit: "ms", scale: 1, digits: 0 },
  long_pause_count: { name: "手が止まった回数", unit: "回", scale: 1, digits: 0 },
  app_switch_count: { name: "アプリの切り替え", unit: "回", scale: 1, digits: 0 },
};

// 疲れ方のタイプ（/detail の fatigue_type.metric）→ 画面の言葉（#17）
//   疲れているときに、普段からいちばんズレる指標で決まる
export const FATIGUE_TYPES = {
  delete_rate: { title: "うっかり型", detail: "疲れると、打ち間違いが増える" },
  iki_median_ms: { title: "スローダウン型", detail: "疲れると、打つのがゆっくりになる" },
  iki_iqr_ms: { title: "リズム崩れ型", detail: "疲れると、打つリズムが乱れる" },
  long_pause_count: { title: "フリーズ型", detail: "疲れると、手が止まることが増える" },
  app_switch_count: { title: "そわそわ型", detail: "疲れると、アプリの切り替えが増える" },
  hold_median_ms: { title: "ずっしり型", detail: "疲れると、キーを長く押すようになる" },
  steady: { title: "安定型", detail: "疲れても、打ち方があまり変わらない" },   // #71：どの指標も普段の範囲内
};
export const FATIGUE_TYPE_LEARNING = { title: "判定中", detail: "「疲れた」と5回答えると分かります" };

// 疲れ方のタイプごとの顔（#71）。48×48、背景の丸・線の太さ・色はそろえる
const BG = '<circle cx="24" cy="24" r="23" fill="#e6efdf"/>';
const S = 'stroke="#245844" stroke-linecap="round" stroke-linejoin="round" fill="none"';
const EYES = '<circle cx="17" cy="19" r="2.4" fill="#245844"/><circle cx="31" cy="19" r="2.4" fill="#245844"/>';
export const TYPE_ICONS = {
  // うっかり型：「あっ」の口と汗
  delete_rate: `${EYES}<ellipse cx="24" cy="30" rx="3" ry="3.6" ${S} stroke-width="2.6"/><path d="M38 12c-1.6 2.4-2.4 3.8-2.4 5a2.4 2.4 0 0 0 4.8 0c0-1.2-.8-2.6-2.4-5z" fill="#245844"/>`,
  // リズム崩れ型：波の口と、乱れた線
  iki_iqr_ms: `${EYES}<path d="M13 29c3-6 6-6 9 0s6 6 9 0s4-4 5-2" ${S} stroke-width="2.8"/><path d="m36 9 4-3m-2 8 5-1" ${S} stroke-width="2.4"/>`,
  // スローダウン型：ねむい目と「z」
  iki_median_ms: `<path d="M13 19h7m8 0h7" ${S} stroke-width="2.6"/><path d="M19 31h10" ${S} stroke-width="2.6"/><path d="M34 8h5l-5 5h5" ${S} stroke-width="2.2"/>`,
  // ずっしり型：重そうなまぶたと、下向きの線
  hold_median_ms: `<path d="M13 20c2 2 5 2 7 0m8 0c2 2 5 2 7 0" ${S} stroke-width="2.6"/><path d="M18 32c3-3 9-3 12 0" ${S} stroke-width="2.6"/><path d="M10 36v5m28-5v5" ${S} stroke-width="2.4"/>`,
  // フリーズ型：まっすぐの口と、雪の結晶
  long_pause_count: `${EYES}<path d="M18 30h12" ${S} stroke-width="2.6"/><path d="M38 6v10m-4.3-7.5 8.6 5m0-5-8.6 5" ${S} stroke-width="2"/>`,
  // そわそわ型：横を見る目と、左右に動く線
  app_switch_count: `<circle cx="20" cy="19" r="2.4" fill="#245844"/><circle cx="34" cy="19" r="2.4" fill="#245844"/><path d="M20 30c2 1.6 6 1.6 8 0" ${S} stroke-width="2.6"/><path d="M5 20h3m-2 6h3m31-6h3m-4 6h3" ${S} stroke-width="2.2"/>`,
  // 安定型：にっこり
  steady: `${EYES}<path d="M16 28c4 5 12 5 16 0" ${S} stroke-width="2.8"/>`,
  // 判定中：はてな
  learning: `<path d="M19 17a5 5 0 1 1 7 4.6c-1.4.7-2 1.6-2 3v2" ${S} stroke-width="3"/><circle cx="24" cy="32" r="2" fill="#245844"/>`,
};

export function typeIcon(type) {
  const key = type && type.status === "ready" && TYPE_ICONS[type.metric] ? type.metric : "learning";
  return `<svg viewBox="0 0 48 48">${BG}${TYPE_ICONS[key]}</svg>`;
}

export function fatigueType(type) {
  return (type && type.status === "ready" && FATIGUE_TYPES[type.metric]) || FATIGUE_TYPE_LEARNING;
}

// 曜日（/detail の forecast.weekday。0 = 月曜 … 6 = 日曜）
export function weekdayLabel(weekday) {
  return "月火水木金土日"[weekday] ? "月火水木金土日"[weekday] + "曜日" : "";
}

export function levelLabel(level) {
  return LEVEL_LABELS[level] || level || "";
}

// 普段を覚えている間（/status の learning）：いつごろスコアが出るか
export function learningText(learning) {
  if (!learning || learning.etaMs == null) return "1〜2日使うと、普段とのちがいからスコアが出ます";
  const sameDay = new Date(learning.etaMs).toDateString() === new Date().toDateString();
  const when = (sameDay ? "今日 " : new Date(learning.etaMs).toLocaleDateString("ja-JP", { timeZone: "Asia/Tokyo", month: "numeric", day: "numeric" }) + " ") + hhmm(learning.etaMs);
  const left = Math.max(0, (learning.minutesNeeded || 0) - (learning.minutes || 0));
  return `${when}ごろから、普段とのちがいでスコアが出ます` + (left ? `（あと${left}分ぶん打つと）` : "");
}

// UTC ミリ秒 → 日本時間の「14:05」
export function hhmm(ms) {
  if (ms == null) return "";
  return new Date(ms).toLocaleTimeString("ja-JP", { timeZone: "Asia/Tokyo", hour: "2-digit", minute: "2-digit" });
}

export function metricValue(metric, value) {
  const m = METRIC_LABELS[metric];
  if (value == null) return "−";
  if (!m) return String(value);
  return (value * m.scale).toFixed(m.digits) + m.unit;
}

export function metricName(metric) {
  return (METRIC_LABELS[metric] || { name: metric }).name;
}

// スコアは 0〜100。画面では整数で出す
export function scoreText(score) {
  if (score == null) return "−";
  return String(Math.round(score));
}
