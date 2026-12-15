// API とのやりとりは全部ここにまとめる（docs/api.md v0.2 の約束どおり）。
// ほかのファイルから fetch を呼ばない（docs/frontend.md の決まり）。
//
// 仮のデータで画面を作るとき：URL の最後に ?mock=1 をつける（例：http://127.0.0.1:8765/ui/?mock=1）
//   ?mock=1&mock_state=learning / pending / paused / offline で、その状態の画面も見られる

const API_BASE = "http://127.0.0.1:8765";
const params = new URLSearchParams(location.search);
export const MOCK = params.get("mock") === "1";
const MOCK_STATE = params.get("mock_state") || "score";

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

export async function getSuggestion() {
  const r = await request("GET", "/suggestion");
  return r.suggestion; // null のこともある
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

function mock(method, path, body) {
  const now = Date.now();
  const base = path.split("?")[0];
  if (MOCK_STATE === "offline") return Promise.reject(new ApiError("offline", "本体につながりません（仮のデータ）"));
  if (base === "/recording/pause") { mockRecording = false; return Promise.resolve({ ok: true, recording: false }); }
  if (base === "/recording/resume") { mockRecording = true; return Promise.resolve({ ok: true, recording: true }); }
  if (base === "/suggestion/try") return Promise.resolve({ ok: true, id: body.id });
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
  if (base === "/suggestion") {
    return Promise.resolve({
      level: hasScore ? "very_tired" : null,
      suggestion: hasScore ? {
        id: 12, kind: "move", level: "tired", shown_ms: now - 3 * MIN, tried: false,
        title: "手を動かす作業", detail: "手を動かすと進めやすい、小さな作業をひとつ選びましょう",
        examples: ["資料の見出しを整える", "文書の下書きを進める", "机の上を片付ける"],
      } : null,
    });
  }
  return Promise.reject(new ApiError("not_found", "仮のデータにない API です: " + path));
}
