// 詳細画面：疲れ方のタイプ、時間帯、明日の予測
const HOURS = ["9時", "10時", "11時", "12時", "13時", "14時", "15時", "16時", "17時", "18時", "19時", "20時", "21時"];
const FORECAST = [22, 30, 39, 43, 36, 44, 54, 63, 72, 67, 55, 49, 42];
const LOW = [17, 24, 32, 36, 29, 36, 45, 54, 63, 58, 47, 42, 36];
const HIGH = [29, 37, 46, 50, 44, 52, 63, 72, 81, 76, 64, 57, 49];
const PEAKS = [0, 0, 1, 1, 0, 2, 3, 3, 2, 1, 1, 2];

let chart = null;

function renderForecast(canvas) {
  const ctx = canvas.getContext("2d");
  const restBand = {
    id: "restBand",
    beforeDatasetsDraw(instance) {
      const { chartArea, scales } = instance;
      const x = scales.x.getPixelForValue(6);
      ctx.save();
      ctx.fillStyle = "rgba(82, 166, 112, 0.15)";
      ctx.fillRect(x - 9, chartArea.top, 18, chartArea.bottom - chartArea.top);
      ctx.restore();
    },
  };

  chart = new globalThis.Chart(ctx, {
    type: "line",
    data: {
      labels: HOURS,
      datasets: [
        { data: LOW, borderColor: "transparent", pointRadius: 0, fill: false },
        { data: HIGH, borderColor: "transparent", pointRadius: 0, fill: { target: 0, above: "rgba(49, 72, 213, 0.12)" } },
        { data: FORECAST, borderColor: "#3148d5", borderWidth: 2.5, borderDash: [6, 4], pointRadius: 0, tension: 0.3, fill: false },
        { data: Array(HOURS.length).fill(60), borderColor: "#e8a08c", borderWidth: 1, borderDash: [4, 4], pointRadius: 0, fill: false },
        { data: HOURS.map((_, index) => index === 8 ? 72 : null), borderColor: "#c84b27", backgroundColor: "#c84b27", pointRadius: 4, pointHoverRadius: 4, showLine: false },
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

// props: { status }, onBack: 戻るボタンで呼ぶ関数
export function renderRulerView(el, { status }, onBack) {
  chart?.destroy();
  chart = null;

  const profile = status?.topMetric === "app_switch_count"
    ? { title: "寄り道しがち型", detail: "疲れると、アプリの切り替えが増える" }
    : { title: "あわてんぼう型", detail: "疲れると、ミスと寄り道が増える" };

  el.innerHTML = `
    <button class="detail__back" type="button" aria-label="戻る">‹</button>
    <section class="detail-profile">
      <div class="detail-profile__avatar" aria-hidden="true">
        <svg viewBox="0 0 48 48"><circle cx="24" cy="24" r="23" fill="#eef0ff"/><path d="M13 27c3-7 6-7 10 0s7 7 11 0" fill="none" stroke="#3148d5" stroke-width="3" stroke-linecap="round"/><circle cx="17" cy="18" r="2.4" fill="#3148d5"/><circle cx="30" cy="18" r="2.4" fill="#3148d5"/><path d="m35 10 4-3m-2 8 5-1" stroke="#3148d5" stroke-width="2.5" stroke-linecap="round"/></svg>
      </div>
      <div class="detail-profile__copy">
        <p>あなたの疲れ方</p>
        <h2>${profile.title}</h2>
        <span>${profile.detail}</span>
      </div>
    </section>
    <section class="detail-times">
      <h3>疲れやすい時間</h3>
      <div class="detail-times__bars" aria-label="15時ごろが疲れやすい">
        ${PEAKS.map((peak) => `<span data-peak="${peak}"></span>`).join("")}
      </div>
      <div class="detail-times__labels"><span>9時</span><span>15時ごろがピーク</span><span>20時</span></div>
    </section>
    <section class="detail-forecast">
      <header class="detail-forecast__head"><h3>明日の疲れ予測</h3><span>いつもの水曜日＋予定</span></header>
      <div class="detail-forecast__plot">
        <canvas aria-label="明日の疲れ予測、17時ごろに72" role="img"></canvas>
        <span class="detail-forecast__threshold">ここからかなり疲れ</span>
        <span class="detail-forecast__rest">休憩</span>
        <span class="detail-forecast__score">72</span>
        <div class="detail-forecast__events" aria-label="予定">
          <span class="detail-forecast__event--class">授業</span>
          <span class="detail-forecast__event--seminar">ゼミ</span>
          <span class="detail-forecast__event--work">バイト</span>
        </div>
      </div>
    </section>`;

  el.querySelector(".detail__back").onclick = onBack;
  renderForecast(el.querySelector("canvas"));
}
