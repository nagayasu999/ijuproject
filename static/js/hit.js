// 閲覧数と AURA へのクリックを数える。個人を見分ける情報は送らず、Cookie も使わない。
// 運営者のブラウザ（/admin/stats/ を開いたことがあるもの）は数えない
(function () {
  var url = document.currentScript.dataset.url;
  try { if (localStorage.getItem("iju-nocount")) return; } catch (e) { /* 使えない設定なら数える */ }

  function send(kind) {
    var ref = "";
    try { ref = document.referrer ? new URL(document.referrer).origin : ""; } catch (e) { /* 読めない参照元は空にする */ }
    var data = new URLSearchParams({ kind: kind, path: location.pathname, ref: ref });
    if (navigator.sendBeacon) navigator.sendBeacon(url, data);
    else fetch(url, { method: "POST", body: data, keepalive: true });
  }

  // 先読みされただけのページは、実際に表示されてから数える
  if (document.prerendering) document.addEventListener("prerenderingchange", function () { send("view"); }, { once: true });
  else send("view");

  function onClick(e) {
    var a = e.target.closest && e.target.closest("a[href*='utm_source=ijuproject']");
    if (a && (e.type === "click" || e.button === 1)) send("aura");
  }
  document.addEventListener("click", onClick);
  document.addEventListener("auxclick", onClick);
})();
