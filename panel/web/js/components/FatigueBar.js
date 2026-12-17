export const QUESTION = "今の疲れ度合い";

export function renderFatigueBar(el, onAnswer) {
  el.innerHTML = `
    <header><h1>${QUESTION}</h1><span class="streak" hidden></span></header>
    <p>今の疲れはどれくらい？</p>
    <input type="range" min="0" max="100" step="1" value="0"
           aria-label="今の疲れ度合い（0〜100）" aria-valuetext="未回答" aria-describedby="hint">
    <div class="scale"><b>0</b><b>100</b></div>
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

  // 初期位置をクリックしただけでは有効にしない。動かしてから0に戻すことはできる。
  range.addEventListener("input", () => {
    hint.textContent = "選べたら「記録する」を押してください";
    range.setAttribute("aria-valuetext", "選択済み");
    button.disabled = false;
  });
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
