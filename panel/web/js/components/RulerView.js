// 詳細画面：疲れ方のタイプ、時間帯、明日の予測（#17）
// 中身は全部 /detail（core/analysis/detail.py）から。データが足りない間は「判定中」「データをためています」
import { esc } from "./util.js";
import { fatigueType, weekdayLabel } from "../format.js";

const hourLabel = (hour) => `${hour}時`;

let chart = null;

// ラベル（休憩・ピークの値・しきい値）を、グラフの点の位置に合わせて置く
function placeLabel(label, x, y) {
  if (!label) return;
  if (x != null) label.style.left = `${x}px`;
  if (y != null) label.style.top = `${y}px`;
}

function renderForecast(canvas, forecast, labels) {
  const hours = forecast.hours;
  const HOURS = hours.map((h) => hourLabel(h.hour));
  const peakIndex = forecast.peak ? hours.findIndex((h) => h.hour === forecast.peak.hour) : -1;
  const restIndex = forecast.restHour != null ? hours.findIndex((h) => h.hour === forecast.restHour) : -1;
  const ctx = canvas.getContext("2d");
  const restBand = {
    id: "restBand",
    beforeDatasetsDraw(instance) {
      if (restIndex < 0) return;
      const { chartArea, scales } = instance;
      const x = scales.x.getPixelForValue(restIndex);
      ctx.save();
      ctx.fillStyle = "rgba(82, 166, 112, 0.15)";
      ctx.fillRect(x - 9, chartArea.top, 18, chartArea.bottom - chartArea.top);
      ctx.restore();
    },
    afterDraw(instance) {
      const { scales } = instance;
      if (restIndex >= 0) placeLabel(labels.rest, scales.x.getPixelForValue(restIndex) - 9, null);
      if (peakIndex >= 0) {
        placeLabel(labels.score, scales.x.getPixelForValue(peakIndex) - 8, scales.y.getPixelForValue(forecast.peak.score) - 20);
      }
      placeLabel(labels.threshold, null, scales.y.getPixelForValue(forecast.threshold) - 13);
    },
  };

  chart = new globalThis.Chart(ctx, {
    type: "line",
    data: {
      labels: HOURS,
      datasets: [
        { data: hours.map((h) => h.low), borderColor: "transparent", pointRadius: 0, fill: false, spanGaps: true },
        { data: hours.map((h) => h.high), borderColor: "transparent", pointRadius: 0, fill: { target: 0, above: "rgba(49, 72, 213, 0.12)" }, spanGaps: true },
        { data: hours.map((h) => h.mean), borderColor: "#3148d5", borderWidth: 2.5, borderDash: [6, 4], pointRadius: 0, tension: 0.3, fill: false, spanGaps: true },
        { data: Array(HOURS.length).fill(forecast.threshold), borderColor: "#e8a08c", borderWidth: 1, borderDash: [4, 4], pointRadius: 0, fill: false },
        { data: hours.map((_, index) => index === peakIndex ? forecast.peak.score : null), borderColor: "#c84b27", backgroundColor: "#c84b27", pointRadius: 4, pointHoverRadius: 4, showLine: false },
      ],
    },
    options: {
      responsive: true,
      maintainAspectRatio: false,
      animation: { duration: 250 },
      plugins: { legend: { display: false }, tooltip: { enabled: false } },
      layout: { padding: { top: 5, right: 3, left: 3 } },
      scales: {
        x: {
          grid: { display: false },
          border: { color: "#dedee5" },
          ticks: { color: "#777780", maxRotation: 0, autoSkip: false, callback: (_, index) => index % 3 === 0 ? HOURS[index] : "" },
        },
        y: { display: false, min: 0, max: 100, grid: { display: false }, border: { display: false } },
      },
    },
    plugins: [restBand],
  });
}

