// 詳細画面：疲れ方のタイプ、時間帯、明日の予測（#17）
// 中身は全部 /detail（core/analysis/detail.py）から。データが足りない間は「判定中」「データをためています」
import { esc } from "./util.js";
import { fatigueType } from "../format.js";

const hourLabel = (hour) => `${hour}時`;

let chart = null;
let animated = false;   // 一度描いたら、次からはアニメーションしない

// ラベル（休憩・しきい値）を、グラフの点の位置に合わせて置く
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
      if (restIndex >= 0) placeLabel(labels.rest, scales.x.getPixelForValue(restIndex), null); // 帯の真ん中に（CSS で左右中央寄せ）
      if (peakIndex >= 0) {
        placeLabel(labels.score, scales.x.getPixelForValue(peakIndex) - 8, scales.y.getPixelForValue(forecast.peak.score) - 20);
      }
    },
  };

  chart = new globalThis.Chart(ctx, {
    type: "line",
    data: {
      labels: HOURS,
      datasets: [
        { data: hours.map((h) => h.low), borderColor: "transparent", pointRadius: 0, fill: false, spanGaps: true },
        { data: hours.map((h) => h.high), borderColor: "transparent", pointRadius: 0, fill: { target: 0, above: "rgba(36, 88, 68, 0.12)" }, spanGaps: true },
        { data: hours.map((h) => h.mean), borderColor: "#245844", borderWidth: 2.5, borderDash: [6, 4], pointRadius: 0, tension: 0.3, fill: false, spanGaps: true },
        { data: Array(HOURS.length).fill(forecast.threshold), borderColor: "#cc8594", borderWidth: 1, borderDash: [4, 4], pointRadius: 0, fill: false },
        { data: hours.map((_, index) => index === peakIndex ? forecast.peak.score : null), borderColor: "#903e56", backgroundColor: "#903e56", pointRadius: 4, pointHoverRadius: 4, showLine: false },
      ],
    },
    options: {
      responsive: true,
      maintainAspectRatio: false,
      animation: animated ? false : { duration: 250 }, // 動くのは最初の1回だけ（読み直しのたびにぽよっと動かない）
      plugins: { legend: { display: false }, tooltip: { enabled: false } },
      layout: { padding: { top: 5, right: 3, left: 3 } },
      scales: {
        x: {
          grid: { display: false },
          border: { color: "#e2dfcf" },
          ticks: { color: "#52695c", maxRotation: 0, autoSkip: false, callback: (_, index) => index % 3 === 0 ? HOURS[index] : "" },
        },
        y: { display: false, min: 0, max: 100, grid: { display: false }, border: { display: false } },
      },
    },
    plugins: [restBand],
  });
  animated = true;
}

function profileHtml(type) {
  const profile = fatigueType(type);
  return `
    <section class="detail-profile">
      <div class="detail-profile__avatar" aria-hidden="true">
        <svg viewBox="0 0 48 48"><circle cx="24" cy="24" r="23" fill="#e6efdf"/><path d="M13 27c3-7 6-7 10 0s7 7 11 0" fill="none" stroke="#245844" stroke-width="3" stroke-linecap="round"/><circle cx="17" cy="18" r="2.4" fill="#245844"/><circle cx="30" cy="18" r="2.4" fill="#245844"/><path d="m35 10 4-3m-2 8 5-1" stroke="#245844" stroke-width="2.5" stroke-linecap="round"/></svg>
      </div>
      <div class="detail-profile__copy">
        <p>あなたの疲れ方</p>
        <h2>${esc(profile.title)}</h2>
        <span>${esc(profile.detail)}</span>
      </div>
    </section>`;
}

// 疲れやすい時間（#64）：0〜24時を12個の四角（1つ2時間）で出す。色は平均スコアの濃い・薄い（緑だけ）。
//   0点が白、100点がすごく濃い緑。ピークは決めない（山が2つある人もそのまま出る）。
//   使っていない時間は塗らずに、うすい緑の枠だけ（灰色・茶色は使わない）
const GREENS = [                                    // 平均スコア → 色。途中もくすまずに緑らしい色を通る
  [0, [255, 255, 255]], [25, [221, 238, 214]], [50, [160, 202, 156]],
  [75, [84, 145, 106]], [100, [26, 74, 55]],
];

