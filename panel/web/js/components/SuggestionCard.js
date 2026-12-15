// 今の提案と、開いたときの詳細・「やってみる」記録（#16）
import { esc } from "./util.js";

// props: { suggestion }, onTry: 提案の実行を記録する関数
export function renderSuggestionCard(el, { suggestion }, onTry) {
  el.hidden = !suggestion;
  if (!suggestion) return (el.innerHTML = "");
  el.dataset.kind = suggestion.kind;
  const kinds = { think: "考える作業", move: "手を動かす作業", tidy: "片付ける作業", rest: "休む" };
  const examples = (suggestion.examples || []).map((example) => `<li>${esc(example)}</li>`).join("");
  el.innerHTML = `
    <div class="suggestion-card__copy">
      <p class="suggestion-card__label">今やるなら</p>
      <p class="suggestion-card__title">${esc(kinds[suggestion.kind] || suggestion.title)}</p>
      <button class="suggestion-card__more" type="button" aria-expanded="${Boolean(suggestion.tried)}">（提案する内容を詳しく）</button>
      <div class="suggestion-card__expanded" ${suggestion.tried ? "" : "hidden"}>
        <p class="suggestion-card__detail">${esc(suggestion.detail)}</p>
        ${examples ? `<ul class="suggestion-card__examples">${examples}</ul>` : ""}
        <button class="suggestion-card__try" type="button" ${suggestion.tried ? "disabled" : ""}>
          ${suggestion.tried ? "記録しました" : "やってみる"}
        </button>
      </div>
    </div>
  `;
  const more = el.querySelector(".suggestion-card__more");
  const expanded = el.querySelector(".suggestion-card__expanded");
  more.onclick = () => {
    expanded.hidden = !expanded.hidden;
    more.setAttribute("aria-expanded", String(!expanded.hidden));
  };
  el.querySelector(".suggestion-card__try").onclick = onTry;
}
