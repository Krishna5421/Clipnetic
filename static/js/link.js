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

  C.api("/api/link/" + encodeURIComponent(token) + "/").then(
    function (payload) {
      if (!document.body.contains(root)) return;
      if (loading) loading.hidden = true;
      if (errorPanel) errorPanel.hidden = true;
      result.replaceChildren();
      window.ClipneticView.render(result, payload);
    },
    function (err) {
      if (!document.body.contains(root)) return;
      if (loading) loading.hidden = true;
      result.hidden = true;
      if (errorText) errorText.textContent = C.errorMessage(err);
      if (errorPanel) errorPanel.hidden = false;
    }
  );
})();
