// 今の提案と、開いたときの詳細・「やってみる」記録（#16）
import { esc } from "./util.js";

// 〆切までの残り時間（1時間より短ければ分、2日以上なら日）
export function timeLeftText(hoursLeft) {
  if (hoursLeft < 1) return `あと${Math.max(1, Math.round(hoursLeft * 60))}分`;
  if (hoursLeft < 48) return `あと${Math.floor(hoursLeft)}時間`;
  return `あと${Math.floor(hoursLeft / 24)}日`;
}

// クラスルームの課題（#36）。押すとクラスルームのその課題のページが開く
function assignmentHtml(a) {
  if (!a) return "";
  return `
    <button class="suggestion-card__assignment${a.urgent ? " is-urgent" : ""}" type="button">
      <span class="suggestion-card__assignment-message">${esc(a.message)}</span>
      <span class="suggestion-card__assignment-title">${esc(a.title)}</span>
      <span class="suggestion-card__assignment-meta">${esc(a.course)}・〆切まで${esc(timeLeftText(a.hoursLeft))}</span>
      <span class="suggestion-card__assignment-open">クラスルームで開く ↗</span>
    </button>`;
}

// もうすぐ始まるカレンダーの予定（#37）
function nextEventHtml(e) {
  if (!e) return "";
  return `
    <p class="suggestion-card__event${e.urgent ? " is-urgent" : ""}">
      <span class="suggestion-card__event-title">${esc(e.title)}</span>
      <span class="suggestion-card__event-message">${esc(e.message)}</span>
    </p>`;
}

// props: { suggestion }, onTry: 提案の実行を記録する関数, onOpenAssignment: 課題を開く関数
export function renderSuggestionCard(el, { suggestion }, onTry, onOpenAssignment) {
  el.hidden = !suggestion;
  if (!suggestion) return (el.innerHTML = "");
  el.dataset.kind = suggestion.kind;
  const kinds = { think: "考える作業", move: "手を動かす作業", tidy: "片付ける作業", rest: "休む" };
  const examples = (suggestion.examples || []).map((example) => `<li>${esc(example)}</li>`).join("");
  el.innerHTML = `
    <div class="suggestion-card__copy">
      <p class="suggestion-card__label">今やるなら</p>
      <p class="suggestion-card__title">${esc(kinds[suggestion.kind] || suggestion.title)}</p>
      ${nextEventHtml(suggestion.nextEvent)}
      ${assignmentHtml(suggestion.assignment)}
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
  const assignment = el.querySelector(".suggestion-card__assignment");
  if (assignment && onOpenAssignment) assignment.onclick = onOpenAssignment;
}
