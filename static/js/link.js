(function () {
  "use strict";

  var C = window.Clipnetic;
  var root = document.getElementById("link-root");
  if (!root) return;

  var token = root.getAttribute("data-token") || "";
  var loading = root.querySelector("[data-link-loading]");
  var errorPanel = root.querySelector("[data-link-error]");
  var errorText = root.querySelector("[data-link-error-text]");
  var result = root.querySelector("[data-link-result]");
  var active = true;
  var controller = typeof AbortController !== "undefined" ? new AbortController() : null;

  function isLive() {
    return active && document.body.contains(root);
  }

  if (C.onLeave) {
    C.onLeave(function () {
      active = false;
      if (controller) {
        try { controller.abort(); } catch (err) { /* ignore */ }
        controller = null;
      }
    });
  }

  C.api("/api/link/" + encodeURIComponent(token) + "/", controller ? { signal: controller.signal } : undefined).then(
    function (payload) {
      if (!isLive()) return;
      if (loading) loading.hidden = true;
      if (errorPanel) errorPanel.hidden = true;
      result.replaceChildren();
      window.ClipneticView.render(result, payload);
    },
    function (err) {
      if (!isLive() || (err && err.code === "cancelled")) return;
      if (loading) loading.hidden = true;
      result.hidden = true;
      if (errorText) errorText.textContent = C.errorMessage(err);
      if (errorPanel) errorPanel.hidden = false;
    }
  );
})();
