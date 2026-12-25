(function () {
  "use strict";

  var C = window.Clipnetic;
  var KIND_LABELS = {
    image: "Image",
    document: "Document",
    text: "Text",
    code: "Code",
    archive: "Archive",
    audio: "Audio",
    video: "Video"
  };

  var modal = null;
  var modalTitle = null;
  var modalBody = null;
  var modalClose = null;
  var lastFocus = null;
  var activeTimer = null;

  function onModalKeydown(event) {
    if (event.key === "Escape" && modal && !modal.hidden) closeViewer();
  }

  function clearCountdown() {
    if (activeTimer) {
      window.clearInterval(activeTimer);
      activeTimer = null;
    }
  }

  function ensureModal() {
    if (modal) return;
    modalClose = C.el("button", { type: "button", class: "btn btn-ghost btn-sm", text: "Close" });
    modalTitle = C.el("h2", { class: "modal-title", id: "viewer-title" });
    modalBody = C.el("div", { class: "modal-body" });
    var card = C.el(
      "div",
      { class: "modal-card", role: "dialog", "aria-modal": "true", "aria-labelledby": "viewer-title" },
      [C.el("div", { class: "modal-head" }, [modalTitle, modalClose]), modalBody]
    );
    var backdrop = C.el("div", { class: "modal-backdrop" });
    modal = C.el("div", { class: "modal", hidden: true }, [backdrop, card]);
    document.body.appendChild(modal);

    modalClose.addEventListener("click", closeViewer);
    backdrop.addEventListener("click", closeViewer);
    document.addEventListener("keydown", onModalKeydown);
  }

  function openViewer(title, contentNode) {
    ensureModal();
    lastFocus = document.activeElement;
    modalTitle.textContent = title || "Shared content";
    modalBody.replaceChildren(contentNode || C.el("p", { class: "muted", text: "This content cannot be previewed." }));
    modal.hidden = false;
    modalClose.focus();
  }

  function closeViewer() {
    if (!modal) return;
    modal.hidden = true;
    modalBody.replaceChildren();
    if (lastFocus && typeof lastFocus.focus === "function") lastFocus.focus();
  }

  function typeLabel(item) {
    if (item.type === "text") return "Text";
    if (item.type === "code") return "Code";
    if (item.type === "image") return "Image";
    return KIND_LABELS[item.kind] || "File";
  }

  function displayName(item) {
    if (item.type === "text") return "Text note";
    if (item.type === "code") return "Code snippet";
    return item.name || "File";
  }

  function metaText(item) {
    var parts = [C.formatBytes(item.size_bytes || 0)];
    if (item.type === "text") {
      parts.push("Plain text");
    } else if (item.type === "code") {
      parts.push("Plain text · no highlighting");
    } else if (item.extension) {
      parts.push("." + item.extension);
    }
    return parts.join(" · ");
  }

  function buildPreview(item) {
    if (item.preview === "image") {
      return C.el("img", { src: item.open_url, alt: item.name || "Shared image" });
    }
    if (item.preview === "pdf") {
      return C.el("iframe", { src: item.open_url, title: item.name || "Shared PDF" });
    }
    if (item.preview === "audio") {
      return C.el("audio", { controls: true, preload: "metadata", src: item.open_url });
    }
    if (item.preview === "video") {
      return C.el("video", { controls: true, playsinline: true, preload: "metadata", src: item.open_url });
    }
    return null;
  }

  function downloadTextItem(item) {
    var filename = item.type === "code" ? "code-snippet.txt" : "text-note.txt";
    var blob = new Blob([item.content], { type: "text/plain;charset=utf-8" });
    var url = URL.createObjectURL(blob);
    var link = C.el("a", { href: url, download: filename });
    document.body.appendChild(link);
    link.click();
    document.body.removeChild(link);
    window.setTimeout(function () { URL.revokeObjectURL(url); }, 2000);
  }

  function buildItem(item) {
    var textual = item.type === "text" || item.type === "code";
    var card = C.el("article", { class: "content-item" });
    var actions = C.el("div", { class: "content-actions" });
    var viewer = null;

    if (textual) {
      var viewBtn = C.el("button", {
        type: "button",
        class: "btn btn-secondary btn-sm",
        text: "View",
        "aria-expanded": "false",
        "data-needs-active": true
      });
      var copyBtn = C.el("button", {
        type: "button",
        class: "btn btn-secondary btn-sm",
        text: "Copy",
        "data-needs-active": true
      });
      var downloadBtn = C.el("button", {
        type: "button",
        class: "btn btn-secondary btn-sm",
        text: "Download",
        "data-needs-active": true
      });
      viewer = C.el("div", { class: "item-viewer", hidden: true });
      var pre = null;

      viewBtn.addEventListener("click", function () {
        if (!pre) {
          pre = C.el("pre", { class: "plain-content", tabindex: "0" });
          // textContent only: pasted code and text are never parsed as HTML.
          pre.textContent = item.content;
          viewer.appendChild(pre);
          viewer.hidden = false;
          viewBtn.textContent = "Hide";
          viewBtn.setAttribute("aria-expanded", "true");
        } else {
          viewer.hidden = !viewer.hidden;
          viewBtn.textContent = viewer.hidden ? "View" : "Hide";
          viewBtn.setAttribute("aria-expanded", viewer.hidden ? "false" : "true");
        }
      });

      copyBtn.addEventListener("click", function () {
        C.copyText(item.content).then(function (ok) {
          if (ok) {
            copyBtn.textContent = "Copied";
            C.announce("Copied to clipboard.");
            window.setTimeout(function () { copyBtn.textContent = "Copy"; }, 1600);
          } else {
            C.announce("Copy failed. Open the content and copy it manually.");
          }
        });
      });

      downloadBtn.addEventListener("click", function () { downloadTextItem(item); });

      actions.append(viewBtn, copyBtn, downloadBtn);
    } else {
      if (item.preview === "image" || item.preview === "pdf" || item.preview === "audio" || item.preview === "video") {
        var openBtn = C.el("button", {
          type: "button",
          class: "btn btn-secondary btn-sm",
          text: item.preview === "image" ? "View" : "Open",
          "data-needs-active": true
        });
        openBtn.addEventListener("click", function () {
          openViewer(item.name || "Shared content", buildPreview(item));
        });
        actions.append(openBtn);
      }
      if (item.download_url) {
        actions.append(
          C.el("a", {
            class: "btn btn-secondary btn-sm",
            href: item.download_url,
            rel: "noopener",
            "data-needs-active": true,
            text: "Download"
          })
        );
      }
    }

    card.appendChild(
      C.el("div", { class: "content-item-head" }, [
        C.el("span", { class: "content-kind", text: typeLabel(item) }),
        C.el("div", { class: "content-main" }, [
          C.el("div", { class: "content-name", text: displayName(item) }),
          C.el("div", { class: "content-meta", text: metaText(item) })
        ]),
        actions
      ])
    );
    if (viewer) card.appendChild(viewer);
    return card;
  }

  function startCountdown(root, share) {
    var countdown = root.querySelector(".countdown");
    var notice = root.querySelector("[data-expired-notice]");
    if (!countdown) return;
    var end = share.expires_at ? Date.parse(share.expires_at) : NaN;
    if (isNaN(end)) {
      countdown.textContent = C.formatCountdown(share.remaining_seconds || 0);
      return;
    }
    clearCountdown();
    var timer = null;

    function expire() {
      if (timer) {
        window.clearInterval(timer);
        timer = null;
      }
      clearCountdown();
      root.classList.add("is-expired");
      countdown.textContent = "Expired";
      if (notice) notice.hidden = false;
      Array.prototype.forEach.call(root.querySelectorAll("[data-needs-active]"), function (node) {
        if (node.tagName === "A") {
          node.removeAttribute("href");
          node.classList.add("is-disabled");
          node.setAttribute("aria-disabled", "true");
        } else {
          node.disabled = true;
        }
      });
    }

    function tick() {
      var remaining = Math.round((end - Date.now()) / 1000);
      if (remaining <= 0) {
        expire();
        return;
      }
      countdown.textContent = C.formatCountdown(remaining);
    }

    tick();
    if (timer === null && !root.classList.contains("is-expired")) {
      timer = window.setInterval(tick, 1000);
      activeTimer = timer;
    }
  }

  function render(container, payload) {
    // Never render into (or start a timer for) a page that has been left.
    if (!container || !container.isConnected) return;
    var share = payload.share || {};
    var items = payload.items || [];
    clearCountdown();
    container.replaceChildren();

    var root = C.el("div", { class: "shared-result" });
    var itemCount = items.length;

    root.appendChild(
      C.el("div", { class: "panel shared-head" }, [
        C.el("div", null, [
          C.el("h2", {
            class: "shared-title",
            text: itemCount + " item" + (itemCount === 1 ? "" : "s") + " ready to view"
          }),
          C.el("p", {
            class: "shared-meta",
            text: C.formatBytes(share.total_size || 0) + " total · Shared privately with Clipnetic"
          })
        ]),
        C.el("div", { class: "countdown-box" }, [
          C.el("span", { class: "countdown-label", text: "Expires in" }),
          C.el("span", { class: "countdown", role: "timer", "aria-live": "off", text: "…" })
        ])
      ])
    );

    root.appendChild(
      C.el("p", {
        class: "shared-notice",
        role: "status",
        "data-expired-notice": true,
        hidden: true,
        text: "This share has expired. Its content is no longer available."
      })
    );

    if (payload.zip_url) {
      root.appendChild(
        C.el("div", { class: "button-row" }, [
          C.el("a", {
            class: "btn btn-primary",
            href: payload.zip_url,
            "data-needs-active": true,
            text: "Download All (.zip)"
          })
        ])
      );
    }

    var list = C.el("div", { class: "content-list" });
    items.forEach(function (item) { list.appendChild(buildItem(item)); });
    root.appendChild(list);

    container.appendChild(root);
    container.hidden = false;
    startCountdown(root, share);
  }

  if (C.onLeave) {
    C.onLeave(function () {
      clearCountdown();
      document.removeEventListener("keydown", onModalKeydown);
      if (modal && modal.parentNode) modal.parentNode.removeChild(modal);
      modal = null;
      modalTitle = null;
      modalBody = null;
      modalClose = null;
      lastFocus = null;
    });
  }

  window.ClipneticView = {
    render: render,
    openViewer: openViewer,
    closeViewer: closeViewer
  };
})();
