// 一番の理由を1行で出し、押すとものさしの画面へ（#16 → #17）
import { esc } from "./util.js";

// props: { status }, onOpen: 押されたときに呼ぶ関数（store の actions）
export function renderReasonButton(el, { status }, onOpen) {
  const reason = status && status.score != null ? status.reason : null;
  el.hidden = !reason;
  el.innerHTML = reason
    ? `<button class="reason-button__button" type="button"><span class="reason-button__text">${esc(reason)}</span><span class="reason-button__more">詳しく見る ›</span></button>`
    : "";
  const btn = el.querySelector("button");
  if (btn) btn.onclick = onOpen;
}
