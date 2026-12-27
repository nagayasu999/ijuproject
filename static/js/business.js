// 法人向けページ: 「比べる」で選んだ制度を、条件を変えて検索し直しても覚えておく（ブラウザを閉じるまで）
(function () {
  var KEY = "biz-compare";
  function load() {
    try { return JSON.parse(sessionStorage.getItem(KEY)) || []; } catch (e) { return []; }
  }
  function save(keys) {
    try { sessionStorage.setItem(KEY, JSON.stringify(keys)); } catch (e) { /* 覚えられなくても、この画面では使える */ }
  }

  var table = document.getElementById("biz-compare");
  if (table) save(table.dataset.keys ? table.dataset.keys.split(",") : []);

  var form = document.getElementById("pick-form");
  if (!form) return;
  var limit = Number(form.dataset.limit);
  var text = form.querySelector("p");
  var boxes = Array.from(document.querySelectorAll('input[name="k"][form="pick-form"]'));
  var picked = [];

  function show() {
    boxes.forEach(function (box) {
      box.checked = picked.includes(box.value);
      box.disabled = !box.checked && picked.length >= limit;
    });
    form.hidden = !picked.length;
    text.textContent = picked.length + "件を選択中" + (picked.length >= limit ? "（" + limit + "件まで）" : "");
    // この一覧に出ていない制度も一緒に送る
    form.querySelectorAll('input[type="hidden"]').forEach(function (el) { el.remove(); });
    picked.forEach(function (key) {
      if (boxes.some(function (box) { return box.value === key; })) return;
      var el = document.createElement("input");
      el.type = "hidden"; el.name = "k"; el.value = key;
      form.append(el);
    });
  }
  boxes.forEach(function (box) {
    box.addEventListener("change", function () {
      picked = picked.filter(function (key) { return key !== box.value; });
      if (box.checked) picked.push(box.value);
      save(picked);
      show();
    });
  });
  // 比較のページから「戻る」で来たときも、選んだものを合わせる
  window.addEventListener("pageshow", function () { picked = load().slice(0, limit); show(); });
})();
