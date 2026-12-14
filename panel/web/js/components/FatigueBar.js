// 自己申告のバー（#5）：「今、どれくらい頭が疲れていますか」を 0〜100 で答える（VAS）
//   ・目盛りなし、数字なし。両端に言葉だけ
//   ・つまみは左端（0）から始める
//   ・一度つまみを動かすまで「答える」は押せない（うっかり 0 を防ぐ）
//   ・保存するのは、つまみの位置を 0〜100 の整数にした値
import { esc } from "./util.js";

export const QUESTION = "今、どれくらい頭が疲れていますか";
export const LEFT_LABEL = "まったく疲れていない";
export const RIGHT_LABEL = "これ以上ないほど疲れている";

// onAnswer(fatigue) は「答える」を押したときに呼ばれる（Promise を返してよい）
export function renderFatigueBar(el, onAnswer) {
  el.innerHTML = `
    <p class="fatigue-bar__question">${esc(QUESTION)}</p>
    <input class="fatigue-bar__range" type="range" min="0" max="100" step="1" value="0"
           aria-label="${esc(QUESTION)}" aria-valuetext="未回答">
    <div class="fatigue-bar__labels">
      <span>${esc(LEFT_LABEL)}</span><span>${esc(RIGHT_LABEL)}</span>
    </div>
    <button class="fatigue-bar__answer" type="button" disabled>答える</button>
    <p class="fatigue-bar__hint">つまみを動かすと答えられます</p>
    <p class="fatigue-bar__done" hidden>ありがとう。記録しました</p>`;

  const range = el.querySelector(".fatigue-bar__range");
  const button = el.querySelector(".fatigue-bar__answer");
  const hint = el.querySelector(".fatigue-bar__hint");
  const done = el.querySelector(".fatigue-bar__done");

  const touched = () => {
    el.classList.add("fatigue-bar--touched");
    button.disabled = false;
    hint.hidden = true;
    range.setAttribute("aria-valuetext", "回答中"); // 読み上げでも数字は出さない
  };
  // つまみに触った・動かした・キーで動かした、のどれかで答えられるようにする（0 のままでも答えられる）
  range.addEventListener("input", touched);
  range.addEventListener("pointerdown", touched);
  range.addEventListener("keydown", touched);

  button.addEventListener("click", async () => {
    button.disabled = true;
    range.disabled = true;
    try {
      await onAnswer(Math.round(Number(range.value)));
      done.hidden = false;
      button.hidden = true;
    } catch (e) {
      done.hidden = false;
      done.textContent = "保存できませんでした：" + e.message;
      button.disabled = false;
      range.disabled = false;
    }
  });
}
