// ものさしの画面（#17）：指標ごとに、普段の範囲（帯）と今の位置（点）を出す
import { esc } from "./util.js";
import { metricName, metricValue } from "../format.js";

// props: { metrics, status }, onBack: 戻るボタンで呼ぶ関数
export function renderRulerView(el, { metrics, status }, onBack) {
  const rows = (metrics && metrics.metrics) || [];
  const top = status && status.topMetric;
  const items = rows.map((m) => {
    // ものさしの幅：普段の範囲の外側も見えるように、中央値 ± 4MAD を左右の端にする
    let band = "", dot = "";
    if (m.median != null && m.mad) {
      const lo = m.median - 4 * m.mad, hi = m.median + 4 * m.mad;
      const pos = (v) => Math.max(0, Math.min(100, ((v - lo) / (hi - lo)) * 100));
      band = `<span class="ruler__band" style="left:${pos(m.low)}%;width:${pos(m.high) - pos(m.low)}%"></span>`;
      if (m.value != null) dot = `<span class="ruler__dot" style="left:${pos(m.value)}%"></span>`;
    }
    const out = m.z != null && Math.abs(m.z) > 1;
    return `
      <li class="ruler__item${out ? " ruler__item--out" : ""}${m.metric === top ? " ruler__item--top" : ""}">
        <div class="ruler__head"><span class="ruler__name">${esc(metricName(m.metric))}</span>
          <span class="ruler__value">${esc(metricValue(m.metric, m.value))}</span></div>
        <div class="ruler__track">${band}${dot}</div>
      </li>`;
  }).join("");
  el.innerHTML = `
    <button class="ruler__back" type="button">‹ 戻る</button>
    <p class="ruler__title">${metrics && !metrics.baselineReady ? "今の打ち方（直近15分）" : "普段とのちがい"}</p>
    ${metrics && !metrics.baselineReady ? `<p class="ruler__note">数字は本物の記録から出しています。普段の範囲（帯）は、基準ができると出ます</p>` : ""}
    <ul class="ruler__list">${items}</ul>`;
  el.querySelector(".ruler__back").onclick = onBack;
}
