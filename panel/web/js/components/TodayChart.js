// 今日のスコアの推移（#16）
import { hhmm } from "../format.js";

let chart = null;
let animated = false;   // 一度描いたら、次からはアニメーションしない

const HOUR_MS = 60 * 60 * 1000;
const TICK_EVERY_HOURS = 3;          // 時刻の目盛りは、時計の3時間おき（0:00, 3:00, 6:00 …）
const LINE_BREAK_MS = 5 * 60 * 1000; // 点と点がこれ以上あいていたら、線をつなげない（記録のない時間）

const chartBands = {
  id: "fatigueBands",
  beforeDraw(instance) {
    const { chartArea, scales } = instance;
    const y = scales.y;
    const { left, right } = chartArea;
    const bands = [
      [70, 100, "rgba(204, 133, 148, 0.08)"],
      [40, 70, "rgba(219, 175, 71, 0.09)"],
      [0, 40, "rgba(146, 181, 155, 0.08)"],
    ];
    const ctx = instance.ctx;
    ctx.save();
    for (const [low, high, color] of bands) {
      ctx.fillStyle = color;
      ctx.fillRect(left, y.getPixelForValue(high), right - left, y.getPixelForValue(low) - y.getPixelForValue(high));
    }
    ctx.restore();
  },
  // 休憩・記録のない時間（線が切れているところ）は、前後の点を細い灰色の点線でつなぐ（文字や帯は出さない）
  afterDatasetsDraw(instance) {
    const { scales } = instance;
    const pts = instance.data.datasets[0].data;
    const ctx = instance.ctx;
    ctx.save();
    ctx.strokeStyle = "#9b9e88";
    ctx.lineWidth = 1.5;
    ctx.setLineDash([3, 4]);
    let p = null;          // 線が切れる直前の点
    let cut = false;       // そのあとに切れ目（null）があったか
    for (const n of pts) {
      if (n.y == null) { cut = p != null; continue; }
      if (!cut) { p = n; continue; }
      ctx.beginPath();
      ctx.moveTo(scales.x.getPixelForValue(p.x), scales.y.getPixelForValue(p.y));
      ctx.lineTo(scales.x.getPixelForValue(n.x), scales.y.getPixelForValue(n.y));
      ctx.stroke();
      p = n;
      cut = false;
    }
    ctx.restore();
  },
};

// グラフの点。記録のない時間（点と点が LINE_BREAK_MS 以上あく）には null をはさんで、線をつなげない
export function linePoints(rows) {
  const out = [];
  rows.forEach((row, i) => {
    if (i > 0 && row.minuteMs - rows[i - 1].minuteMs >= LINE_BREAK_MS) out.push({ x: row.minuteMs - 1, y: null });
    out.push({ x: row.minuteMs, y: row.score });
  });
  return out;
}

// props: { history }  history: [{ minuteMs, score }]（score が null の点は線を切る）
//   休憩は、線が切れているところ（点と点が5分以上あく）を点線でつないで表す
export function renderTodayChart(el, { history }) {
  const rows = history || [];
  const points = rows.filter((row) => row.score != null);
  chart?.destroy();
  chart = null;
  el.hidden = false;
  if (points.length < 2) {
    // まだ点が少ないとき（使い始めた直後など）も、枠は出しておく（12/19。グラフが抜けて見えないように）
    animated = false;
    el.innerHTML = `
      <p class="today-chart__title">今日の推移</p>
      <div class="today-chart__plot today-chart__empty"><p>使っていると、ここに今日の疲れの変化が出ます</p></div>`;
    return;
  }

  el.innerHTML = `
    <p class="today-chart__title">今日の推移</p>
    <div class="today-chart__plot"><canvas aria-label="今日のスコアの推移" role="img"></canvas></div>`;

  // 横軸は本当の時刻（記録のない夜や休憩は、その長さのまま空く）。左端は今日の0時
  const day = new Date(rows[0].minuteMs);
  day.setHours(0, 0, 0, 0);
  const fromMs = day.getTime();
  const toMs = rows[rows.length - 1].minuteMs;
  const line = linePoints(rows);
  const lastX = line[line.length - 1].x;

  const ctx = el.querySelector("canvas");
  chart = new globalThis.Chart(ctx, {
    type: "line",
    data: {
      datasets: [{
        data: line,
        borderColor: "#245844",
        backgroundColor: "rgba(36, 88, 68, 0.10)",
        borderWidth: 2.5,
        pointRadius: (point) => point.raw && point.raw.x === lastX ? 4 : 0,
        pointHoverRadius: 4,
        pointBackgroundColor: "#245844",
        pointBorderColor: "#fff",
        pointBorderWidth: 2,
        fill: "origin",
        tension: 0.32,
        spanGaps: false,
        clip: 8,                       // 右端の「今」の点が切れないように
      }],
    },
    options: {
      responsive: true,
      maintainAspectRatio: false,
      animation: animated ? false : { duration: 250 }, // 動くのは最初の1回だけ（読み直しのたびにぽよっと動かない）
      plugins: {
        legend: { display: false },
        tooltip: { callbacks: {
          title: (items) => hhmm(items[0].parsed.x),
          label: (item) => `疲れ ${Math.round(item.parsed.y)}`,
        } },
      },
      scales: {
        x: {
          type: "linear",
          min: fromMs,
          max: toMs,
          grid: { display: false },
          // 0時から3時間おき。右端だけは「今」
          afterBuildTicks: (axis) => {
            const ticks = [];
            for (let t = fromMs; t < toMs - 2 * HOUR_MS; t += TICK_EVERY_HOURS * HOUR_MS) ticks.push({ value: t });
            ticks.push({ value: toMs });
            axis.ticks = ticks;
          },
          ticks: {
            color: "#52695c", maxRotation: 0, autoSkip: false,
            callback: (value) => (value === toMs ? "今" : hhmm(value).replace(/^0/, "")),
          },
          border: { color: "#e2dfcf" },
        },
        y: {
          min: 0,
          max: 100,
          ticks: { stepSize: 50, color: "#52695c", padding: 8 },
          grid: { color: "#efeadd" },
          border: { display: false },
        },
      },
    },
    plugins: [chartBands],
  });
  animated = true;
}
