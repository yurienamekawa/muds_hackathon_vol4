// 一番の理由を1行で出し、押すとものさしの画面へ（#16 → #17）
import { esc } from "./util.js";

// props: { status }, onOpen: 押されたときに呼ぶ関数（store の actions）
// 普段を覚えている間は、理由の代わりに「今の打ち方」を見るボタンにする（#8 の値は記録してすぐ出るので）
export function renderReasonButton(el, { status }, onOpen) {
  const reason = status && status.score != null ? status.reason : null;
  const learning = status && status.recording && !status.baselineReady;
  const text = reason || (learning ? "今の打ち方を見る" : null);
  el.hidden = !text;
  el.innerHTML = text
    ? `<button class="reason-button__button" type="button"><span class="reason-button__text">${esc(text)}</span><span class="reason-button__more">詳しく見る ›</span></button>`
    : "";
  const btn = el.querySelector("button");
  if (btn) btn.onclick = onOpen;
}
