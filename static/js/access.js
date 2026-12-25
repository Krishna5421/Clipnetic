(function () {
  "use strict";

  var C = window.Clipnetic;
  var form = document.querySelector("[data-access-form]");
  if (!form) return;

  var boxes = Array.prototype.slice.call(form.querySelectorAll("[data-code-box]"));
  var toggles = Array.prototype.slice.call(form.querySelectorAll("[data-code-length]"));
  var submit = form.querySelector("[data-access-submit]");
  var errorEl = form.querySelector("[data-access-error]");
  var resultEl = document.querySelector("[data-access-result]");
  var reduceMotion = !!(window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches);

  var mode = 4;
  var busy = false;
  var active = true;
  var controller = null;

  function isLive() {
    return active && document.body.contains(form);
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

  function activeBoxes() {
    return boxes.slice(0, mode);
  }

  function currentCode() {
    return activeBoxes().map(function (box) { return box.value; }).join("");
  }

  function isComplete() {
    return /^\d+$/.test(currentCode()) && currentCode().length === mode;
  }

  function setError(message) {
    if (message) {
      errorEl.textContent = message;
      errorEl.hidden = false;
      activeBoxes().forEach(function (box) { box.setAttribute("aria-invalid", "true"); });
    } else {
      errorEl.textContent = "";
      errorEl.hidden = true;
      boxes.forEach(function (box) { box.removeAttribute("aria-invalid"); });
    }
  }

  function refresh() {
    boxes.forEach(function (box) {
      box.classList.toggle("is-filled", box.value !== "");
    });
    if (submit) submit.disabled = busy || !isComplete();
  }

  function focusBox(box) {
    if (!box) return;
    box.focus();
    if (box.select) {
      try { box.select(); } catch (err) { /* ignore */ }
    }
  }

  function focusNext(fromIndex) {
    for (var i = fromIndex + 1; i < mode; i += 1) {
      if (!boxes[i].value) { focusBox(boxes[i]); return; }
    }
    focusBox(boxes[mode - 1]);
  }

  function fillFrom(startIndex, digits) {
    var max = Math.min(mode, startIndex + digits.length);
    var last = startIndex;
    for (var i = startIndex, j = 0; i < max; i += 1, j += 1) {
      boxes[i].value = digits.charAt(j);
      last = i;
    }
    refresh();
    if (last + 1 < mode) focusBox(boxes[last + 1]);
    else focusBox(boxes[last]);
  }

  function setDigit(index, digit) {
    boxes[index].value = digit;
    setError("");
    refresh();
    focusNext(index);
  }

  // ------------------------------------------------------------------
  // 4 / 6 digit mode switching
  // The toggle thumb, the four boxes and the two extra boxes share the
  // same 200 ms CSS transition, so every change redirects immediately.
  // ------------------------------------------------------------------
  function updateLabels() {
    boxes.forEach(function (box, index) {
      var total = index < mode ? mode : 6;
      box.setAttribute("aria-label", "Digit " + (index + 1) + " of " + total);
      box.setAttribute("enterkeyhint", index === mode - 1 ? "done" : "next");
    });
  }

  function syncExtras() {
    boxes.forEach(function (box, index) {
      if (index < 4) return;
      var hidden = mode !== 6;
      box.tabIndex = hidden ? -1 : 0;
      if (hidden) box.setAttribute("aria-hidden", "true");
      else box.removeAttribute("aria-hidden");
    });
  }

  function applyMode() {
    form.setAttribute("data-code-length", String(mode));
    updateLabels();
    syncExtras();
  }

  function switchMode(next) {
    next = Number(next) === 6 ? 6 : 4;
    if (next === mode) return;
    var focusIndex = boxes.indexOf(document.activeElement);
    mode = next;
    applyMode();
    setError("");
    refresh();
    if (focusIndex >= mode) focusBox(boxes[mode - 1]);
  }

  toggles.forEach(function (radio) {
    radio.addEventListener("change", function () {
      if (!radio.checked || busy) return;
      switchMode(radio.value);
    });
  });

  // ------------------------------------------------------------------
  // Digit box input behavior
  // ------------------------------------------------------------------
  boxes.forEach(function (box, index) {
    box.addEventListener("keydown", function (event) {
      if (busy) {
        if (event.key !== "Tab") event.preventDefault();
        return;
      }
      var key = event.key;
      var mod = event.ctrlKey || event.metaKey || event.altKey;

      if (!mod && key.length === 1) {
        if (!/[0-9]/.test(key)) {
          event.preventDefault();
          return;
        }
        event.preventDefault();
        setDigit(index, key);
        return;
      }
      if (key === "Backspace") {
        event.preventDefault();
        if (box.value) {
          box.value = "";
        } else if (index > 0) {
          boxes[index - 1].value = "";
          focusBox(boxes[index - 1]);
        }
        setError("");
        refresh();
        return;
      }
      if (key === "Delete") {
        event.preventDefault();
        box.value = "";
        setError("");
        refresh();
        return;
      }
      if (key === "ArrowLeft") {
        event.preventDefault();
        if (index > 0) focusBox(boxes[index - 1]);
        return;
      }
      if (key === "ArrowRight") {
        event.preventDefault();
        if (index < mode - 1) focusBox(boxes[index + 1]);
        return;
      }
      if (key === "Home") {
        event.preventDefault();
        focusBox(boxes[0]);
        return;
      }
      if (key === "End") {
        event.preventDefault();
        focusBox(boxes[mode - 1]);
        return;
      }
      if (key === "Enter") {
        if (!isComplete()) event.preventDefault();
      }
    });

    box.addEventListener("input", function () {
      if (busy) {
        box.value = "";
        return;
      }
      var digits = box.value.replace(/\D+/g, "");
      if (!digits) {
        box.value = "";
        setError("");
        refresh();
        return;
      }
      if (digits.length > 1) {
        fillFrom(index, digits.slice(0, mode - index));
        setError("");
        return;
      }
      setDigit(index, digits.charAt(0));
    });

    box.addEventListener("paste", function (event) {
      if (busy) {
        event.preventDefault();
        return;
      }
      var clipboard = event.clipboardData || window.clipboardData;
      var raw = clipboard ? clipboard.getData("text") : "";
      var digits = String(raw || "").replace(/\D+/g, "");
      event.preventDefault();
      if (!digits) return;
      setError("");
      fillFrom(index, digits.slice(0, mode - index));
    });

    box.addEventListener("focus", function () {
      // Selecting an existing digit makes replacement immediate.
      if (box.value && box.select) {
        try { box.select(); } catch (err) { /* ignore */ }
      }
    });
  });

  // ------------------------------------------------------------------
  // Submit and retrieve
  // ------------------------------------------------------------------
  form.addEventListener("submit", function (event) {
    event.preventDefault();
    if (busy || !isLive()) return;
    var code = currentCode();
    if (code.length !== mode || !/^\d+$/.test(code)) {
      setError(mode === 4 ? "Enter all 4 digits of the access code." : "Enter all 6 digits of the access code.");
      var empty = activeBoxes().filter(function (box) { return !box.value; })[0];
      focusBox(empty || activeBoxes()[mode - 1]);
      return;
    }

    busy = true;
    submit.disabled = true;
    submit.classList.add("is-busy");
    submit.setAttribute("aria-busy", "true");
    var originalLabel = submit.textContent;
    submit.textContent = "Retrieving…";
    boxes.forEach(function (box) { box.readOnly = true; });
    toggles.forEach(function (radio) { radio.disabled = true; });
    setError("");

    controller = typeof AbortController !== "undefined" ? new AbortController() : null;
    C.api("/api/retrieve/", {
      method: "POST",
      json: { code: code },
      signal: controller ? controller.signal : undefined
    })
      .then(function (payload) {
        if (!isLive()) return;
        resultEl.hidden = true;
        resultEl.replaceChildren();
        window.ClipneticView.render(resultEl, payload);
        if (resultEl.scrollIntoView) {
          resultEl.scrollIntoView({ behavior: reduceMotion ? "auto" : "smooth", block: "start" });
        }
      })
      .catch(function (err) {
        if (!isLive() || (err && err.code === "cancelled")) return;
        resultEl.hidden = true;
        resultEl.replaceChildren();
        setError(C.errorMessage(err));
      })
      .then(function () {
        controller = null;
        if (!isLive()) return;
        busy = false;
        submit.classList.remove("is-busy");
        submit.removeAttribute("aria-busy");
        submit.textContent = originalLabel;
        boxes.forEach(function (box) { box.readOnly = false; });
        toggles.forEach(function (radio) { radio.disabled = false; });
        refresh();
      });
  });

  mode = 4;
  applyMode();
  refresh();
})();
