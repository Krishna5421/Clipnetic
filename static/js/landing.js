(function () {
  "use strict";

  // A stale copy of this script can finish loading after the page has changed.
  if (!document.querySelector("[data-orbit-stage]") && !document.querySelector("[data-reveal]")) return;

  var C = window.Clipnetic || {};
  var html = document.documentElement;
  var reduceMotion = !!(window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches);
  var slowDevice = !!(window.matchMedia && window.matchMedia("(update: slow)").matches);
  var orbitSync = null;

  // Pause decorative animation while the tab is not visible.
  function onVisibility() {
    html.classList.toggle("is-page-hidden", !!document.hidden);
    if (orbitSync) orbitSync();
  }
  document.addEventListener("visibilitychange", onVisibility);
  if (C.onLeave) {
    C.onLeave(function () {
      document.removeEventListener("visibilitychange", onVisibility);
      html.classList.remove("is-page-hidden");
    });
  }
  onVisibility();

  // ------------------------------------------------------------------
  // Interactive sharing orbit
  // ------------------------------------------------------------------
  var stage = document.querySelector("[data-orbit-stage]");
  if (stage) {
    var cards = Array.prototype.slice.call(stage.querySelectorAll("[data-orbit-card]"));
    var hoverTimer = 0;

    function slotOf(card) {
      return card.closest ? card.closest("[data-orbit-slot]") : null;
    }

    function setHover(type) {
      stage.setAttribute("data-hover", type || "");
      Array.prototype.forEach.call(stage.querySelectorAll("[data-orbit-slot]"), function (slot) {
        var card = slot.querySelector("[data-orbit-card]");
        slot.classList.toggle("is-hovered", !!type && !!card && card.getAttribute("data-orbit-card") === type);
      });
    }

    function setSelected(type) {
      stage.setAttribute("data-selected", type || "");
      cards.forEach(function (card) {
        var on = card.getAttribute("data-orbit-card") === type;
        card.setAttribute("aria-pressed", on ? "true" : "false");
        var slot = slotOf(card);
        if (slot) slot.classList.toggle("is-selected", on);
      });
    }

    cards.forEach(function (card) {
      var type = card.getAttribute("data-orbit-card");

      card.addEventListener("pointerenter", function (event) {
        if (event.pointerType === "touch") return;
        window.clearTimeout(hoverTimer);
        setHover(type);
      });
      card.addEventListener("pointerleave", function (event) {
        if (event.pointerType === "touch") return;
        hoverTimer = window.setTimeout(function () { setHover(stage.getAttribute("data-selected") || ""); }, 0);
      });
      card.addEventListener("focus", function () { setHover(type); });
      card.addEventListener("blur", function () {
        window.setTimeout(function () {
          if (!stage.contains(document.activeElement)) setHover(stage.getAttribute("data-selected") || "");
        }, 0);
      });
      card.addEventListener("click", function () {
        var current = stage.getAttribute("data-selected") || "";
        setSelected(current === type ? "" : type);
        setHover(stage.getAttribute("data-selected") || "");
      });
    });

    if (C.onLeave) {
      C.onLeave(function () {
        window.clearTimeout(hoverTimer);
        hoverTimer = 0;
      });
    }

    // Move the four cards clockwise around the fixed hub: one revolution
    // every 30 seconds. Each card keeps its own upright transform; only the
    // slot position changes, so hover and selection never touch the orbit.
    orbitSync = (function () {
      if (reduceMotion || slowDevice) return null;

      var slots = Array.prototype.slice.call(stage.querySelectorAll("[data-orbit-slot]"));
      var track = stage.querySelector(".orbit-track");
      var hub = stage.querySelector(".orbit-hub");
      var BASE = { images: 315, text: 45, code: 135, files: 225 };
      var SHAPES = [2.6, 3, 3.5, 4, 4.5, 5, 6, 8];
      var DURATION = 30000;
      var STEPS = 64;
      var STEP = (Math.PI * 2) / STEPS;
      var parts = [];
      var rx = 0;
      var ry = 0;
      var exp = 2 / SHAPES[0];
      var elapsed = 0;
      var lastTs = 0;
      var rafId = 0;
      var offscreen = false;

      slots.forEach(function (slot) {
        var card = slot.querySelector("[data-orbit-card]");
        if (!card) return;
        var type = card.getAttribute("data-orbit-card");
        parts.push({
          slot: slot,
          card: card,
          base: BASE[type] || 0,
          link: stage.querySelector(".orbit-link--" + type)
        });
      });
      if (!parts.length) return null;

      function buildTrack(cx, cy, radiusX, radiusY) {
        var d = "";
        for (var i = 0; i < STEPS; i += 1) {
          var a = i * STEP;
          var sn = Math.sin(a);
          var cs = Math.cos(a);
          var x = cx + radiusX * Math.sign(sn) * Math.pow(Math.abs(sn), exp);
          var y = cy - radiusY * Math.sign(cs) * Math.pow(Math.abs(cs), exp);
          d += (i === 0 ? "M" : "L") + x.toFixed(1) + " " + y.toFixed(1);
        }
        return d + "Z";
      }

      // Shortest gap between a card and the hub's outer decorative ring at
      // one orbit angle. Rounded corners are included so a card can pass
      // close to the hub without touching it.
      function clearanceAt(rad, p, cardW, cardH, cardR, hubW) {
        var ring = hubW * 0.09;
        var ringHalf = hubW / 2 + ring;
        var ringRadius = 0.35 * (hubW + 2 * ring);
        var coreHub = Math.max(0, ringHalf - ringRadius);
        var coreCardX = Math.max(0, cardW / 2 - cardR);
        var coreCardY = Math.max(0, cardH / 2 - cardR);
        var dx = rx * Math.sign(Math.sin(rad)) * Math.pow(Math.abs(Math.sin(rad)), p);
        var dy = -ry * Math.sign(Math.cos(rad)) * Math.pow(Math.abs(Math.cos(rad)), p);
        var gx = Math.max(0, Math.abs(dx) - (coreHub + coreCardX));
        var gy = Math.max(0, Math.abs(dy) - (coreHub + coreCardY));
        return Math.hypot(gx, gy) - ringRadius - cardR;
      }

      function pickShape(cardW, cardH, cardR, hubW) {
        var chosen = SHAPES[SHAPES.length - 1];
        for (var i = 0; i < SHAPES.length; i += 1) {
          var p = 2 / SHAPES[i];
          var best = Infinity;
          for (var a = 0; a <= 90; a += 1) {
            best = Math.min(best, clearanceAt(a * Math.PI / 180, p, cardW, cardH, cardR, hubW));
          }
          if (best >= 2) { chosen = SHAPES[i]; break; }
        }
        exp = 2 / chosen;
      }

      function layout() {
        var w = stage.clientWidth;
        var h = stage.clientHeight;
        if (!w || !h) return;
        var cardW = 0;
        var cardH = 0;
        parts.forEach(function (part) {
          cardW = Math.max(cardW, part.card.offsetWidth);
          cardH = Math.max(cardH, part.card.offsetHeight);
        });
        var margin = Math.max(6, w * 0.015);
        rx = Math.max(0, w / 2 - cardW / 2 - margin);
        ry = Math.max(0, h / 2 - cardH / 2 - margin);
        var cardR = parseFloat(window.getComputedStyle(parts[0].card).borderTopLeftRadius) || 16;
        var hubW = hub ? hub.offsetWidth : w * 0.255;
        pickShape(cardW, cardH, cardR, hubW);
        stage.setAttribute("data-orbit-exponent", exp.toFixed(3));
        if (track) {
          track.setAttribute("d", buildTrack(240, 240, rx * (480 / w), ry * (480 / h)));
        }
      }

      function progress() {
        return (elapsed / DURATION * 360) % 360;
      }

      function place() {
        if (!rx || !ry) return;
        var delta = progress();
        parts.forEach(function (part) {
          var rad = (part.base + delta) * Math.PI / 180;
          var sn = Math.sin(rad);
          var cs = Math.cos(rad);
          var x = rx * Math.sign(sn) * Math.pow(Math.abs(sn), exp);
          var y = -ry * Math.sign(cs) * Math.pow(Math.abs(cs), exp);
          part.slot.style.transform =
            "translate(calc(-50% + " + x.toFixed(2) + "px), calc(-50% + " + y.toFixed(2) + "px))";
          if (part.link) {
            if (delta > 0.001) part.link.setAttribute("transform", "rotate(" + delta.toFixed(2) + " 240 240)");
            else part.link.removeAttribute("transform");
          }
        });
      }

      function canRun() {
        return !offscreen && !document.hidden;
      }

      function frame(now) {
        rafId = 0;
        if (!canRun()) {
          lastTs = 0;
          return;
        }
        if (lastTs) elapsed += Math.min(now - lastTs, 100);
        lastTs = now;
        place();
        rafId = window.requestAnimationFrame(frame);
      }

      function sync() {
        if (canRun()) {
          if (!rafId) {
            lastTs = 0;
            rafId = window.requestAnimationFrame(frame);
          }
        } else if (rafId) {
          window.cancelAnimationFrame(rafId);
          rafId = 0;
          lastTs = 0;
        } else {
          lastTs = 0;
        }
      }

      function relayout() {
        layout();
        place();
      }

      stage.classList.add("is-orbiting");
      layout();
      place();

      // Pause the orbit while the illustration is outside the viewport.
      if ("IntersectionObserver" in window) {
        var orbitObserver = new IntersectionObserver(
          function (entries) {
            entries.forEach(function (entry) {
              offscreen = !entry.isIntersecting;
            });
            sync();
          },
          { threshold: 0.05 }
        );
        orbitObserver.observe(stage);
      }

      if ("ResizeObserver" in window) {
        var resizeObserver = new ResizeObserver(relayout);
        resizeObserver.observe(stage);
        parts.forEach(function (part) { resizeObserver.observe(part.card); });
      } else {
        window.addEventListener("resize", relayout);
      }

      function teardown() {
        if (rafId) {
          window.cancelAnimationFrame(rafId);
          rafId = 0;
        }
        if (orbitObserver) orbitObserver.disconnect();
        if (resizeObserver) resizeObserver.disconnect();
        window.removeEventListener("resize", relayout);
      }
      if (C.onLeave) C.onLeave(teardown);

      sync();
      return sync;
    })();
  }

  // ------------------------------------------------------------------
  // Scroll reveal for sections below the hero
  // ------------------------------------------------------------------
  if (reduceMotion || !("IntersectionObserver" in window)) return;

  var items = Array.prototype.slice.call(document.querySelectorAll("[data-reveal]"));
  if (!items.length) return;

  // Stagger the reveal delay for children of a group container.
  Array.prototype.forEach.call(document.querySelectorAll("[data-reveal-group]"), function (group) {
    Array.prototype.forEach.call(group.children, function (child, index) {
      if (!child.hasAttribute("data-reveal")) return;
      child.style.setProperty("--reveal-delay", Math.min(index, 6) * 70 + "ms");
    });
  });

  // Only hide content that starts below the fold, so nothing can flash and
  // content stays visible if this script does not run. Read every rect first,
  // then apply classes together to avoid repeated forced layouts.
  var viewportLimit = window.innerHeight * 0.92;
  var pending = [];
  items.forEach(function (node) {
    if (node.getBoundingClientRect().top > viewportLimit) pending.push(node);
  });
  pending.forEach(function (node) {
    node.classList.add("reveal-ready");
  });
  if (!pending.length) return;

  var observer = new IntersectionObserver(
    function (entries) {
      entries.forEach(function (entry) {
        if (!entry.isIntersecting) return;
        entry.target.classList.add("is-visible");
        observer.unobserve(entry.target);
      });
    },
    { rootMargin: "0px 0px -6% 0px", threshold: 0.08 }
  );

  pending.forEach(function (node) {
    observer.observe(node);
  });
  if (C.onLeave) {
    C.onLeave(function () { observer.disconnect(); });
  }
})();
