// 今のスコアと段階（#16）
import { esc } from "./util.js";
import { hhmm, levelLabel } from "../format.js";

// props: { status }, onOpen: 詳細画面を開く関数
export function renderScoreCard(el, { status }, onOpen) {
  const has = status && status.score != null;
  el.hidden = !has;
  if (!has) return (el.innerHTML = "");
  el.dataset.level = status.level;
  el.innerHTML = `
    <div class="score-card__head">
      <p class="score-card__label">いまの疲れ具合</p>
      <p class="score-card__time">${esc(hhmm(status.updatedMs))} 更新</p>
    </div>
    <div class="score-card__bottom">
      <p class="score-card__level">${esc(levelLabel(status.level))}</p>
      <button class="score-card__details" type="button">詳しく見る ›</button>
    </div>`;
  el.querySelector(".score-card__details").onclick = onOpen;
}
