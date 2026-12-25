(function () {
  "use strict";

  var C = window.Clipnetic;
  var app = document.getElementById("send-app");
  if (!app) return;

  function qs(selector) { return app.querySelector(selector); }
  function qsa(selector) { return Array.prototype.slice.call(app.querySelectorAll(selector)); }

  var cfg = {
    maxTotal: Number(app.getAttribute("data-max-total")) || 0,
    maxFile: Number(app.getAttribute("data-max-file")) || 0,
    maxFiles: Number(app.getAttribute("data-max-files")) || 0,
    maxText: Number(app.getAttribute("data-max-text")) || 0,
    maxCode: Number(app.getAttribute("data-max-code")) || 0,
    allowedExt: (app.getAttribute("data-allowed-extensions") || "").split(",").filter(Boolean),
    maxTotalLabel: app.getAttribute("data-max-total-label") || "",
    maxTextLabel: app.getAttribute("data-max-text-label") || "",
    maxCodeLabel: app.getAttribute("data-max-code-label") || ""
  };
  var IMAGE_EXTENSIONS = ["jpg", "jpeg", "png", "webp", "gif"];
  var reduceMotion = !!(window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches);

  var builderView = qs("[data-builder-view]");
  var layout = qs("[data-send-layout]");
  var settingsAside = qs(".send-settings");
  var stagedPanel = qs("[data-staged-panel]");
  var stagedList = qs("[data-staged-list]");
  var stagedSummary = qs("[data-staged-summary]");
  var usageBar = qs("[data-usage-bar]");
  var usageText = qs("[data-usage-text]");
  var miniSummary = qs("[data-mini-summary]");
  var submitBtn = qs("[data-submit]");
  var tabs = qsa("[data-tab]");
  var panels = qsa("[data-panel]");
  var expirySelect = qs("[data-expiry-select]");
  var builderError = qs('[data-error="builder"]');
  var builderNotice = qs("[data-notice]");
  var progressPanel = qs("[data-progress-panel]");
  var progressTitle = qs("[data-progress-title]");
  var progressDetail = qs("[data-progress-detail]");
  var overallProgress = qs("[data-overall-progress]");
  var progressActions = qs("[data-progress-actions]");
  var errorActions = qs("[data-error-actions]");
  var submitError = qs('[data-error="submit"]');
  var retryBtn = qs("[data-retry]");
  var switchSixBtn = qs("[data-switch-six]");
  var editBackBtn = qs("[data-edit-back]");
  var cancelBtn = qs("[data-cancel]");
  var successPanel = qs("[data-success-panel]");
  var successStatus = qs("[data-success-status]");
  var codeDisplay = qs("[data-result-code]");
  var resultLink = qs("[data-result-link]");
  var resultExpiry = qs("[data-result-expiry]");
  var resultExpiryExact = qs("[data-result-expiry-exact]");
  var resultManage = qs("[data-result-manage]");
  var copyCodeBtn = qs("[data-copy-code]");
  var copyLinkBtn = qs("[data-copy-link]");
  var showQrBtn = qs("[data-show-qr]");
  var newShareBtn = qs("[data-new-share]");
  var linkSection = qs("[data-link-section]");
  // The QR dialog lives outside #send-app, so it is looked up in the document.
  var qrModal = document.querySelector("[data-qr-modal]");
  var qrImage = document.querySelector("[data-qr-image]");
  var qrLink = document.querySelector("[data-qr-link]");
  var qrCloseButtons = Array.prototype.slice.call(document.querySelectorAll("[data-qr-close]"));

  var state = {
    draftId: null,
    draftToken: null,
    staged: [],
    seq: 0,
    submitting: false,
    run: 0,
    xhr: null,
    result: null
  };

  // ------------------------------------------------------------------
  // Helpers
  // ------------------------------------------------------------------
  function extensionOf(name) {
    var value = String(name || "").trim();
    var dot = value.lastIndexOf(".");
    if (dot <= 0 || dot === value.length - 1) return "";
    return value.slice(dot + 1).toLowerCase();
  }

  function totalBytes() {
    return state.staged.reduce(function (sum, item) { return sum + item.size; }, 0);
  }

  function selectedCodeLength() {
    var checked = app.querySelector("[data-code-length]:checked");
    return checked ? Number(checked.value) : 6;
  }

  function selectedExpiry() {
    return expirySelect ? Number(expirySelect.value) : 3600;
  }

  function expiryLabel() {
    if (!expirySelect || expirySelect.selectedIndex < 0) return "";
    return expirySelect.options[expirySelect.selectedIndex].textContent;
  }

  function showBuilderError(message) {
    if (!builderError) return;
    builderError.textContent = message || "";
    builderError.hidden = !message;
  }

  function notice(message) {
    if (!builderNotice) return;
    builderNotice.textContent = message || "";
    builderNotice.hidden = !message;
    C.announce(message || "");
  }

  function clearBuilderMessages() {
    showBuilderError("");
    if (builderNotice) {
      builderNotice.textContent = "";
      builderNotice.hidden = true;
    }
  }

  function setOverall(percent) {
    if (!overallProgress) return;
    var value = Math.max(0, Math.min(100, Math.round(percent)));
    overallProgress.value = value;
    overallProgress.textContent = value + "%";
  }

  // ------------------------------------------------------------------
  // Summary and staged list
  // ------------------------------------------------------------------
  function updateSummary() {
    var total = totalBytes();
    var count = state.staged.length;
    if (usageBar) {
      usageBar.max = cfg.maxTotal || 1;
      usageBar.value = Math.min(total, cfg.maxTotal || 1);
      usageBar.textContent = C.formatBytes(total);
    }
    if (usageText) usageText.textContent = C.formatBytes(total) + " / " + C.formatBytes(cfg.maxTotal);
    if (stagedSummary) {
      stagedSummary.textContent = count ? count + " item" + (count === 1 ? "" : "s") + " · " + C.formatBytes(total) : "";
    }
    if (miniSummary) {
      miniSummary.textContent = count
        ? count + " item" + (count === 1 ? "" : "s") + " · " + C.formatBytes(total) + " / " + C.formatBytes(cfg.maxTotal) +
          " · " + selectedCodeLength() + "-digit · " + expiryLabel()
        : "Nothing added yet";
    }
    if (submitBtn) submitBtn.disabled = !count || state.submitting;
  }

  function typeTag(item) {
    if (item.type === "text") return "Text";
    if (item.type === "code") return "Code";
    if (item.type === "image") return "Image";
    return "File";
  }

  function renderStaged() {
    if (!stagedList) return;
    stagedList.replaceChildren();
    if (stagedPanel) stagedPanel.hidden = state.staged.length === 0;

    state.staged.forEach(function (item) {
      var metaChildren = [
        C.el("span", { class: "staged-tag", text: typeTag(item) }),
        C.el("span", { text: C.formatBytes(item.size) })
      ];
      if (item.itemId) {
        metaChildren.push(C.el("span", { class: "staged-status--done", text: "Added" }));
      }
      if (item.status === "failed") {
        metaChildren.push(C.el("span", { class: "staged-status--failed", text: item.error || "Not uploaded" }));
      }

      var removeBtn = C.el("button", {
        type: "button",
        class: "btn btn-ghost btn-sm",
        text: "Remove",
        "aria-label": "Remove " + item.name
      });
      removeBtn.disabled = state.submitting || !!item.removing;
      removeBtn.textContent = item.removing ? "Removing…" : "Remove";
      removeBtn.setAttribute("aria-label", (item.removing ? "Removing " : "Remove ") + item.name);
      removeBtn.addEventListener("click", function () { removeStaged(item); });

      var node = C.el("li", { class: "staged-item" + (item.status === "failed" ? " is-failed" : "") }, [
        C.el("div", { class: "staged-main" }, [
          C.el("div", { class: "staged-name", title: item.name, text: item.name }),
          C.el("div", { class: "staged-meta" }, metaChildren)
        ]),
        C.el("div", { class: "staged-actions" }, [removeBtn])
      ]);
      stagedList.appendChild(node);
    });

    updateSummary();
  }

  // ------------------------------------------------------------------
  // Adding content
  // ------------------------------------------------------------------
  function addFiles(fileList, sourceTab) {
    clearBuilderMessages();
    var errors = [];
    var fileCount = state.staged.filter(function (item) { return item.type === "file" || item.type === "image"; }).length;
    var runningTotal = totalBytes();

    Array.prototype.forEach.call(fileList, function (file) {
      var ext = extensionOf(file.name);
      if (sourceTab === "images" && IMAGE_EXTENSIONS.indexOf(ext) === -1) {
        errors.push('"' + file.name + '" is not a supported image. Use JPG, PNG, WEBP or GIF.');
        return;
      }
      if (cfg.allowedExt.indexOf(ext) === -1) {
        errors.push('"' + file.name + '" is not a supported file type. Executable files are never accepted.');
        return;
      }
      if (!file.size || file.size <= 0) {
        errors.push('"' + file.name + '" is empty and cannot be shared.');
        return;
      }
      if (file.size > cfg.maxFile) {
        errors.push('"' + file.name + '" is larger than the ' + C.formatBytes(cfg.maxFile) + ' file limit.');
        return;
      }
      if (fileCount >= cfg.maxFiles) {
        errors.push("You can add up to " + cfg.maxFiles + " files to one share.");
        return;
      }
      if (runningTotal + file.size > cfg.maxTotal) {
        errors.push('Adding "' + file.name + '" would exceed the ' + C.formatBytes(cfg.maxTotal) + ' total limit.');
        return;
      }
      fileCount += 1;
      runningTotal += file.size;
      state.staged.push({
        key: "k" + (++state.seq),
        type: sourceTab === "images" ? "image" : "file",
        name: file.name,
        size: file.size,
        mime: file.type || "",
        file: file,
        content: null,
        status: "new",
        itemId: null,
        progress: 0,
        error: ""
      });
    });

    renderStaged();
    if (errors.length) showBuilderError(errors[0]);
  }

  function wireDropzone(zone) {
    var kind = zone.getAttribute("data-dropzone");
    var input = qs('[data-file-input="' + kind + '"]');
    if (!input) return;

    zone.addEventListener("click", function () { input.click(); });
    zone.addEventListener("keydown", function (event) {
      if (event.key === "Enter" || event.key === " ") {
        event.preventDefault();
        input.click();
      }
    });
    ["dragenter", "dragover"].forEach(function (name) {
      zone.addEventListener(name, function (event) {
        event.preventDefault();
        zone.classList.add("is-dragover");
      });
    });
    zone.addEventListener("dragleave", function (event) {
      if (!zone.contains(event.relatedTarget)) zone.classList.remove("is-dragover");
    });
    zone.addEventListener("drop", function (event) {
      event.preventDefault();
      zone.classList.remove("is-dragover");
      if (event.dataTransfer && event.dataTransfer.files && event.dataTransfer.files.length) {
        addFiles(event.dataTransfer.files, kind);
      }
    });
    input.addEventListener("change", function () {
      if (input.files && input.files.length) addFiles(input.files, kind);
      input.value = "";
    });
  }

  function wireTextAdder(kind) {
    var area = qs('[data-text-input="' + kind + '"]');
    var counter = qs('[data-counter="' + kind + '"]');
    var addBtn = qs('[data-add-text="' + kind + '"]');
    if (!area || !addBtn) return;
    var maxBytes = kind === "code" ? cfg.maxCode : cfg.maxText;
    var maxLabel = kind === "code" ? cfg.maxCodeLabel : cfg.maxTextLabel;

    function byteLength(value) {
      if (!value) return 0;
      // Fast path: every ASCII character is one UTF-8 byte. Avoids building
      // a large Uint8Array on each keystroke for normal code and text.
      if (!/[^\x00-\x7F]/.test(value)) return value.length;
      return new TextEncoder().encode(value).length;
    }

    function refreshCounter() {
      if (!counter) return;
      var size = byteLength(area.value);
      counter.textContent = C.formatBytes(size) + " / " + maxLabel;
      counter.classList.toggle("is-over", size > maxBytes);
    }

    area.addEventListener("input", refreshCounter);
    area.addEventListener("keydown", function (event) {
      // Keep Tab characters in code/text instead of moving focus.
      if (event.key === "Tab" && !event.shiftKey && !event.ctrlKey && !event.altKey && !event.metaKey) {
        event.preventDefault();
        var start = area.selectionStart;
        var end = area.selectionEnd;
        area.setRangeText("\t", start, end, "end");
        refreshCounter();
      }
    });

    addBtn.addEventListener("click", function () {
      clearBuilderMessages();
      var value = area.value;
      if (!value) {
        showBuilderError("Add some " + (kind === "code" ? "code" : "text") + " before adding this item.");
        area.focus();
        return;
      }
      var size = byteLength(value);
      if (size > maxBytes) {
        showBuilderError((kind === "code" ? "Code" : "Text") + " items can be up to " + maxLabel + ".");
        area.focus();
        return;
      }
      if (totalBytes() + size > cfg.maxTotal) {
        showBuilderError("This share would exceed the " + C.formatBytes(cfg.maxTotal) + " total limit for your plan.");
        return;
      }
      var sameType = state.staged.filter(function (item) { return item.type === kind; }).length;
      state.staged.push({
        key: "k" + (++state.seq),
        type: kind,
        name: (kind === "code" ? "Code snippet " : "Text note ") + (sameType + 1),
        size: size,
        mime: "text/plain",
        file: null,
        content: value,
        status: "new",
        itemId: null,
        progress: 0,
        error: ""
      });
      area.value = "";
      refreshCounter();
      renderStaged();
      notice((kind === "code" ? "Code" : "Text") + " added to this share. It is saved when you generate the code.");
    });

    refreshCounter();
  }

  function removeStaged(item) {
    if (state.submitting || item.removing) return;
    clearBuilderMessages();
    function drop() {
      item.removing = false;
      state.staged = state.staged.filter(function (entry) { return entry !== item; });
      renderStaged();
    }
    if (item.itemId && state.draftId) {
      item.removing = true;
      renderStaged();
      C.api("/api/shares/" + state.draftId + "/items/" + item.itemId + "/", {
        method: "DELETE",
        headers: { "X-Share-Token": state.draftToken || "" }
      }).then(
        drop,
        function (err) {
          item.removing = false;
          renderStaged();
          showBuilderError(C.errorMessage(err));
        }
      );
    } else {
      drop();
    }
  }

  function activateTab(name) {
    tabs.forEach(function (tab) {
      var on = tab.getAttribute("data-tab") === name;
      tab.classList.toggle("is-active", on);
      tab.setAttribute("aria-selected", on ? "true" : "false");
      tab.tabIndex = on ? 0 : -1;
    });
    panels.forEach(function (panel) {
      panel.hidden = panel.getAttribute("data-panel") !== name;
    });
  }

  // ------------------------------------------------------------------
  // Server sync and upload
  // ------------------------------------------------------------------
  function patchSettings() {
    if (!state.draftId) return Promise.resolve();
    return C.api("/api/shares/" + state.draftId + "/", {
      method: "PATCH",
      headers: { "X-Share-Token": state.draftToken || "" },
      json: { code_length: selectedCodeLength(), expiry_seconds: selectedExpiry() }
    });
  }

  function uploadOne(item, onProgress, stale) {
    return C.api("/api/uploads/authorize/", {
      method: "POST",
      headers: { "X-Share-Token": state.draftToken || "" },
      json: {
        share_id: state.draftId,
        filename: item.name,
        size: item.size,
        content_type: item.mime || ""
      }
    }).then(function (auth) {
      if (stale()) throw { code: "cancelled", message: "Cancelled", status: 0 };
      return new Promise(function (resolve, reject) {
        var xhr = new XMLHttpRequest();
        state.xhr = xhr;
        xhr.open("PUT", auth.upload_url, true);
        xhr.timeout = 600000;
        xhr.setRequestHeader("Content-Type", auth.content_type);
        xhr.upload.onprogress = function (event) {
          if (event.lengthComputable && event.total > 0) {
            onProgress(Math.min(item.size, Math.round((event.loaded / event.total) * item.size)));
          }
        };
        xhr.onload = function () {
          state.xhr = null;
          if (stale()) { reject({ code: "cancelled", message: "Cancelled", status: 0 }); return; }
          if (xhr.status >= 200 && xhr.status < 300) {
            onProgress(item.size);
            C.api("/api/uploads/" + auth.upload_id + "/complete/", {
              method: "POST",
              headers: { "X-Share-Token": state.draftToken || "" }
            }).then(
              function (res) {
                item.itemId = res && res.item ? res.item.id : null;
                if (res && res.item && res.item.name) item.name = res.item.name;
                resolve(res);
              },
              function (err) { reject(err); }
            );
          } else {
            reject({
              code: "upload_failed",
              message: 'The upload of "' + item.name + '" did not finish. Check your connection and try again.',
              status: xhr.status
            });
          }
        };
        xhr.onerror = function () {
          state.xhr = null;
          reject({
            code: "network_error",
            message: 'The upload of "' + item.name + '" was interrupted. Check your connection and try again.',
            status: 0
          });
        };
        xhr.ontimeout = function () {
          state.xhr = null;
          reject({
            code: "network_error",
            message: 'The upload of "' + item.name + '" took too long and was stopped. Check your connection and try again.',
            status: 0
          });
        };
        xhr.onabort = function () {
          state.xhr = null;
          reject({ code: "cancelled", message: "Cancelled", status: 0 });
        };
        xhr.send(item.file);
      });
    });
  }

  function handleSubmitError(err) {
    if (err && err.code === "draft_expired") {
      state.draftId = null;
      state.draftToken = null;
      state.staged.forEach(function (item) {
        item.itemId = null;
        item.status = "new";
        item.error = "";
        item.progress = 0;
      });
    }
    state.staged.forEach(function (item) {
      if (item.status === "uploading" || item.status === "adding") {
        item.status = "failed";
        item.error = C.errorMessage(err);
      }
    });
    renderStaged();
    progressTitle.textContent = "Sharing did not finish";
    progressDetail.textContent = "Your content is still here. Try again, or go back and edit.";
    submitError.textContent = C.errorMessage(err);
    submitError.hidden = false;
    progressActions.hidden = true;
    errorActions.hidden = false;
    switchSixBtn.hidden = !(err && err.code === "code_space_exhausted");
  }

  function showSuccess(result) {
    progressPanel.hidden = true;
    if (layout) layout.hidden = true;
    successPanel.hidden = false;
    state.result = result;

    codeDisplay.replaceChildren();
    String(result.code || "").split("").forEach(function (digit) {
      codeDisplay.appendChild(C.el("span", { class: "code-digit", text: digit }));
    });
    codeDisplay.setAttribute("aria-label", "Access code: " + String(result.code || "").split("").join(" "));

    resultLink.textContent = result.share_url || "";
    linkSection.hidden = !result.share_url;
    resultExpiry.textContent = result.expiry_label || C.formatCountdown(result.expiry_seconds || 0);
    resultExpiryExact.textContent = C.formatDateTime(result.expires_at) || "—";
    resultManage.href = result.manage_url || "#";
    if (qrImage) qrImage.src = result.qr_data_url || "";
    if (qrLink) qrLink.textContent = result.share_url || "";
    if (successStatus) {
      successStatus.textContent = "Share created. Access code " + String(result.code || "").split("").join(" ") + ".";
    }
    if (submitBtn) submitBtn.disabled = true;
    successPanel.scrollIntoView({ behavior: reduceMotion ? "auto" : "smooth", block: "start" });
  }

  function submit() {
    if (state.submitting || !state.staged.length) return;
    clearBuilderMessages();
    var run = ++state.run;
    function stale() { return run !== state.run; }

    state.submitting = true;
    state.staged.forEach(function (item) {
      if (item.status === "failed" || item.status === "uploading" || item.status === "adding") {
        item.status = item.itemId ? "done" : "new";
        item.error = "";
        item.progress = 0;
      }
    });
    if (submitBtn) submitBtn.disabled = true;
    builderView.hidden = true;
    if (settingsAside) settingsAside.hidden = true;
    if (layout) layout.classList.add("is-single");
    progressPanel.hidden = false;
    progressActions.hidden = false;
    errorActions.hidden = true;
    submitError.hidden = true;
    switchSixBtn.hidden = true;
    progressTitle.textContent = "Preparing your share";
    progressDetail.textContent = "Checking your content…";
    setOverall(0);

    (async function () {
      try {
        if (!state.draftId) {
          var draft = await C.api("/api/shares/", {
            method: "POST",
            json: { code_length: selectedCodeLength(), expiry_seconds: selectedExpiry() }
          });
          if (stale()) {
            C.api("/api/shares/" + draft.share_id + "/", {
              method: "DELETE",
              headers: { "X-Share-Token": draft.draft_token }
            }).catch(function () {});
            return;
          }
          state.draftId = draft.share_id;
          state.draftToken = draft.draft_token;
        } else {
          await patchSettings();
          if (stale()) return;
        }

        // 1. Add pasted text and code.
        for (var i = 0; i < state.staged.length; i += 1) {
          var item = state.staged[i];
          if (stale()) return;
          if (item.type !== "text" && item.type !== "code") continue;
          if (item.itemId) continue;
          item.status = "adding";
          renderStaged();
          progressTitle.textContent = "Saving text content";
          progressDetail.textContent = 'Adding "' + item.name + '"…';
          var textResult = await C.api("/api/shares/" + state.draftId + "/items/text/", {
            method: "POST",
            headers: { "X-Share-Token": state.draftToken },
            json: { item_type: item.type, content: item.content }
          });
          if (stale()) return;
          item.itemId = textResult.item.id;
          item.status = "done";
          renderStaged();
        }

        // 2. Upload files directly to private storage with real progress.
        var files = state.staged.filter(function (entry) { return entry.file && !entry.itemId; });
        var totalFileBytes = files.reduce(function (sum, entry) { return sum + entry.size; }, 0);
        var finishedBytes = 0;
        for (var j = 0; j < files.length; j += 1) {
          var fileItem = files[j];
          if (stale()) return;
          fileItem.status = "uploading";
          fileItem.error = "";
          fileItem.progress = 0;
          renderStaged();
          progressTitle.textContent = "Uploading files";
          progressDetail.textContent = 'Uploading "' + fileItem.name + '" (' + (j + 1) + " of " + files.length + ")…";
          await uploadOne(fileItem, function (loaded) {
            fileItem.progress = loaded;
            setOverall(Math.min(94, ((finishedBytes + loaded) / Math.max(1, totalFileBytes)) * 88));
          }, stale);
          if (stale()) return;
          finishedBytes += fileItem.size;
          fileItem.progress = fileItem.size;
          fileItem.status = "done";
          renderStaged();
          setOverall(Math.min(95, (finishedBytes / Math.max(1, totalFileBytes)) * 88 + 5));
        }

        // 3. Apply settings and generate the access code.
        if (stale()) return;
        progressTitle.textContent = "Generating access code";
        progressDetail.textContent = "Finalizing your share…";
        setOverall(97);
        await patchSettings();
        if (stale()) return;
        var result = await C.api("/api/shares/" + state.draftId + "/finalize/", {
          method: "POST",
          headers: { "X-Share-Token": state.draftToken },
          json: { include_link: true }
        });
        if (stale()) return;
        setOverall(100);
        showSuccess(result);
      } catch (err) {
        if (stale()) return;
        handleSubmitError(err);
      } finally {
        if (run === state.run) {
          state.submitting = false;
          state.xhr = null;
          if (builderView.hidden === false) updateSummary();
        }
      }
    })();
  }

  // ------------------------------------------------------------------
  // Buttons and events
  // ------------------------------------------------------------------
  tabs.forEach(function (tab, index) {
    tab.addEventListener("click", function () { activateTab(tab.getAttribute("data-tab")); });
    tab.addEventListener("keydown", function (event) {
      if (["ArrowRight", "ArrowLeft", "Home", "End"].indexOf(event.key) === -1) return;
      event.preventDefault();
      var nextIndex = index;
      if (event.key === "ArrowRight") nextIndex = (index + 1) % tabs.length;
      if (event.key === "ArrowLeft") nextIndex = (index - 1 + tabs.length) % tabs.length;
      if (event.key === "Home") nextIndex = 0;
      if (event.key === "End") nextIndex = tabs.length - 1;
      activateTab(tabs[nextIndex].getAttribute("data-tab"));
      tabs[nextIndex].focus();
    });
  });

  qsa("[data-dropzone]").forEach(wireDropzone);
  wireTextAdder("text");
  wireTextAdder("code");

  // Stop the browser from navigating when files are dropped outside a dropzone.
  function guardWindowDrop(event) {
    if (!event.target.closest || !event.target.closest("[data-dropzone]")) event.preventDefault();
  }
  ["dragover", "drop"].forEach(function (name) {
    window.addEventListener(name, guardWindowDrop);
  });
  if (C.onLeave) {
    C.onLeave(function () {
      ["dragover", "drop"].forEach(function (name) {
        window.removeEventListener(name, guardWindowDrop);
      });
    });
  }

  qsa("[data-code-length]").forEach(function (radio) {
    radio.addEventListener("change", function () {
      updateSummary();
      if (state.draftId && !state.submitting) {
        patchSettings().catch(function (err) { showBuilderError(C.errorMessage(err)); });
      }
    });
  });

  if (expirySelect) {
    expirySelect.addEventListener("change", function () {
      updateSummary();
      if (state.draftId && !state.submitting) {
        patchSettings().catch(function (err) { showBuilderError(C.errorMessage(err)); });
      }
    });
  }

  if (submitBtn) {
    submitBtn.addEventListener("click", function () { submit(); });
  }

  if (retryBtn) {
    retryBtn.addEventListener("click", function () { submit(); });
  }

  if (switchSixBtn) {
    switchSixBtn.addEventListener("click", function () {
      var six = app.querySelector('[data-code-length][value="6"]');
      if (six) six.checked = true;
      updateSummary();
      submit();
    });
  }

  if (editBackBtn) {
    editBackBtn.addEventListener("click", function () {
      if (state.submitting) return;
      errorActions.hidden = true;
      submitError.hidden = true;
      progressPanel.hidden = true;
      builderView.hidden = false;
      if (settingsAside) settingsAside.hidden = false;
      if (layout) layout.classList.remove("is-single");
      renderStaged();
    });
  }

  if (cancelBtn) {
    cancelBtn.addEventListener("click", function () {
      state.run += 1;
      state.submitting = false;
      if (state.xhr) {
        try { state.xhr.abort(); } catch (err) { /* ignore */ }
      }
      state.xhr = null;
      var draftId = state.draftId;
      var token = state.draftToken;
      state.draftId = null;
      state.draftToken = null;
      state.staged = [];
      state.result = null;
      if (draftId && token) {
        C.api("/api/shares/" + draftId + "/", {
          method: "DELETE",
          headers: { "X-Share-Token": token }
        }).catch(function () {});
      }
      progressPanel.hidden = true;
      errorActions.hidden = true;
      progressActions.hidden = false;
      submitError.hidden = true;
      builderView.hidden = false;
      if (settingsAside) settingsAside.hidden = false;
      if (layout) layout.classList.remove("is-single");
      renderStaged();
      notice("Share cancelled. Nothing was shared.");
    });
  }

  function copyWithFeedback(button, text, fallbackLabel) {
    C.copyText(text).then(function (ok) {
      if (ok) {
        if (!button._copyLabel) button._copyLabel = button.textContent || fallbackLabel;
        if (button._copyTimer) window.clearTimeout(button._copyTimer);
        button.textContent = "Copied";
        C.announce("Copied to clipboard.");
        button._copyTimer = window.setTimeout(function () {
          button._copyTimer = 0;
          button.textContent = button._copyLabel || fallbackLabel;
        }, 1600);
      } else {
        C.announce("Copy failed. Select the text and copy it manually.");
      }
    });
  }

  function resetCopyButton(button, fallbackLabel) {
    if (!button) return;
    if (button._copyTimer) {
      window.clearTimeout(button._copyTimer);
      button._copyTimer = 0;
    }
    button.textContent = button._copyLabel || fallbackLabel;
  }

  if (copyCodeBtn) {
    copyCodeBtn.addEventListener("click", function () {
      if (!state.result) return;
      copyWithFeedback(copyCodeBtn, state.result.code, "Copy Code");
    });
  }

  if (copyLinkBtn) {
    copyLinkBtn.addEventListener("click", function () {
      if (!state.result || !state.result.share_url) return;
      copyWithFeedback(copyLinkBtn, state.result.share_url, "Copy Link");
    });
  }

  if (showQrBtn && qrModal) {
    showQrBtn.addEventListener("click", function () {
      if (!state.result || !state.result.share_url) return;
      qrModal.hidden = false;
      qrModal.setAttribute("data-open", "true");
      if (qrCloseButtons.length) qrCloseButtons[0].focus();
    });
  }

  qrCloseButtons.forEach(function (button) {
    button.addEventListener("click", function () {
      if (!qrModal) return;
      qrModal.hidden = true;
      qrModal.removeAttribute("data-open");
      if (showQrBtn && !showQrBtn.hidden) showQrBtn.focus();
    });
  });

  function onDocumentKeydown(event) {
    if (event.key === "Escape" && qrModal && !qrModal.hidden) {
      qrModal.hidden = true;
      qrModal.removeAttribute("data-open");
      if (showQrBtn && !showQrBtn.hidden) showQrBtn.focus();
    }
  }
  document.addEventListener("keydown", onDocumentKeydown);

  if (newShareBtn) {
    newShareBtn.addEventListener("click", function () {
      if (state.submitting) return;
      state.run += 1;
      state.draftId = null;
      state.draftToken = null;
      state.staged = [];
      state.result = null;
      state.submitting = false;
      state.xhr = null;
      successPanel.hidden = true;
      progressPanel.hidden = true;
      errorActions.hidden = true;
      progressActions.hidden = false;
      submitError.hidden = true;
      if (layout) {
        layout.hidden = false;
        layout.classList.remove("is-single");
      }
      if (settingsAside) settingsAside.hidden = false;
      builderView.hidden = false;
      codeDisplay.replaceChildren();
      if (qrImage) qrImage.removeAttribute("src");
      if (qrLink) qrLink.textContent = "";
      if (qrModal) {
        qrModal.hidden = true;
        qrModal.removeAttribute("data-open");
      }
      resetCopyButton(copyCodeBtn, "Copy Code");
      resetCopyButton(copyLinkBtn, "Copy Link");
      qsa("[data-text-input]").forEach(function (area) {
        area.value = "";
        area.dispatchEvent(new Event("input", { bubbles: true }));
      });
      clearBuilderMessages();
      renderStaged();
      if (tabs.length) activateTab(tabs[0].getAttribute("data-tab"));
      app.scrollIntoView({ behavior: reduceMotion ? "auto" : "smooth", block: "start" });
    });
  }

  function onBeforeUnload(event) {
    if (state.submitting) {
      event.preventDefault();
      event.returnValue = "";
    }
  }
  window.addEventListener("beforeunload", onBeforeUnload);
  if (C.onLeave) {
    C.onLeave(function () {
      document.removeEventListener("keydown", onDocumentKeydown);
      window.removeEventListener("beforeunload", onBeforeUnload);
    });
  }
  renderStaged();
})();