function profileHtml(type) {
  const profile = fatigueType(type);
  return `
    <section class="detail-profile">
      <div class="detail-profile__avatar" aria-hidden="true">
        <svg viewBox="0 0 48 48"><circle cx="24" cy="24" r="23" fill="#eef0ff"/><path d="M13 27c3-7 6-7 10 0s7 7 11 0" fill="none" stroke="#3148d5" stroke-width="3" stroke-linecap="round"/><circle cx="17" cy="18" r="2.4" fill="#3148d5"/><circle cx="30" cy="18" r="2.4" fill="#3148d5"/><path d="m35 10 4-3m-2 8 5-1" stroke="#3148d5" stroke-width="2.5" stroke-linecap="round"/></svg>
      </div>
      <div class="detail-profile__copy">
        <p>あなたの疲れ方</p>
        <h2>${esc(profile.title)}</h2>
        <span>${esc(profile.detail)}</span>
      </div>
    </section>`;
}

function timesHtml(peakHours) {
  const ready = peakHours.status === "ready";
  const hours = peakHours.hours;
  const middle = ready ? `${peakHours.peakHour}時ごろがピーク` : "データをためています";
  return `
    <section class="detail-times">
      <h3>疲れやすい時間</h3>
      <div class="detail-times__bars" aria-label="${esc(ready ? `${peakHours.peakHour}時ごろが疲れやすい` : "疲れやすい時間はデータをためています")}">
        ${hours.map((h) => `<span data-peak="${ready ? h.level : 0}"></span>`).join("")}
      </div>
      <div class="detail-times__labels"><span>${hourLabel(hours[0].hour)}</span><span>${esc(middle)}</span><span>${hourLabel(hours[hours.length - 1].hour)}</span></div>
    </section>`;
}

function forecastHtml(forecast) {
  const ready = forecast.status === "ready";
  const events = forecast.events || [];
  const first = forecast.hours[0].hour;
  // 同じ曜日のデータが足りないうちは、全部の日の平均（#37）
  const base = forecast.basis === "all" ? "これまでの平均" : `いつもの${weekdayLabel(forecast.weekday)}`;
  const sub = base + (events.length ? "＋予定" : "");
  const eventsHtml = events.length ? `<div class="detail-forecast__events" aria-label="予定">
          ${events.map((e) => `<span class="detail-forecast__event--${esc(e.kind)}" style="grid-column: ${e.startHour - first + 1} / ${e.endHour - first + 1}">${esc(e.label)}</span>`).join("")}
        </div>` : "";
  const plot = ready
    ? `
        <canvas aria-label="${esc(forecast.peak ? `明日の疲れ予測、${forecast.peak.hour}時ごろに${Math.round(forecast.peak.score)}` : "明日の疲れ予測")}" role="img"></canvas>
        <span class="detail-forecast__threshold">ここからかなり疲れ</span>
        ${forecast.restHour != null ? `<span class="detail-forecast__rest">休憩</span>` : ""}
        ${forecast.peak ? `<span class="detail-forecast__score">${Math.round(forecast.peak.score)}</span>` : ""}
        ${eventsHtml}`
    : `<p class="detail-forecast__empty">データをためています<br>使っているうちに予測が出ます</p>${eventsHtml}`;
  return `
    <section class="detail-forecast">
      <header class="detail-forecast__head"><h3>明日の疲れ予測</h3><span>${esc(sub)}</span></header>
      <div class="detail-forecast__plot">${plot}
      </div>
    </section>`;
}

// props: { detail }（/detail。読み込み中は null）, onBack: 戻るボタンで呼ぶ関数
export function renderRulerView(el, { detail }, onBack) {
  chart?.destroy();
  chart = null;

  el.innerHTML = `
    <button class="detail__back" type="button" aria-label="戻る">‹</button>
    ${detail
      ? profileHtml(detail.fatigueType) + timesHtml(detail.peakHours) + forecastHtml(detail.forecast)
      : `<p class="panel__loading">読み込み中…</p>`}`;

  el.querySelector(".detail__back").onclick = onBack;
  const canvas = el.querySelector(".detail-forecast canvas");
  if (canvas) {
    renderForecast(canvas, detail.forecast, {
      rest: el.querySelector(".detail-forecast__rest"),
      score: el.querySelector(".detail-forecast__score"),
      threshold: el.querySelector(".detail-forecast__threshold"),
    });
  }
}
