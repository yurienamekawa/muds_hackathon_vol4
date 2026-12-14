// 今の提案と「やってみる」ボタン（#16）
import { esc } from "./util.js";

// props: { suggestion }, onTry: 「やってみる」を押したときに呼ぶ関数
export function renderSuggestionCard(el, { suggestion }, onTry) {
  el.hidden = !suggestion;
  if (!suggestion) return (el.innerHTML = "");
  el.dataset.kind = suggestion.kind;
  const examples = (suggestion.examples || []).map((e) => `<li>${esc(e)}</li>`).join("");
  el.innerHTML = `
    <p class="suggestion-card__label">今やるとよいこと</p>
    <p class="suggestion-card__title">${esc(suggestion.title)}</p>
    <p class="suggestion-card__detail">${esc(suggestion.detail)}</p>
    ${examples ? `<ul class="suggestion-card__examples">${examples}</ul>` : ""}
    <button class="suggestion-card__try" type="button" ${suggestion.tried ? "disabled" : ""}>
      ${suggestion.tried ? "やってみる ✓" : "やってみる"}
    </button>`;
  el.querySelector("button").onclick = onTry;
}
