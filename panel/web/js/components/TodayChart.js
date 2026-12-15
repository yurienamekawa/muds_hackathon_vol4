// 今日のスコアの推移（#16）
import { hhmm } from "../format.js";

let chart = null;

const chartBands = {
  id: "fatigueBands",
  beforeDraw(instance) {
    const { chartArea, scales } = instance;
    const y = scales.y;
    const { left, right } = chartArea;
    const bands = [
      [70, 100, "rgba(224, 111, 103, 0.08)"],
      [40, 70, "rgba(234, 185, 107, 0.09)"],
      [0, 40, "rgba(91, 135, 190, 0.08)"],
    ];
    const ctx = instance.ctx;
    ctx.save();
    for (const [low, high, color] of bands) {
      ctx.fillStyle = color;
      ctx.fillRect(left, y.getPixelForValue(high), right - left, y.getPixelForValue(low) - y.getPixelForValue(high));
    }
    ctx.restore();
  },
  beforeDatasetsDraw(instance) {
    const { chartArea, scales } = instance;
    const index = Math.floor(instance.data.labels.length * 0.42);
    const x = scales.x.getPixelForValue(index);
    const ctx = instance.ctx;
    ctx.save();
    ctx.strokeStyle = "#aaaab4";
    ctx.setLineDash([3, 4]);
    ctx.beginPath();
    ctx.moveTo(x, chartArea.top);
    ctx.lineTo(x, chartArea.bottom);
    ctx.stroke();
    ctx.setLineDash([]);
    ctx.fillStyle = "#777780";
    ctx.font = "11px sans-serif";
    ctx.fillText("休憩", x + 4, chartArea.top + 12);
    ctx.restore();
  },
};

// props: { history }  history: [{ minuteMs, score }]（score が null の点は線を切る）
export function renderTodayChart(el, { history }) {
  const rows = history || [];
  const points = rows.filter((row) => row.score != null);
  chart?.destroy();
  chart = null;
  el.hidden = points.length < 2;
  if (points.length < 2) return (el.innerHTML = "");

  el.innerHTML = `
    <p class="today-chart__title">今日の推移</p>
    <div class="today-chart__plot"><canvas aria-label="今日のスコアの推移" role="img"></canvas></div>`;

  const shortTime = (time) => hhmm(time).replace(/^0/, "");
  const tickLabels = new Map([
    [0, shortTime(rows[0].minuteMs)],
    [rows.length - 1, "今"],
  ]);
  const firstMs = rows[0].minuteMs;
  const lastMs = rows[rows.length - 1].minuteMs;
  for (const offsetHours of [2, 4]) {
    const target = firstMs + offsetHours * 60 * 60 * 1000;
    if (target >= lastMs) continue;
    let nearest = 0;
    for (let index = 1; index < rows.length - 1; index++) {
      if (Math.abs(rows[index].minuteMs - target) < Math.abs(rows[nearest].minuteMs - target)) nearest = index;
    }
    tickLabels.set(nearest, shortTime(target));
  }

  const ctx = el.querySelector("canvas");
  chart = new globalThis.Chart(ctx, {
    type: "line",
    data: {
      labels: rows.map((row) => hhmm(row.minuteMs)),
      datasets: [{
        data: rows.map((row) => row.score),
        borderColor: "#3148d5",
        backgroundColor: "rgba(49, 72, 213, 0.10)",
        borderWidth: 2.5,
        pointRadius: (point) => point.dataIndex === rows.length - 1 ? 4 : 0,
        pointHoverRadius: 4,
        pointBackgroundColor: "#3148d5",
        pointBorderColor: "#fff",
        pointBorderWidth: 2,
        fill: true,
        tension: 0.32,
        spanGaps: false,
      }],
    },
    options: {
      responsive: true,
      maintainAspectRatio: false,
      animation: { duration: 250 },
      plugins: {
        legend: { display: false },
        tooltip: { callbacks: { label: (item) => `疲れ ${Math.round(item.parsed.y)}` } },
      },
      scales: {
        x: {
          grid: { display: false },
          ticks: { color: "#81818a", maxRotation: 0, autoSkip: false, callback: (_, index) => tickLabels.get(index) || "" },
          border: { color: "#dedee5" },
        },
        y: {
          min: 0,
          max: 100,
          ticks: { stepSize: 50, color: "#81818a", padding: 8 },
          grid: { color: "#ededf1" },
          border: { display: false },
        },
      },
    },
    plugins: [chartBands],
  });
}
