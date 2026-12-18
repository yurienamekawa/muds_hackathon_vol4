// 体験版：みまもりん（仮）が8秒ごとに疲れていく様子を見せる。スライドの切り替えもここ。
// 数字はすべてダミー。キーボードやマウスの操作は何も読まないし、どこにも送らない。
//
// パネルは本物の panel/web を、体験モード（?mock=1&trial=1&web=1）で動かす。
// 段階ごとのスコア・理由・提案・課題は data/levels.json（.app の体験モードと同じ言葉。
// scripts/make_site_levels.py で作る）から取って、段階が変わるたびにパネルへ渡す。
{
  // ダウンロードの zip の場所（Google ドライブ。「リンクを知っている全員」が見られる）。空のときは「準備中」と出る
  const DOWNLOAD_URL = "https://drive.google.com/file/d/1i6BMTZnmq7SKdNSqy_hDeptB-Ysrqb71/view?usp=sharing";

  const STAGE_MS = 8000;   // 1段階を見せる時間（.app の体験モードと同じ8秒。menubar/app.py の TRIAL_SWITCH_S）
  // みまもりんの2コマを切り替える間隔（ミリ秒）。疲れるほどゆっくり（menubar/view.py の FRAME_INTERVALS と同じ）
  const FRAME_MS = { calm: 360, slightly_tired: 500, tired: 900, very_tired: 700, exhausted: 1600 };

  // 5段階の名前と、みまもりんのひとこと（スコアなどは data/levels.json で上書きする）
  const LEVELS = [
    { id: "calm", label: "元気", score: 10, bubble: "絶好調！難しいことに挑戦するなら今" },
    { id: "slightly_tired", label: "少し疲れ", score: 30, bubble: "落ち着いてる。まとめる作業にちょうどいい" },
    { id: "tired", label: "疲れ", score: 52, bubble: "ちょっと打ち間違いが増えてきたかも" },
    { id: "very_tired", label: "かなり疲れ", score: 72, bubble: "そろそろ軽い作業で区切りをつけよう" },
    { id: "exhausted", label: "限界", score: 90, bubble: "もう限界…少し画面から離れよう" },
  ];
  // 「疲れやすい時間」の見本（9時〜20時。0〜3 の濃さ。パネルの見本と同じ形）
  const PEAKS = [1, 1, 2, 2, 1, 3, 4, 4, 3, 2, 2, 3];

  const $ = (sel) => document.querySelector(sel);
  const $all = (sel) => Array.from(document.querySelectorAll(sel));
  const panel = $("[data-panel]");
  const reduced = matchMedia("(prefers-reduced-motion: reduce)").matches;

  let nows = null;         // data/levels.json（段階ごとのパネルの中身）
  let index = 0;
  let frame = 0;
  let playing = true;
  let stageTimer = null;

  document.documentElement.style.setProperty("--stage-ms", STAGE_MS + "ms");

  // 段階のボタン（押すとその段階へ）
  const steps = $("[data-steps]");
  steps.innerHTML = LEVELS.map((l, i) => `
    <li><button type="button" class="steps__btn" data-step="${i}" style="--c: var(--${l.id})">
      <img src="img/${l.id}.svg" alt=""><span>${l.label}</span>
    </button></li>`).join("");
  steps.addEventListener("click", (e) => {
    const b = e.target.closest("[data-step]");
    if (!b) return;
    show(Number(b.dataset.step));
    restartTimer();
  });

  // 疲れやすい時間の棒
  $("[data-bars]").innerHTML = PEAKS.map((v, i) =>
    `<span class="${v === 4 ? "is-peak" : ""}" style="height:${25 + v * 18}%;animation-delay:${i * 0.12}s"></span>`).join("");

  function drawCharacter() {
    const src = `img/${LEVELS[index].id}${frame ? "_2" : ""}.svg`;
    $all("[data-mimamorin]").forEach((img) => { if (img.getAttribute("src") !== src) img.setAttribute("src", src); });
  }

  // 「今 = 0」からのミリ秒で書いてある時刻を、開いた今の時刻に直す
  function nowFor(i) {
    if (!nows) return null;
    const t = Date.now();
    const n = JSON.parse(JSON.stringify(nows[i]));
    const s = n.suggestion;
    s.shown_ms += t;
    if (s.assignment) s.assignment.due_ms += t;
    if (s.next_event) s.next_event.start_ms += t;
    return n;
  }

  function show(i) {
    index = (i + LEVELS.length) % LEVELS.length;
    const l = LEVELS[index];
    const score = Math.round(nows ? nows[index].score : l.score);
    document.documentElement.style.setProperty("--now", `var(--${l.id})`);
    drawCharacter();
    $all("[data-score]").forEach((el) => (el.textContent = score));
    $("[data-level-label]").textContent = l.label;
    $("[data-bubble]").textContent = l.bubble;
    // 今の段階のボタンに、次の段階までの線を引き直す
    $all("[data-step]").forEach((b) => b.setAttribute("aria-current", "false"));
    void steps.offsetWidth;
    $(`[data-step="${index}"]`).setAttribute("aria-current", "true");
    const bounce = $("[data-bounce]");
    bounce.classList.remove("is-pop");
    void bounce.offsetWidth;
    bounce.classList.add("is-pop");
    sendToPanel();
  }

  // パネルに、今の段階（.app の /demo/now と同じ形）を渡す
  function sendToPanel() {
    const now = nowFor(index);
    if (!now || !panel.contentWindow) return;
    panel.contentWindow.postMessage({ type: "mimamorin-now", now }, location.origin);
  }
  panel.addEventListener("load", sendToPanel);

  function restartTimer() {
    clearInterval(stageTimer);
    if (playing) stageTimer = setInterval(() => show(index + 1), STAGE_MS);
  }

  const playButton = $("[data-play]");
  playButton.addEventListener("click", () => {
    playing = !playing;
    playButton.textContent = playing ? "一時停止" : "自動で進める";
    steps.classList.toggle("is-paused", !playing);
    if (playing) show(index);
    restartTimer();
  });

  // みまもりんの2コマアニメーション（動きを減らす設定のときは止める）
  const flip = () => {
    frame = 1 - frame;
    drawCharacter();
    setTimeout(flip, FRAME_MS[LEVELS[index].id]);
  };
  if (!reduced) setTimeout(flip, FRAME_MS.calm);

  // メニューバーのみまもりんで、パネルを開く・閉じる
  const toggle = $("[data-toggle-panel]");
  const popover = $("[data-popover]");
  toggle.addEventListener("click", () => {
    const open = popover.hidden;
    popover.hidden = !open;
    toggle.setAttribute("aria-expanded", String(open));
    $("[data-tip]").textContent = open ? "ここに住んでいます ↑" : "押すとパネルが開きます ↑";
  });

  // メニューバーの時計（日本時間）
  const clock = $("[data-clock]");
  const tick = () => {
    clock.textContent = new Date().toLocaleString("ja-JP", {
      timeZone: "Asia/Tokyo", month: "numeric", day: "numeric", weekday: "short", hour: "2-digit", minute: "2-digit",
    });
  };
  tick();
  setInterval(tick, 10_000);

  // スライドの切り替え（上のボタン・「次へ」・左右の矢印キー・横スワイプ）
  const deck = $("[data-deck]");
  const slides = $all(".slide");
  const dots = $all(".bar__dot");
  let current = 0;
  const go = (i) => {
    current = Math.max(0, Math.min(slides.length - 1, i));
    slides[current].scrollIntoView({ behavior: reduced ? "auto" : "smooth", block: "nearest", inline: "start" });
  };
  $all("[data-go]").forEach((el) => el.addEventListener("click", (e) => {
    e.preventDefault();
    go(Number(el.dataset.go));
  }));
  addEventListener("keydown", (e) => {
    if (e.target.closest("input, textarea")) return;
    if (e.key === "ArrowRight") go(current + 1);
    if (e.key === "ArrowLeft") go(current - 1);
  });
  // 今どのスライドを見ているか（上のボタンと、アドレスの #try / #features / #mac）
  const seen = new IntersectionObserver((entries) => {
    entries.forEach((en) => {
      if (!en.isIntersecting) return;
      current = slides.indexOf(en.target);
      dots.forEach((d, i) => d.setAttribute("aria-current", String(i === current)));
      history.replaceState(null, "", "#" + en.target.id);
    });
  }, { root: deck, threshold: 0.6 });
  slides.forEach((s) => seen.observe(s));
  const start = slides.findIndex((s) => "#" + s.id === location.hash);
  if (start > 0) deck.scrollLeft = start * deck.clientWidth;

  // .app のダウンロード（3枚目）
  const dl = $("[data-download]");
  if (DOWNLOAD_URL) {
    dl.href = DOWNLOAD_URL;
    dl.target = "_blank";
    dl.rel = "noopener";
    $("[data-download-meta]").textContent = "M1 以降の Mac 向け・Google ドライブが開くので、右上の ↓ でダウンロード";
  } else {
    dl.classList.add("is-disabled");
    dl.setAttribute("aria-disabled", "true");
    $("[data-download-meta]").textContent = "M1 以降の Mac 向け・zip は準備中です";
  }

  // 「壊れているため開けません」のときのコマンドをコピー
  const copy = $("[data-copy]");
  copy.addEventListener("click", async () => {
    try {
      await navigator.clipboard.writeText($("[data-cmd]").textContent);
      copy.textContent = "コピーしました";
    } catch (e) {
      copy.textContent = "選んでコピーしてください";
    }
    setTimeout(() => (copy.textContent = "コピー"), 2000);
  });

  show(0);
  restartTimer();
  fetch("data/levels.json")
    .then((r) => r.json())
    .then((data) => { nows = data; sendToPanel(); })
    .catch(() => { /* 読めなければ、パネルはいつもの仮のデータのまま */ });
}
