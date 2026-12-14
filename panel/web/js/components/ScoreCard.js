// 今のスコアと段階（#16）
import { esc } from "./util.js";
import { hhmm, levelLabel, scoreText } from "../format.js";

// props: { status }
export function renderScoreCard(el, { status }) {
  const has = status && status.score != null;
  el.hidden = !has;
  if (!has) return (el.innerHTML = "");
  el.dataset.level = status.level;
  el.innerHTML = `
    <p class="score-card__label">今の疲れ</p>
    <p class="score-card__value">${esc(scoreText(status.score))}</p>
    <p class="score-card__level">${esc(levelLabel(status.level))}</p>
    <p class="score-card__time">${esc(hhmm(status.updatedMs))} 時点</p>`;
}
