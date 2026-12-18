// 画面の入り口。状態（store.js）が変わるたびに、部品を描き直す。
// 部品は「データを受け取って描くだけ」。ボタンが押されたら store の actions を呼ぶ。

import { actions, subscribe } from "./store.js";
import { MOCK, WEB, setWebNow } from "./api.js";
import { renderStatusMessage } from "./components/StatusMessage.js";
import { renderScoreCard } from "./components/ScoreCard.js";
import { renderTodayChart } from "./components/TodayChart.js";
import { renderSuggestionCard } from "./components/SuggestionCard.js";
import { renderRulerView } from "./components/RulerView.js";

const $ = (id) => document.getElementById(id);

function render(state) {
  $("home").hidden = state.view !== "home";
  $("ruler").hidden = state.view !== "ruler";
  $("loading").hidden = !state.loading;
  $("pause").hidden = state.view !== "home";
  $("pause").textContent = state.status && !state.status.recording ? "再開" : "一時停止";

  renderStatusMessage($("status-message"), state);
  if (state.view === "home") {
    renderScoreCard($("score-card"), state, () => actions.setView("ruler"));
    renderTodayChart($("today-chart"), state);
    renderSuggestionCard($("suggestion-card"), state, () => actions.openAssignment());
  } else {
    renderRulerView($("ruler"), state, () => actions.setView("home"));
  }
}

// ?mock=1 のときは、本物の記録ではないことが一目でわかるように帯を出す
if (MOCK) {
  const tag = document.createElement("p");
  tag.className = "panel__mock";
  // 体験モード（#53。.app で「体験モードで見る」を選んだとき）は、審査員にもわかる言葉にする
  const trial = new URLSearchParams(location.search).get("trial") === "1";
  tag.textContent = WEB ? "体験版：仮のデータです（何も記録していません）"
    : trial ? "体験モード：仮のデータです" : "仮のデータで表示中（?mock=1）";
  document.querySelector(".panel").prepend(tag);
  // Web の体験版は、ページの中の決まった大きさの枠に入れるので、すき間をつめてスクロールしなくていいようにする
  if (WEB) document.querySelector(".panel").classList.add("panel--web");
}

// Web の体験版（site/）：ページから今の段階が送られてきたら、画面を変える。同じサイトから来たものだけ受け取る
if (WEB) {
  window.addEventListener("message", (e) => {
    if (e.origin !== location.origin || !e.data || e.data.type !== "mimamorin-now") return;
    setWebNow(e.data.now);
    actions.refresh();
  });
}

$("pause").onclick = () => actions.togglePause();
subscribe(render);
actions.start();
