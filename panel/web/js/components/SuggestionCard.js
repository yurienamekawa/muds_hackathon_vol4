// 今の提案（#16）と、近い予定（#37）・クラスルームの課題（#36）
import { esc } from "./util.js";

// 〆切までの残り時間（1時間より短ければ分、2日以上なら日）
export function timeLeftText(hoursLeft) {
  if (hoursLeft < 1) return `あと${Math.max(1, Math.round(hoursLeft * 60))}分`;
  if (hoursLeft < 48) return `あと${Math.floor(hoursLeft)}時間`;
  return `あと${Math.floor(hoursLeft / 24)}日`;
}

// クラスルームの課題（#36）。押すとクラスルームのその課題のページが開く
//   12/18：文を減らして一画面に収める。「この課題が残っています…」は出さず、授業名と〆切を大きく、課題名は小さく出す
function assignmentHtml(a) {
  if (!a) return "";
  return `
    <button class="suggestion-card__assignment${a.urgent ? " is-urgent" : ""}" type="button"
            aria-label="${esc(`${a.course}の課題「${a.title}」、〆切まで${timeLeftText(a.hoursLeft)}。クラスルームで開く`)}">
      <span class="suggestion-card__assignment-main"><span class="suggestion-card__assignment-course">${esc(a.course)}</span><span class="suggestion-card__assignment-due">〆切まで${esc(timeLeftText(a.hoursLeft))}</span></span>
      <span class="suggestion-card__assignment-title">${esc(a.title)}</span>
      <span class="suggestion-card__assignment-open">クラスルームで開く ↗</span>
    </button>`;
}

// 課題のカードがないとき（12/18）：課題の代わりに、段階ごとの一言を出す。リンクはなし（押しても何も開かない）
//   疲れ・かなり疲れ・限界は、明後日より先の課題を出さない（#63）ので、「今日・明日〆切がないとき」になる
const NO_ASSIGNMENT = {
  calm: "未来創造に取り組む",
  slightly_tired: "課題ぜんぶ片付いてる！ほんとにえらい！",
  tired: "今日・明日〆切の課題はなし！ちゃんと進めててえらい！",
  very_tired: "キリのいいところで休憩しよう",
  exhausted: "休憩しよう",
};

function noAssignmentHtml(suggestion) {
  const text = NO_ASSIGNMENT[suggestion.level];
  if (suggestion.assignment || !text) return "";
  return `
    <div class="suggestion-card__assignment suggestion-card__idle">
      <span class="suggestion-card__assignment-course">${esc(text)}</span>
    </div>`;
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

// props: { suggestion }, onOpenAssignment: 課題を開く関数
export function renderSuggestionCard(el, { suggestion }, onOpenAssignment) {
  el.hidden = !suggestion;
  if (!suggestion) return (el.innerHTML = "");
  el.dataset.kind = suggestion.kind;
  const kinds = { think: "考える作業", move: "手を動かす作業", tidy: "片付ける作業", rest: "休む" };
  el.innerHTML = `
    <div class="suggestion-card__copy">
      <p class="suggestion-card__head"><span class="suggestion-card__label">今やるなら</span><span class="suggestion-card__title">${esc(kinds[suggestion.kind] || suggestion.title)}</span></p>
      ${nextEventHtml(suggestion.nextEvent)}
      ${assignmentHtml(suggestion.assignment)}
      ${noAssignmentHtml(suggestion)}
    </div>
  `;
  const assignment = el.querySelector(".suggestion-card__assignment");
  if (assignment && onOpenAssignment) assignment.onclick = onOpenAssignment;
}
