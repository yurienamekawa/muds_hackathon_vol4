// 画面の状態は、この1つのオブジェクトにまとめる（docs/frontend.md の決まり）。
// 状態が変わったら subscribe した関数（main.js の render）が呼ばれ、画面を描き直す（状態 → 描画の一方向）。
// 部品はここを直接書きかえず、ボタンが押されたら下の actions の関数を呼ぶ。

import * as api from "./api.js";

const REFRESH_MS = 30_000; // 開いている間、30秒ごとに取り直す（docs/api.md）

export const state = {
  view: "home",          // home（最初の画面）／ruler（ものさし）
  loading: true,
  error: null,           // { code, message }。本体につながらないときなど
  status: null,          // getStatus() の結果
  history: [],           // getHistory() の結果（今日の推移）
  detail: null,          // getDetail() の結果（詳細画面：タイプ、疲れやすい時間、明日の予測）
  breaks: [],            // getBreaks() の結果（今日の休憩）
  suggestion: null,      // getSuggestion() の結果（null のこともある）
};

const listeners = new Set();

export function subscribe(fn) {
  listeners.add(fn);
  fn(state);
  return () => listeners.delete(fn);
}

function set(patch) {
  Object.assign(state, patch);
  listeners.forEach((fn) => fn(state));
}

function startOfTodayMs() {
  const d = new Date();
  d.setHours(0, 0, 0, 0); // 日本時間の0時（パソコンの時計に合わせる）
  return d.getTime();
}

// ---------------------------------------------------------------------
// actions：部品のボタンや main.js から呼ぶ
// ---------------------------------------------------------------------
export const actions = {
  async refresh() {
    try {
      const [status, history, suggestion, breaks] = await Promise.all([
        api.getStatus(),
        api.getHistory(startOfTodayMs(), Date.now()),
        api.getSuggestion(),
        api.getBreaks(startOfTodayMs(), Date.now()),
      ]);
      const detail = state.view === "ruler" ? await api.getDetail() : state.detail;
      set({ loading: false, error: null, status, history, suggestion, breaks, detail });
    } catch (e) {
      set({ loading: false, error: { code: e.code || "error", message: e.message } });
    }
  },

  async setView(view) {
    set({ view });
    if (view === "ruler") {
      try {
        set({ detail: await api.getDetail() });
      } catch (e) {
        set({ error: { code: e.code || "error", message: e.message } });
      }
    }
  },

  async trySuggestion() {
    const s = state.suggestion;
    if (!s || s.tried) return;
    try {
      await api.trySuggestion(s.id);
      set({ suggestion: { ...s, tried: true } });
    } catch (e) {
      set({ error: { code: e.code || "error", message: e.message } });
    }
  },

  async openAssignment() {
    const a = state.suggestion && state.suggestion.assignment;
    if (!a) return;
    try {
      await api.openAssignment(a.id);
    } catch (e) {
      set({ error: { code: e.code || "error", message: e.message } });
    }
  },

  async togglePause() {
    try {
      if (state.status && state.status.recording) await api.pauseRecording();
      else await api.resumeRecording();
      await actions.refresh();
    } catch (e) {
      set({ error: { code: e.code || "error", message: e.message } });
    }
  },

  start() {
    actions.refresh();
    // 体験モードはメニューバーの子が8秒ごとに変わるので、パネルも4秒ごとに追いかける
    setInterval(actions.refresh, api.TRIAL ? 4_000 : REFRESH_MS);
  },
};
