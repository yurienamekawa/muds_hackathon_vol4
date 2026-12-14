// 今日のスコアの推移（#16）。今は外部ライブラリなしの SVG。Chart.js に替えるときは、この部品の中だけ書きかえる
import { esc } from "./util.js";
import { hhmm } from "../format.js";

const W = 320, H = 110, PAD = 18;

// props: { history }  history: [{ minuteMs, score }]（score が null の点は線を切る）
export function renderTodayChart(el, { history }) {
  const pts = (history || []).filter((r) => r.score != null);
  el.hidden = pts.length < 2;
  if (pts.length < 2) return (el.innerHTML = "");
  const t0 = pts[0].minuteMs, t1 = pts[pts.length - 1].minuteMs;
  const x = (t) => PAD + ((t - t0) / Math.max(1, t1 - t0)) * (W - PAD * 2);
  const y = (s) => H - PAD - (s / 100) * (H - PAD * 2); // スコア 0〜100
  let d = "", prev = null;
  for (const r of history) {
    if (r.score == null) { prev = null; continue; }
    d += (prev ? "L" : "M") + x(r.minuteMs).toFixed(1) + "," + y(r.score).toFixed(1);
    prev = r;
  }
  el.innerHTML = `
    <p class="today-chart__title">今日の推移</p>
    <svg class="today-chart__svg" viewBox="0 0 ${W} ${H}" role="img" aria-label="今日のスコアの推移">
      <line class="today-chart__axis" x1="${PAD}" y1="${H - PAD}" x2="${W - PAD}" y2="${H - PAD}" />
      <path class="today-chart__line" d="${d}" />
      <text class="today-chart__tick" x="${PAD}" y="${H - 3}">${esc(hhmm(t0))}</text>
      <text class="today-chart__tick" x="${W - PAD}" y="${H - 3}" text-anchor="end">${esc(hhmm(t1))}</text>
    </svg>`;
}
