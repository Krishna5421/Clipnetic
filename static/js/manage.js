(function () {
  "use strict";

  var C = window.Clipnetic;
  var root = document.getElementById("manage-root");
  if (!root) return;

  var token = root.getAttribute("data-token") || "";
  var loading = root.querySelector("[data-manage-loading]");
  var errorPanel = root.querySelector("[data-manage-error]");
  var errorText = root.querySelector("[data-manage-error-text]");
  var content = root.querySelector("[data-manage-content]");
  var base = "/api/manage/" + encodeURIComponent(token) + "/";

  var active = true;
  var controller = typeof AbortController !== "undefined" ? new AbortController() : null;

  function isLive() {
    return active && document.body.contains(root);
  }

  function requestOptions(extra) {
    var options = Object.assign({}, extra || {});
    if (controller) options.signal = controller.signal;
    return options;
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

  var TYPE_LABELS = { text: "Text", code: "Code", image: "Image", file: "File" };

  function statusLabel(value) {
    if (!value) return "";
    return value.charAt(0).toUpperCase() + value.slice(1);
  }

  function showError(err) {
    if (!isLive()) return;
    if (loading) loading.hidden = true;
    content.hidden = true;
    errorText.textContent = C.errorMessage(err);
    errorPanel.hidden = false;
  }

  function detailRow(label, value) {
    return C.el("div", null, [C.el("dt", { text: label }), C.el("dd", { text: value })]);
  }

  function renderDeleted() {
    if (!isLive()) return;
    content.replaceChildren();
    content.hidden = false;
    content.appendChild(
      C.el("div", { class: "panel" }, [
        C.el("h2", { class: "panel-title", text: "Share deleted" }),
        C.el("p", {
          class: "muted",
          text: "The share and its stored files were deleted. The access code and sharing link no longer work."
        }),
        C.el("div", { class: "button-row", style: null }, [
          C.el("a", { class: "btn btn-primary", href: "/share/", text: "Create a Share" }),
          C.el("a", { class: "btn btn-secondary", href: "/", text: "Go Home" })
        ])
      ])
    );
  }

  function render(info) {
    if (!isLive()) return;
    if (loading) loading.hidden = true;
    errorPanel.hidden = true;
    content.hidden = false;
    content.replaceChildren();

    var wrap = C.el("div", { class: "shared-result" });

    var head = C.el("div", { class: "shared-head" }, [
      C.el("div", null, [
        C.el("h2", { class: "shared-title", text: "Share " + String(info.id || "").slice(0, 8) }),
        C.el("p", { class: "shared-meta" }, [
          C.el("span", {
            class: "pill pill-status pill-status--" + (info.status || "unknown"),
            text: statusLabel(info.status)
          })
        ])
      ])
    ]);

    if (info.status === "active" && info.expires_at) {
      head.appendChild(
        C.el("div", { class: "countdown-box" }, [
          C.el("span", { class: "countdown-label", text: "Expires in" }),
          C.el("span", { class: "countdown", text: C.formatCountdown(info.remaining_seconds || 0) })
        ])
      );
    }

    var details = C.el("dl", { class: "detail-list" }, [
      detailRow("Access code", String(info.code_length || "—") + " digits"),
      detailRow(
        "Items",
        String(info.item_count || 0) + " (" + String(info.file_count || 0) + " file" + (info.file_count === 1 ? "" : "s") + ")"
      ),
      detailRow("Stored size", C.formatBytes(info.total_size || 0)),
      detailRow("Created", C.formatDateTime(info.created_at) || "—"),
      detailRow("Expires", info.expires_at ? C.formatDateTime(info.expires_at) || "—" : "Not active")
    ]);

    var panel = C.el("div", { class: "panel" }, [head, details]);

    var items = info.items || [];
    if (items.length) {
      var list = C.el("ul", { class: "manage-list" });
      items.forEach(function (item) {
        var label = TYPE_LABELS[item.type] || "Item";
        list.appendChild(
          C.el("li", null, [
            C.el("span", { text: item.name || label }),
            C.el("span", { class: "muted", text: label + " · " + C.formatBytes(item.size_bytes || 0) })
          ])
        );
      });
      panel.appendChild(C.el("h3", { class: "sub-title", text: "Content in this share" }));
      panel.appendChild(list);
    } else {
      panel.appendChild(C.el("p", { class: "muted", text: "This share has no stored content." }));
    }

    var actions = C.el("div", { class: "manage-actions" });
    var actionButtons = [];
    var errorLine = C.el("p", { class: "form-error", role: "alert", hidden: true });
    var noticeLine = C.el("p", { class: "form-notice", role: "status", hidden: true });

    var confirmBox = C.el("div", { class: "confirm-box", hidden: true });
    var confirmText = C.el("p");
    var confirmBtn = C.el("button", { type: "button", class: "btn btn-danger" });
    var cancelBtn = C.el("button", { type: "button", class: "btn btn-secondary", text: "Cancel" });
    confirmBox.append(confirmText, C.el("div", { class: "button-row" }, [confirmBtn, cancelBtn]));
    var pendingAction = null;

    function setBusy(busy) {
      actionButtons.forEach(function (button) { button.disabled = busy; });
      confirmBtn.disabled = busy;
      cancelBtn.disabled = busy;
    }

    function ask(text, label, action) {
      pendingAction = action;
      confirmText.textContent = text;
      confirmBtn.textContent = label;
      errorLine.hidden = true;
      confirmBox.hidden = false;
      confirmBtn.focus();
    }

    cancelBtn.addEventListener("click", function () {
      pendingAction = null;
      confirmBox.hidden = true;
    });

    confirmBtn.addEventListener("click", function () {
      if (!pendingAction) return;
      var action = pendingAction;
      pendingAction = null;
      confirmBox.hidden = true;
      setBusy(true);
      errorLine.hidden = true;
      action().then(
        function () { if (isLive()) setBusy(false); },
        function (err) {
          if (!isLive() || (err && err.code === "cancelled")) return;
          setBusy(false);
          errorLine.textContent = C.errorMessage(err);
          errorLine.hidden = false;
        }
      );
    });

    if (info.can_revoke) {
      var revokeBtn = C.el("button", { type: "button", class: "btn btn-danger", text: "Revoke Share" });
      revokeBtn.addEventListener("click", function () {
        ask(
          "Revoke this share? The access code and sharing link stop working immediately, and stored files are deleted.",
          "Yes, Revoke Share",
          function () {
            return C.api(base + "revoke/", requestOptions({ method: "POST" })).then(function () {
              if (!isLive()) return;
              return load();
            });
          }
        );
      });
      actions.appendChild(revokeBtn);
      actionButtons.push(revokeBtn);
    }

    var deleteBtn = C.el("button", { type: "button", class: "btn btn-secondary", text: "Delete Share" });
    deleteBtn.addEventListener("click", function () {
      ask(
        "Delete this share permanently? Its code, link and stored files are removed. This cannot be undone.",
        "Yes, Delete Share",
        function () {
          return C.api(base, requestOptions({ method: "DELETE" })).then(function (result) {
            if (!isLive()) return;
            if (result && result.deleted) {
              renderDeleted();
              return;
            }
            noticeLine.textContent = (result && result.message) || "The share is now inaccessible. Cleanup will retry automatically.";
            noticeLine.hidden = false;
            return load(true);
          });
        }
      );
    });
    actions.appendChild(deleteBtn);
    actionButtons.push(deleteBtn);

    panel.append(actions, confirmBox, errorLine, noticeLine);
    wrap.appendChild(panel);
    content.replaceChildren(wrap);
  }

  var keepNotice = false;

  function load(preserveNotice) {
    keepNotice = !!preserveNotice;
    return C.api(base, requestOptions()).then(
      function (info) {
        if (!isLive()) return;
        render(info);
        if (keepNotice) {
          var notice = content.querySelector(".form-notice");
          if (notice && !notice.textContent) {
            notice.textContent = "The share is now inaccessible. Cleanup will retry automatically.";
            notice.hidden = false;
          }
        }
      },
      function (err) {
        if (!isLive() || (err && err.code === "cancelled")) return;
        if (keepNotice) {
          var existing = content.querySelector(".form-notice");
          if (existing) return;
        }
        showError(err);
      }
    );
  }

  load();
})();
