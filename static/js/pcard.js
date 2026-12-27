// 制度カード: 説明文が5行に収まらないときだけ「全文を読む」を出し、ボタンかカードを押すと開閉する
(function () {
  function setup(card, i) {
    var summary = card.querySelector(".pcard-summary");
    if (!summary) return;
    var btn = document.createElement("button");
    btn.type = "button";
    btn.className = "pcard-more";
    btn.hidden = true;
    summary.id = summary.id || "pcard-summary-" + i;
    btn.setAttribute("aria-controls", summary.id);
    summary.after(btn);

    function show(open) {
      card.classList.toggle("is-open", open);
      btn.setAttribute("aria-expanded", String(open));
      btn.textContent = open ? "閉じる" : "全文を読む";
    }
    // 文字の読み込みや画面幅で行数が変わるので、大きさが変わるたびに確かめる
    function measure() {
      if (card.classList.contains("is-open")) return;
      var long = summary.scrollHeight > summary.clientHeight + 1;
      btn.hidden = !long;
      card.classList.toggle("is-long", long);
    }
    show(false);
    measure();
    if (window.ResizeObserver) new ResizeObserver(measure).observe(summary);
    if (document.fonts) document.fonts.ready.then(measure);

    card.addEventListener("click", function (e) {
      if (btn.hidden || e.target.closest("a, label, input")) return;
      // 文章を選択してコピーしようとしているときは開閉しない
      if (!e.target.closest("button") && String(window.getSelection())) return;
      show(!card.classList.contains("is-open"));
      measure();
    });
  }
  document.querySelectorAll(".pcard").forEach(setup);
})();
