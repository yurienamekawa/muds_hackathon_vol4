// API とのやりとりは全部ここにまとめる（docs/api.md v0.2 の約束どおり）。
// ほかのファイルから fetch を呼ばない（docs/frontend.md の決まり）。
//
// 仮のデータで画面を作るとき：URL の最後に ?mock=1 をつける（例：http://127.0.0.1:8765/ui/?mock=1）
//   ?mock=1&mock_state=learning / pending / paused / offline で、その状態の画面も見られる

const API_BASE = "http://127.0.0.1:8765";
const params = new URLSearchParams(location.search);
export const MOCK = params.get("mock") === "1";
const MOCK_STATE = params.get("mock_state") || "score";
// 体験モード（#53。.app の「体験モードで見る」）：?mock=1&trial=1。今の段階はメニューバーの子に合わせる（/demo/now）
export const TRIAL = MOCK && params.get("trial") === "1";

export class ApiError extends Error {
  constructor(code, message) {
    super(message);
    this.code = code;
  }
}

async function request(method, path, body) {
  if (MOCK) return mock(method, path, body);
  let res;
  try {
    res = await fetch(API_BASE + path, {
      method,
      headers: body ? { "Content-Type": "application/json" } : undefined,
      body: body ? JSON.stringify(body) : undefined,
    });
  } catch (e) {
    throw new ApiError("offline", "本体につながりません。python -m core.main が動いているか確かめてください");
  }
  const data = await res.json().catch(() => null);
  if (!res.ok) {
    const err = (data && data.error) || {};
    throw new ApiError(err.code || "http_" + res.status, err.message || "エラーが起きました");
  }
  return data;
}

// ---------------------------------------------------------------------
// 画面が使う関数（API の JSON を、画面で使いやすい形に変える）
// ---------------------------------------------------------------------
export async function getStatus() {
  const s = await request("GET", "/status");
  return {
    score: s.score,
    level: s.level,
    reason: s.reason,
    topMetric: s.top_metric,
    pending: s.pending,
    // 判定保留のときに代わりに出している段階："last"（前回の段階）／"start"（起動した直後の元気）／null
    held: s.held || null,
    baselineReady: s.baseline_ready,
    updatedMs: s.updated_ms,
    recording: s.recording,
    // 普段を覚えている間だけ（ほかは null）：{ etaMs, minutes, minutesNeeded }
    learning: s.learning
      ? { etaMs: s.learning.eta_ms, minutes: s.learning.minutes, minutesNeeded: s.learning.minutes_needed }
      : null,
  };
}

export async function getHistory(fromMs, toMs) {
  const q = new URLSearchParams();
  if (fromMs != null) q.set("from_ms", fromMs);
  if (toMs != null) q.set("to_ms", toMs);
  const rows = await request("GET", "/history" + (q.toString() ? "?" + q : ""));
  return rows.map((r) => ({ minuteMs: r.minute_ms, score: r.score, level: r.level, pending: r.pending }));
}

export async function getMetrics() {
  const m = await request("GET", "/metrics");
  return {
    minuteMs: m.minute_ms,
    pending: m.pending,
    baselineReady: m.baseline_ready,
    metrics: m.metrics.map((x) => ({ ...x })),
  };
}

// 詳細画面（#17）：疲れ方のタイプ、疲れやすい時間、明日の予測
export async function getDetail() {
  const d = await request("GET", "/detail");
  const t = d.fatigue_type;
  const p = d.peak_hours;
  const f = d.forecast;
  return {
    fatigueType: { status: t.status, metric: t.metric, tiredMinutes: t.tired_minutes, minutesNeeded: t.minutes_needed },
    peakHours: {
      status: p.status, peakHour: p.peak_hour, minutes: p.minutes, minutesNeeded: p.minutes_needed,
      hours: p.hours.map((h) => ({ hour: h.hour, mean: h.mean, level: h.level })),
    },
    forecast: {
      status: f.status, basis: f.basis, weekday: f.weekday, days: f.days, minutes: f.minutes, minutesNeeded: f.minutes_needed,
      threshold: f.threshold, peak: f.peak, restHour: f.rest_hour,
      hours: f.hours.map((h) => ({ hour: h.hour, mean: h.mean, low: h.low, high: h.high })),
      // 明日のカレンダーの予定（#37）：[{ label, kind, startHour, endHour }]
      events: (f.events || []).map((e) => ({ label: e.label, kind: e.kind, startHour: e.start_hour, endHour: e.end_hour })),
    },
  };
}

// 記録が止まっていた時間（休憩）。今日のグラフの「休憩」の線に使う
export async function getBreaks(fromMs, toMs) {
  const q = new URLSearchParams({ from_ms: fromMs, to_ms: toMs });
  const rows = await request("GET", "/breaks?" + q);
  return rows.map((r) => ({ startMs: r.start_ms, endMs: r.end_ms, reason: r.reason }));
}

