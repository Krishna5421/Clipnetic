(function () {
  "use strict";

  var C = window.Clipnetic;
  var accountError = document.querySelector("[data-account-error]");

  function showListError(message) {
    if (!accountError) return;
    if (message) {
      accountError.textContent = message;
      accountError.hidden = false;
    } else {
      accountError.textContent = "";
      accountError.hidden = true;
    }
  }

  var revokeButtons = document.querySelectorAll("[data-revoke-share]");
  Array.prototype.forEach.call(revokeButtons, function (button) {
    button.addEventListener("click", function () {
      var shareId = button.getAttribute("data-revoke-share");
      if (!shareId || button.disabled) return;
      if (!window.confirm("Revoke this share? Its code and link stop working immediately.")) return;
      button.disabled = true;
      showListError("");
      C.api("/api/account/shares/" + encodeURIComponent(shareId) + "/", { method: "DELETE" }).then(
        function () {
          var row = button.closest ? button.closest("[data-share-row]") : null;
          if (row) {
            var status = row.querySelector("[data-share-status]");
            if (status) {
              status.textContent = "Revoked";
              status.className = "pill pill-status pill-status--revoked";
            }
          }
          button.remove();
          C.announce("Share revoked.");
        },
        function (err) {
          button.disabled = false;
          showListError(C.errorMessage(err));
        }
      );
    });
  });

  var startBtn = document.querySelector("[data-delete-account]");
  var startWrap = document.querySelector("[data-delete-start]");
  var confirmBox = document.querySelector("[data-delete-confirm]");
  var confirmBtn = document.querySelector("[data-confirm-delete]");
  var cancelBtn = document.querySelector("[data-cancel-delete]");
  var deleteError = document.querySelector("[data-delete-error]");

  function showDeleteError(message) {
    if (!deleteError) return;
    if (message) {
      deleteError.textContent = message;
      deleteError.hidden = false;
    } else {
      deleteError.textContent = "";
      deleteError.hidden = true;
    }
  }

  if (startBtn && startWrap && confirmBox && confirmBtn && cancelBtn) {
    startBtn.addEventListener("click", function () {
      showDeleteError("");
      startWrap.hidden = true;
      confirmBox.hidden = false;
      cancelBtn.focus();
    });

    cancelBtn.addEventListener("click", function () {
      confirmBox.hidden = true;
      startWrap.hidden = false;
      startBtn.focus();
    });

    confirmBtn.addEventListener("click", function () {
      confirmBtn.disabled = true;
      cancelBtn.disabled = true;
      showDeleteError("");
      C.api("/api/account/", { method: "DELETE" }).then(
        function () {
          window.location.assign("/");
        },
        function (err) {
          showDeleteError(C.errorMessage(err));
          confirmBtn.disabled = false;
          cancelBtn.disabled = false;
        }
      );
    });
  }
})();
