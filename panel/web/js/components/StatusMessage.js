// スコアが出ないとき（本体につながらない・一時停止・普段を覚えている・判定保留）の案内
import { esc } from "./util.js";
import { learningText } from "../format.js";

// props: { error, status }。出すものがなければ空にする
export function renderStatusMessage(el, { error, status }) {
  let title = "", body = "";
  if (error && error.code === "offline") {
    title = "本体が動いていません";
    body = "ターミナルで python -m core.main を起動してください";
  } else if (error) {
    title = "エラーが起きました";
    body = error.message;
  } else if (status && !status.recording) {
    title = "一時停止中";
    body = "記録を止めています";
  } else if (status && !status.baselineReady) {
    title = "普段を覚えています";
    body = learningText(status.learning);
  } else if (status && status.pending && !status.held) {
    title = "判定保留";
    body = "打鍵が少ないので、もう少し使うとスコアが出ます";
  }
  el.hidden = !title;
  el.innerHTML = title
    ? `<p class="status-message__title">${esc(title)}</p><p class="status-message__body">${esc(body)}</p>`
    : "";
}
