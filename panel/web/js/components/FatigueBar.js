export const QUESTION = "今日の疲れ度合い";
const labels = ["すっきり", "少し疲れ", "ふつう", "やや疲れ", "くたくた"];

export function renderFatigueBar(el, onAnswer) {
  el.innerHTML = `
    <header><h1>${QUESTION}</h1><span class="streak" hidden></span></header>
    <p>今日も1日お疲れ様です。今の疲れはどれくらい？</p>
    <input type="range" min="0" max="100" step="1" value="30"
           aria-label="今の疲れ度合い（0〜100）" aria-describedby="hint">
    <div class="scale">${labels.map((name, i) =>
      `<span><b>${i * 25}</b>${name}</span>`).join("")}</div>
    <p id="hint" role="status">つまみを動かして、今の状態を選んでください</p>
    <button type="button" disabled>記録する</button>`;

  const range = el.querySelector("input");
  const button = el.querySelector("button");
  const hint = el.querySelector("#hint");
  const badge = el.querySelector(".streak");
  if (!new URLSearchParams(location.search).has("mock")) {
    fetch("/self-report/streak").then(r => r.ok ? r.json() : null).then(data => {
      if (data?.days > 0) {
        badge.textContent = `✨ ${data.days}日連続記録中`;
        badge.hidden = false;
      }
    }).catch(() => {}); // 履歴を取得できなくても回答はできる
  }

  function select() {
    const value = range.valueAsNumber;
    hint.textContent = `${value}　${labels[Math.round(value / 25)]}`;
    range.setAttribute("aria-valuetext", hint.textContent);
    button.disabled = false;
  }
  range.addEventListener("input", select);
  range.addEventListener("click", select);
  button.addEventListener("click", async () => {
    button.disabled = range.disabled = true;
    hint.textContent = "記録しています…";
    try {
      await onAnswer(range.valueAsNumber);
      hint.textContent = "ありがとう。記録しました";
      button.hidden = badge.hidden = true;
    } catch {
      hint.textContent = "保存できませんでした。もう一度お試しください";
      button.disabled = range.disabled = false;
    }
  });
}
