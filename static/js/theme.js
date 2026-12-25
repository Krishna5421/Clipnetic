(function () {
  "use strict";

  var STORAGE_KEY = "clipnetic-theme";
  var USED_KEY = "clipnetic-lamp-used";
  var html = document.documentElement;
  var handle = document.querySelector("[data-lamp]");
  if (!handle) return;
  var lamp = handle.closest ? handle.closest(".lamp") || handle.parentNode : handle.parentNode;
  if (!lamp) return;

  var reduceMotion = !!(window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches);

  // Pull mechanics. The ceiling mount and shade never move: only the chain
  // height (and the handle at its end) changes through --lamp-pull.
  var PULL_THRESHOLD = 26; // pixels of downward travel needed to switch
  var MAX_PULL = 60; // maximum visible chain extension
  var KEY_PULL_MS = 340; // how long Space/Enter must be held for a keyboard pull
  var DOUBLE_TOGGLE_MS = 400;

  var dragging = false;
  var activePointer = null;
  var startY = 0;
  var pullDistance = 0;
  var lastToggleAt = 0;
  var keyPulling = false;
  var keyStart = 0;
  var flashTimer = null;

  function currentTheme() {
    return html.getAttribute("data-theme") === "light" ? "light" : "dark";
  }

  function setPull(distance) {
    var value = Math.max(0, Math.min(MAX_PULL, distance));
    pullDistance = value;
    lamp.style.setProperty("--lamp-pull", value + "px");
    lamp.classList.toggle("is-armed", value >= PULL_THRESHOLD);
  }

  function resetPull() {
    dragging = false;
    activePointer = null;
    lamp.classList.remove("is-dragging");
    lamp.classList.remove("is-armed");
    lamp.style.setProperty("--lamp-pull", "0px");
    pullDistance = 0;
  }

  function markHintUsed() {
    lamp.classList.add("is-used");
    try {
      window.localStorage.setItem(USED_KEY, "1");
    } catch (err) {
      /* storage may be disabled; the hint still hides for this page */
    }
  }

  function applyTheme(theme, persist) {
    html.setAttribute("data-theme", theme);
    var meta = document.querySelector('meta[name="theme-color"]');
    if (meta) meta.setAttribute("content", theme === "light" ? "#F7F9F5" : "#101412");
    handle.setAttribute("aria-pressed", theme === "light" ? "true" : "false");
    handle.setAttribute(
      "aria-label",
      theme === "light"
        ? "Pull the chain to switch to dark theme"
        : "Pull the chain to switch to light theme"
    );
    if (persist) {
      try {
        window.localStorage.setItem(STORAGE_KEY, theme);
      } catch (err) {
        /* storage may be disabled; the toggle still works for this page */
      }
    }
  }

  function flashBulb() {
    if (flashTimer) window.clearTimeout(flashTimer);
    lamp.classList.remove("is-flash");
    // Restart the short lamp response animation.
    void lamp.offsetWidth;
    lamp.classList.add("is-flash");
    flashTimer = window.setTimeout(function () {
      lamp.classList.remove("is-flash");
      flashTimer = null;
    }, 640);
  }

  function completePull() {
    var now = new Date().getTime();
    if (now - lastToggleAt < DOUBLE_TOGGLE_MS) return;
    lastToggleAt = now;
    var next = currentTheme() === "light" ? "dark" : "light";
    applyTheme(next, true);
    flashBulb();
    markHintUsed();
  }

  function cancelKeyPull() {
    keyPulling = false;
    lamp.classList.remove("is-dragging");
    lamp.classList.remove("is-keyboard-pulling");
  }

  applyTheme(currentTheme(), false);

  try {
    if (window.localStorage.getItem(USED_KEY) === "1") lamp.classList.add("is-used");
  } catch (err) {
    /* ignore disabled storage */
  }

  // ------------------------------------------------------------------
  // Pointer drag: only the pull handle receives this interaction.
  // A plain click, tap or hover never changes the theme.
  // ------------------------------------------------------------------
  handle.addEventListener("pointerdown", function (event) {
    if (event.pointerType === "mouse" && event.button !== 0) return;
    if (dragging) return;
    cancelKeyPull();
    dragging = true;
    activePointer = event.pointerId;
    startY = event.clientY;
    lamp.classList.add("is-dragging");
    setPull(0);
    try {
      handle.setPointerCapture(event.pointerId);
    } catch (err) {
      /* pointer capture is optional */
    }
  });

  handle.addEventListener("pointermove", function (event) {
    if (!dragging || event.pointerId !== activePointer) return;
    setPull(event.clientY - startY);
  });

  function endPointerPull(event, allowToggle) {
    if (!dragging || event.pointerId !== activePointer) return;
    var distance = pullDistance;
    dragging = false;
    activePointer = null;
    try {
      if (handle.hasPointerCapture && handle.hasPointerCapture(event.pointerId)) {
        handle.releasePointerCapture(event.pointerId);
      }
    } catch (err) {
      /* ignore */
    }
    resetPull();
    if (allowToggle && distance >= PULL_THRESHOLD) completePull();
  }

  handle.addEventListener("pointerup", function (event) {
    endPointerPull(event, true);
  });

  handle.addEventListener("pointercancel", function (event) {
    if (dragging && event.pointerId === activePointer) resetPull();
  });

  handle.addEventListener("lostpointercapture", function (event) {
    if (dragging && event.pointerId === activePointer) resetPull();
  });

  // Click and tap do nothing on purpose. The theme changes only after a pull.
  handle.addEventListener("click", function (event) {
    event.preventDefault();
  });

  // ------------------------------------------------------------------
  // Keyboard: hold Space or Enter to pull the chain down, release to switch.
  // A quick key tap is shorter than KEY_PULL_MS and does nothing.
  // The chain movement is a CSS transition, so it does not rely on timers.
  // ------------------------------------------------------------------
  handle.addEventListener("keydown", function (event) {
    if (event.key !== " " && event.key !== "Enter") return;
    event.preventDefault();
    if (dragging || keyPulling || event.repeat) return;
    keyPulling = true;
    keyStart = new Date().getTime();
    lamp.classList.add("is-dragging");
    lamp.classList.add("is-keyboard-pulling");
  });

  handle.addEventListener("keyup", function (event) {
    if (event.key !== " " && event.key !== "Enter") return;
    event.preventDefault();
    if (!keyPulling) return;
    var reached = new Date().getTime() - keyStart >= KEY_PULL_MS - 20;
    cancelKeyPull();
    resetPull();
    if (reached) completePull();
  });

  handle.addEventListener("blur", function () {
    if (keyPulling) {
      cancelKeyPull();
      resetPull();
    }
  });
})();