export async function getSuggestion() {
  const r = await request("GET", "/suggestion");
  const s = r.suggestion; // null のこともある
  if (!s) return s;
  // クラスルームの課題（#36）。ないときは null
  const a = s.assignment;
  const e = s.next_event; // もうすぐ始まるカレンダーの予定（#37）。ないときは null
  return {
    ...s,
    assignment: a ? {
      id: a.id, title: a.title, course: a.course, dueMs: a.due_ms, hoursLeft: a.hours_left,
      urgent: a.urgent, message: a.message,
    } : null,
    nextEvent: e ? {
      id: e.id, title: e.title, startMs: e.start_ms, minutesLeft: e.minutes_left, urgent: e.urgent, message: e.message,
    } : null,
  };
}

// 課題のクラスルームのページを開く（本体がいつものブラウザで開く）
export async function openAssignment(id) {
  return request("POST", "/assignments/open", { id });
}

export async function trySuggestion(id) {
  return request("POST", "/suggestion/try", { id });
}

// 自己申告（#5）：fatigue は 0〜100 の整数（頭の疲れ）
export async function postSelfReport({ promptMs, fatigue, answerMs }) {
  return request("POST", "/self-report", {
    prompt_ms: promptMs, response: "answered", fatigue, answer_ms: answerMs,
  });
}

export async function pauseRecording() {
  return request("POST", "/recording/pause");
}

export async function resumeRecording() {
  return request("POST", "/recording/resume");
}

// ---------------------------------------------------------------------
// 仮のデータ（docs/api.md の例）。?mock=1 のときだけ使う
// ---------------------------------------------------------------------
const MIN = 60_000;
let mockRecording = true;

// 体験モードのとき、メニューバーの子と同じ段階・スコア・提案（/demo/now）を仮のデータに上書きする
async function trialMock(method, path, body) {
  const data = await mockBase(method, path, body);
  const base = path.split("?")[0];
  // 「詳しく見る」の明日の予測に、カレンダーの予定（授業・ゼミ・バイト）は出さない（審査員はカレンダーをつなげないため）
  if (base === "/detail") return { ...data, forecast: { ...data.forecast, events: [] } };
  if (!["/status", "/suggestion", "/history"].includes(base)) return data;
  let now;
  try {
    now = await (await fetch("/demo/now", { cache: "no-store" })).json();
  } catch (e) {
    return data;                    // 取れなければ、いつもの仮のデータのまま
  }
  if (base === "/status") return { ...data, score: now.score, level: now.level, reason: now.reason };
  if (base === "/suggestion") return { level: now.level, suggestion: now.suggestion };
  // 今日の推移：形はそのままで、最後が今の子のスコアになるように全体を伸び縮みさせる
  if (!data.length) return data;
  const levels = ["calm", "slightly_tired", "tired", "very_tired", "exhausted"];
  const ratio = now.score / (data[data.length - 1].score || 1);
  return data.map((row, i) => {
    const score = i === data.length - 1 ? now.score : Math.max(0, Math.min(100, Math.round(row.score * ratio)));
    return { ...row, score, level: i === data.length - 1 ? now.level : levels[Math.min(4, Math.floor(score / 20))] };
  });
}

function mock(method, path, body) {
  return TRIAL ? trialMock(method, path, body) : mockBase(method, path, body);
}

