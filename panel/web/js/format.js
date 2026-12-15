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