// 平均スコア（0〜100）→ 色。0 が白、100 がすごく濃い緑。データなしは null（塗らない）
function shade(score) {
  if (score == null) return null;
  const v = Math.max(0, Math.min(100, score));
  for (let i = 1; i < GREENS.length; i += 1) {
    const [x1, c1] = GREENS[i];
    const [x0, c0] = GREENS[i - 1];
    if (v <= x1) {
      const t = (v - x0) / (x1 - x0);
      return `rgb(${c0.map((c, k) => Math.round(c + (c1[k] - c) * t)).join(",")})`;
    }
  }
  return `rgb(${GREENS[GREENS.length - 1][1].join(",")})`;
}

// 四角1つで HOURS_PER_BOX 時間分（0〜2時、2〜4時…の12個）。色は、その2時間の平均スコアの平均
//   （使っていない時間は入れない）。どの時間も使っていなければ、うすい緑の枠だけ
//   白に近い四角（WHITE_EDGE 点より下）は、背景にとけないようにうすい緑で縁取る
const HOURS_PER_BOX = 2;
const WHITE_EDGE = 20;
const EDGE = "#c9dcc4";

export function timeBoxes(hours) {
  // いつも 0〜24時の12個を並べる（API が一部の時間しか返さなくても、ない時間は枠だけにして崩れないように）
  const byHour = new Map(hours.map((h) => [h.hour, h.mean]));
  const boxes = [];
  for (let from = 0; from < 24; from += HOURS_PER_BOX) {
    const means = [];
    for (let h = from; h < from + HOURS_PER_BOX; h += 1) {
      const v = byHour.get(h);
      if (v != null) means.push(v);
    }
    boxes.push({ from, to: from + HOURS_PER_BOX, mean: means.length ? means.reduce((a, b) => a + b, 0) / means.length : null });
  }
  return boxes;
}

function timesHtml(peakHours) {
  const ready = peakHours.status === "ready";
  const boxes = timeBoxes(peakHours.hours);
  const labels = ready
    ? `<span>0時</span><span>6時</span><span>12時</span><span>18時</span><span>24時</span>`
    : `<span>0時</span><span>データをためています</span><span>24時</span>`;
  return `
    <section class="detail-times">
      <h3>疲れやすい時間</h3>
      <div class="detail-times__bars" role="img" aria-label="時間帯ごとの疲れやすさ。濃いほど疲れやすい">
        ${boxes.map((b) => {
          const v = ready ? b.mean : null;
          if (v == null) return `<span class="is-empty" title="${b.from}〜${b.to}時（データなし）"></span>`;
          const edge = v < WHITE_EDGE ? `; box-shadow: inset 0 0 0 1px ${EDGE}` : "";
          return `<span title="${b.from}〜${b.to}時" style="background: ${shade(v)}${edge}"></span>`;
        }).join("")}
      </div>
      <div class="detail-times__labels">${labels}</div>
    </section>`;
}

function forecastHtml(forecast) {
  const ready = forecast.status === "ready";
  const events = forecast.events || [];
  const first = forecast.hours[0].hour;
  const eventsHtml = events.length ? `<div class="detail-forecast__events" aria-label="予定">
          ${events.map((e) => `<span class="detail-forecast__event--${esc(e.kind)}" style="grid-column: ${e.startHour - first + 1} / ${e.endHour - first + 1}">${esc(e.label)}</span>`).join("")}
        </div>` : "";
  const plot = ready
    ? `
        <canvas aria-label="${esc(forecast.peak ? `明日の疲れ予測、${forecast.peak.hour}時ごろが一番疲れやすい` : "明日の疲れ予測")}" role="img"></canvas>
        ${forecast.restHour != null ? `<span class="detail-forecast__rest">ここで休憩</span>` : ""}
        ${eventsHtml}`
    : `<p class="detail-forecast__empty">データをためています<br>使っているうちに予測が出ます</p>${eventsHtml}`;
  return `
    <section class="detail-forecast">
      <header class="detail-forecast__head"><h3>明日の疲れ予測</h3></header>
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
    });
  }
}