function mockBase(method, path, body) {
  const now = Date.now();
  const base = path.split("?")[0];
  if (MOCK_STATE === "offline") return Promise.reject(new ApiError("offline", "本体につながりません（仮のデータ）"));
  if (base === "/recording/pause") { mockRecording = false; return Promise.resolve({ ok: true, recording: false }); }
  if (base === "/recording/resume") { mockRecording = true; return Promise.resolve({ ok: true, recording: true }); }
  if (base === "/suggestion/try") return Promise.resolve({ ok: true, id: body.id });
  if (base === "/assignments/open") {
    console.log("[mock] クラスルームを開く", body);
    return Promise.resolve({ ok: true, id: body.id });
  }
  if (base === "/self-report") {
    console.log("[mock] 自己申告", body);
    return Promise.resolve({ ok: true, id: 1 });
  }

  const ready = MOCK_STATE !== "learning";
  const pending = MOCK_STATE === "pending";
  const hasScore = ready && !pending;
  if (base === "/status") {
    return Promise.resolve({
      score: hasScore ? 54 : null,
      level: hasScore ? "tired" : null,
      reason: hasScore ? "普段より打ち間違いが多め" : null,
      top_metric: hasScore ? "delete_rate" : null,
      pending,
      baseline_ready: ready,
      updated_ms: now - (now % MIN),
      recording: MOCK_STATE !== "paused" && mockRecording,
      learning: ready ? null : { eta_ms: now + 3 * 60 * MIN, minutes: 95, minutes_needed: 120 },
    });
  }
  if (base === "/history") {
    if (!ready) return Promise.resolve([]);
    const nineToday = new Date(now);
    nineToday.setHours(9, 0, 0, 0);
    const start = nineToday.getTime() < now ? nineToday.getTime() : now - 3 * 60 * MIN;
    const rows = [];
    for (let t = start; t < now; t += 20 * MIN) {
      const x = (t - start) / (now - start);
      const score = Math.round(20 + 34 * x + Math.sin(x * 16) * 4);
      const level = ["calm", "slightly_tired", "tired", "very_tired", "exhausted"][Math.min(4, Math.floor(score / 20))];
      rows.push({ minute_ms: t, score, level, pending: false });
    }
    rows.push({ minute_ms: now, score: 54, level: "tired", pending: false });
    return Promise.resolve(rows);
  }
  if (base === "/metrics") {
    const m = (metric, value, median, mad) => ({
      metric, value, median: ready ? median : null, mad: ready ? mad : null,
      low: ready ? median - mad : null, high: ready ? median + mad : null,
      z: ready ? Math.round(((value - median) / mad) * 1000) / 1000 : null,
    });
    return Promise.resolve({
      minute_ms: now - (now % MIN), pending, baseline_ready: ready,
      metrics: [
        m("delete_rate", 0.12, 0.08, 0.02),
        m("iki_median_ms", 250, 240, 20),
        m("iki_iqr_ms", 140, 110, 15),
        m("hold_median_ms", 98, 90, 6),
        m("long_pause_count", 6, 4, 1.5),
        m("app_switch_count", 9, 10, 4),
      ],
    });
  }
  if (base === "/breaks") {
    if (!ready) return Promise.resolve([]);
    const noon = new Date(now);
    noon.setHours(12, 0, 0, 0);
    const start = noon.getTime() < now - 30 * MIN ? noon.getTime() : now - 90 * MIN;
    return Promise.resolve([{ start_ms: start, end_ms: start + 40 * MIN, reason: "sleep" }]);
  }
  if (base === "/detail") {
    // 画面のデザインの見本の値（ゆめかさんのパネル #38）
    const forecast = [22, 30, 39, 43, 36, 44, 54, 63, 72, 67, 55, 49, 42];
    const peaks = [0, 0, 1, 1, 0, 2, 3, 3, 2, 1, 1, 2];
    const tomorrow = new Date(now).getDay();    // 明日の曜日（0 = 月曜）。getDay は今日（0 = 日曜）
    return Promise.resolve({
      fatigue_type: ready
        ? { status: "ready", metric: "delete_rate", tired_minutes: 64, minutes_needed: 30, z: {} }
        : { status: "learning", metric: null, tired_minutes: 0, minutes_needed: 30, z: {} },
      peak_hours: {
        status: ready ? "ready" : "learning", peak_hour: ready ? 15 : null, minutes: ready ? 900 : 20, minutes_needed: 60,
        hours: peaks.map((level, i) => ({ hour: 9 + i, mean: null, minutes: 0, level: ready ? level : 0 })),
      },
      forecast: {
        status: ready ? "ready" : "learning", basis: ready ? "weekday" : null, date: "", weekday: tomorrow, days: ready ? 3 : 0,
        minutes: ready ? 900 : 0, minutes_needed: 60, threshold: 60,
        hours: forecast.map((v, i) => ({ hour: 9 + i, mean: ready ? v : null, low: ready ? v - 5 : null, high: ready ? v + 7 : null })),
        peak: ready ? { hour: 17, score: 72 } : null,
        rest_hour: ready ? 15 : null,
        events: ready ? [
          { label: "授業", kind: "class", start_hour: 10, end_hour: 13 },
          { label: "ゼミ", kind: "seminar", start_hour: 14, end_hour: 16 },
          { label: "バイト", kind: "work", start_hour: 17, end_hour: 20 },
        ] : [],
      },
    });
  }
  if (base === "/suggestion") {
    return Promise.resolve({
      level: hasScore ? "very_tired" : null,
      suggestion: hasScore ? {
        id: 12, kind: "move", level: "tired", shown_ms: now - 3 * MIN, tried: false,
        title: "手を動かす作業", detail: "手を動かすと進めやすい、小さな作業をひとつ選びましょう",
        examples: ["資料の見出しを整える", "文書の下書きを進める", "机の上を片付ける"],
        assignment: {
          id: "d1", title: "レポート第3回（回帰分析）", course: "統計学Ⅱ", due_ms: now + 5 * 60 * MIN,
          hours_left: 5, urgent: true, link: "https://classroom.google.com/",
          message: "〆切が近いです。まずは提出できる形にするところまで進めましょう",
        },
        next_event: {
          id: "e1", title: "ゼミ", start_ms: now + 40 * MIN, minutes_left: 40, urgent: false,
          message: "次の予定まであと40分。それまでに終わる大きさの作業にしましょう",
        },
      } : null,
    });
  }
  return Promise.reject(new ApiError("not_found", "仮のデータにない API です: " + path));
}
