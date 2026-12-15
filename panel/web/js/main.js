// 画面の入り口。状態（store.js）が変わるたびに、部品を描き直す。
// 部品は「データを受け取って描くだけ」。ボタンが押されたら store の actions を呼ぶ。

import { actions, subscribe } from "./store.js";
import { MOCK } from "./api.js";
import { renderStatusMessage } from "./components/StatusMessage.js";
import { renderScoreCard } from "./components/ScoreCard.js";
import { renderReasonButton } from "./components/ReasonButton.js";
import { renderTodayChart } from "./components/TodayChart.js";
import { renderSuggestionCard } from "./components/SuggestionCard.js";
import { renderRulerView } from "./components/RulerView.js";

const $ = (id) => document.getElementById(id);

function render(state) {
  $("home").hidden = state.view !== "home";
  $("ruler").hidden = state.view !== "ruler";
  $("loading").hidden = !state.loading;
  $("pause").textContent = state.status && !state.status.recording ? "再開" : "一時停止";

  renderStatusMessage($("status-message"), state);
  if (state.view === "home") {
    renderScoreCard($("score-card"), state);
    renderReasonButton($("reason-button"), state, () => actions.setView("ruler"));
    renderTodayChart($("today-chart"), state);
    renderSuggestionCard($("suggestion-card"), state, () => actions.trySuggestion());
  } else {
    renderRulerView($("ruler"), state, () => actions.setView("home"));
  }
}

// ?mock=1 のときは、本物の記録ではないことが一目でわかるように帯を出す
if (MOCK) {
  const tag = document.createElement("p");
  tag.className = "panel__mock";
  tag.textContent = "仮のデータで表示中（?mock=1）";
  document.querySelector(".panel").prepend(tag);
}

$("pause").onclick = () => actions.togglePause();
subscribe(render);
actions.start();
