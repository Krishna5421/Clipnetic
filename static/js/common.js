(function () {
  "use strict";

  var Clipnetic = window.Clipnetic || {};

  function getCookie(name) {
    var cookies = document.cookie ? document.cookie.split(";") : [];
    for (var i = 0; i < cookies.length; i += 1) {
      var part = cookies[i].trim();
      if (part.indexOf(name + "=") === 0) {
        return decodeURIComponent(part.slice(name.length + 1));
      }
    }
    return "";
  }

  function fallbackMessage(status) {
    if (status === 400) return "The request could not be processed.";
    if (status === 401) return "Sign in with Google to continue.";
    if (status === 403) return "Your session expired or the request could not be verified. Refresh the page and try again.";
    if (status === 404) return "The requested content was not found.";
    if (status === 413) return "This content is larger than the allowed limit.";
    if (status === 429) return "Too many requests. Please wait and try again.";
    if (status >= 500) return "Something went wrong on our side. Please try again.";
    return "Something went wrong. Please try again.";
  }

  // Every API request has a time limit, so a dead connection can never leave
  // a button disabled or a form stuck in a loading state.
  var API_TIMEOUT = 30000;

  function api(path, options) {
    options = options || {};
    var method = (options.method || "GET").toUpperCase();
    var headers = Object.assign({ Accept: "application/json" }, options.headers || {});
    var init = { method: method, credentials: "same-origin", headers: headers };

    if (method !== "GET" && method !== "HEAD") {
      var csrf = getCookie("csrftoken");
      if (csrf) headers["X-CSRFToken"] = csrf;
    }
    if (options.json !== undefined) {
      headers["Content-Type"] = "application/json";
      init.body = JSON.stringify(options.json);
    }

    var timeoutMs = options.timeout === undefined ? API_TIMEOUT : Number(options.timeout) || 0;
    var controller = typeof AbortController !== "undefined" ? new AbortController() : null;
    var callerSignal = options.signal || null;
    var timer = 0;
    var timedOut = false;
    var cancelled = false;

    function abortRequest() {
      if (controller) {
        try { controller.abort(); } catch (err) { /* ignore */ }
      }
    }
    function onCallerAbort() {
      cancelled = true;
      abortRequest();
    }
    if (callerSignal) {
      if (callerSignal.aborted) onCallerAbort();
      else callerSignal.addEventListener("abort", onCallerAbort, { once: true });
    }
    if (controller) {
      init.signal = controller.signal;
      if (timeoutMs > 0) {
        timer = window.setTimeout(function () {
          timedOut = true;
          abortRequest();
        }, timeoutMs);
      }
    }
    function clearRequestTimer() {
      if (timer) {
        window.clearTimeout(timer);
        timer = 0;
      }
      if (callerSignal) callerSignal.removeEventListener("abort", onCallerAbort);
    }

    return fetch(path, init).then(
      function (response) {
        return response.text().then(
          function (text) {
            clearRequestTimer();
            var data = null;
            if (text) {
              try {
                data = JSON.parse(text);
              } catch (err) {
                data = null;
              }
            }
            if (!response.ok) {
              var detail = data && data.error ? data.error : {};
              var retryAfter = parseInt(response.headers.get("Retry-After") || "0", 10) || 0;
              throw {
                code: detail.code || "request_failed",
                message: detail.message || fallbackMessage(response.status),
                status: response.status,
                details: detail.details || null,
                retryAfter: retryAfter
              };
            }
            return data === null ? {} : data;
          },
          function () {
            clearRequestTimer();
            throw {
              code: cancelled ? "cancelled" : "network_error",
              message: cancelled
                ? "The request was cancelled."
                : "Could not reach the server. Check your connection and try again.",
              status: 0
            };
          }
        );
      },
      function () {
        clearRequestTimer();
        if (timedOut) {
          throw {
            code: "timeout",
            message: "The request took too long. Check your connection and try again.",
            status: 0
          };
        }
        if (cancelled) {
          throw { code: "cancelled", message: "The request was cancelled.", status: 0 };
        }
        throw {
          code: "network_error",
          message: "Could not reach the server. Check your connection and try again.",
          status: 0
        };
      }
    );
  }

  function errorMessage(err) {
    if (err && typeof err.message === "string" && err.message) return err.message;
    return "Something went wrong. Please try again.";
  }

  function legacyCopy(text) {
    var area = document.createElement("textarea");
    area.value = text;
    area.setAttribute("readonly", "");
    area.style.position = "fixed";
    area.style.top = "-1000px";
    area.style.left = "-1000px";
    area.style.opacity = "0";
    document.body.appendChild(area);
    area.select();
    var ok = false;
    try {
      ok = document.execCommand("copy");
    } catch (err) {
      ok = false;
    }
    document.body.removeChild(area);
    return ok;
  }

  function copyText(text) {
    var value = text === null || text === undefined ? "" : String(text);
    if (navigator.clipboard && window.isSecureContext) {
      return navigator.clipboard.writeText(value).then(
        function () { return true; },
        function () { return legacyCopy(value); }
      );
    }
    return Promise.resolve(legacyCopy(value));
  }

  var announceTimer = 0;
  function announce(message) {
    var region = document.getElementById("toast-region");
    if (!region) return;
    if (announceTimer) window.clearTimeout(announceTimer);
    region.textContent = "";
    announceTimer = window.setTimeout(function () {
      announceTimer = 0;
      region.textContent = message || "";
    }, 30);
  }

  function formatBytes(value) {
    var amount = Number(value) || 0;
    var KB = 1024;
    var MB = 1024 * 1024;
    if (amount < KB) return Math.round(amount) + " B";
    if (amount < MB) {
      var kb = amount / KB;
      return (kb >= 10 ? kb.toFixed(0) : kb.toFixed(1)) + " KB";
    }
    var mb = amount / MB;
    return (mb >= 10 ? mb.toFixed(1) : mb.toFixed(2)) + " MB";
  }

  function formatCountdown(seconds) {
    var total = Math.max(0, Math.floor(Number(seconds) || 0));
    if (total <= 0) return "Expired";
    var days = Math.floor(total / 86400);
    var hours = Math.floor((total % 86400) / 3600);
    var minutes = Math.floor((total % 3600) / 60);
    var secs = total % 60;
    var parts = [];
    if (days) parts.push(days + "d");
    if (days || hours) parts.push(hours + "h");
    if (days || hours || minutes) parts.push(minutes + "m");
    parts.push((secs < 10 && (days || hours || minutes) ? "0" : "") + secs + "s");
    return parts.join(" ");
  }

  function formatDateTime(value) {
    if (!value) return "";
    var date = value instanceof Date ? value : new Date(value);
    if (isNaN(date.getTime())) return "";
    try {
      return date.toLocaleString(undefined, {
        year: "numeric",
        month: "short",
        day: "numeric",
        hour: "2-digit",
        minute: "2-digit"
      });
    } catch (err) {
      return date.toLocaleString();
    }
  }

  function localizeTimes() {
    var nodes = document.querySelectorAll("[data-local-time]");
    Array.prototype.forEach.call(nodes, function (node) {
      var raw = node.getAttribute("data-local-time");
      var text = formatDateTime(raw);
      if (text) {
        node.textContent = text;
        node.setAttribute("datetime", raw);
      }
    });
  }

  function bindNav() {
    var toggle = document.querySelector("[data-nav-toggle]");
    var panel = document.querySelector("[data-nav]");
    if (!toggle || !panel) return;

    function setOpen(open) {
      panel.classList.toggle("is-open", open);
      toggle.setAttribute("aria-expanded", open ? "true" : "false");
      document.documentElement.classList.toggle("nav-open", open);
    }

    toggle.addEventListener("click", function () {
      setOpen(!panel.classList.contains("is-open"));
    });

    panel.addEventListener("click", function (event) {
      var link = event.target.closest ? event.target.closest("a") : null;
      if (link) setOpen(false);
    });

    document.addEventListener("keydown", function (event) {
      if (event.key === "Escape" && panel.classList.contains("is-open")) {
        setOpen(false);
        toggle.focus();
      }
    });
  }

  function el(tag, attrs, children) {
    var node = document.createElement(tag);
    if (attrs) {
      Object.keys(attrs).forEach(function (key) {
        var value = attrs[key];
        if (value === null || value === undefined || value === false) return;
        if (key === "text") {
          node.textContent = value;
        } else if (key === "class") {
          node.className = value;
        } else if (key === "on") {
          Object.keys(value).forEach(function (evt) {
            node.addEventListener(evt, value[evt]);
          });
        } else if (value === true) {
          node.setAttribute(key, "");
        } else {
          node.setAttribute(key, String(value));
        }
      });
    }
    if (children !== null && children !== undefined) {
      var list = Array.isArray(children) ? children : [children];
      list.forEach(function (child) {
        if (child === null || child === undefined || child === false) return;
        if (typeof child === "string" || typeof child === "number") {
          node.appendChild(document.createTextNode(String(child)));
        } else {
          node.appendChild(child);
        }
      });
    }
    return node;
  }

  function onReady(fn) {
    if (document.readyState === "loading") {
      document.addEventListener("DOMContentLoaded", fn);
    } else {
      fn();
    }
  }

  // ------------------------------------------------------------------
  // Page lifecycle: the landing page script registers cleanup here so a
  // partial visit to About never leaves timers, observers or listeners.
  // ------------------------------------------------------------------
  var leaveHandlers = [];

  function onLeave(handler) {
    if (typeof handler === "function") leaveHandlers.push(handler);
  }

  function runLeaveHandlers() {
    var handlers = leaveHandlers;
    leaveHandlers = [];
    handlers.forEach(function (handler) {
      try {
        handler();
      } catch (err) {
        /* a cleanup failure must not block navigation */
      }
    });
  }

  // ------------------------------------------------------------------
  // Partial navigation for the two static information pages only:
  // Home (/) and About (/about/). Quick Share, Access, Account and the
  // sign-in page always use normal browser navigation, so forms, uploads,
  // redirects, history and leave warnings stay fully reliable.
  // ------------------------------------------------------------------
  var PARTIAL_PAGES = { "/": 1, "/about/": 1 };
  var CACHE_TTL = 15000;
  var MAX_CACHE_ENTRIES = 4;
  var NAV_TIMEOUT = 9000;
  var SCRIPT_TIMEOUT = 8000;
  var PROGRESS_DELAY = 120;

  var router = {
    enabled: !!(window.fetch && window.history && window.history.pushState && window.DOMParser && window.Promise),
    cache: {},
    cacheKeys: [],
    token: 0,
    lastHref: stripHash(location.href)
  };
  var inflightPages = {};
  var progressTimer = 0;
  var progressBar = null;

  function stripHash(href) {
    var index = href.indexOf("#");
    return index === -1 ? href : href.slice(0, index);
  }

  function isPartialPath(pathname) {
    return Object.prototype.hasOwnProperty.call(PARTIAL_PAGES, pathname);
  }

  function isPartialUrl(url) {
    return url.origin === location.origin && isPartialPath(url.pathname) && url.search === "";
  }

  function canNavigatePartially(url) {
    return router.enabled && isPartialPath(location.pathname) && isPartialUrl(url);
  }

  function isMemberDocument(doc) {
    return !!doc.querySelector(".site-header .nav-account");
  }

  function assetVersionOf(doc) {
    var meta = doc.querySelector('meta[name="asset-version"]');
    return meta ? meta.getAttribute("content") || "" : "";
  }

  function saveScroll() {
    try {
      var state = Object.assign({}, history.state || {});
      state.clipScrollY = window.scrollY || window.pageYOffset || 0;
      history.replaceState(state, "", location.href);
    } catch (err) {
      /* history state is optional */
    }
  }

  function scrollTop() {
    try {
      window.scrollTo({ top: 0, left: 0, behavior: "instant" });
    } catch (err) {
      window.scrollTo(0, 0);
    }
  }

  function scrollToY(y) {
    try {
      window.scrollTo({ top: y, left: 0, behavior: "instant" });
    } catch (err) {
      window.scrollTo(0, y);
    }
  }

  function scrollToHash(hash) {
    if (!hash || hash === "#") return false;
    var id = hash.slice(1);
    try {
      id = decodeURIComponent(id);
    } catch (err) {
      /* use the raw value */
    }
    var target = document.getElementById(id);
    if (!target) return false;
    try {
      target.scrollIntoView({ behavior: "instant", block: "start" });
    } catch (err) {
      target.scrollIntoView();
    }
    return true;
  }

  function closeNav() {
    var panel = document.querySelector("[data-nav]");
    var toggle = document.querySelector("[data-nav-toggle]");
    if (panel) panel.classList.remove("is-open");
    if (toggle) toggle.setAttribute("aria-expanded", "false");
    document.documentElement.classList.remove("nav-open");
  }

  function syncNav(newDoc) {
    var sources = Array.prototype.slice.call(newDoc.querySelectorAll(".site-header a[href]"));
    var current = document.querySelectorAll(".site-header a[href]");
    Array.prototype.forEach.call(current, function (link) {
      var href = link.getAttribute("href");
      if (!href) return;
      var source = null;
      for (var i = 0; i < sources.length; i += 1) {
        if (sources[i].getAttribute("href") === href) {
          source = sources[i];
          break;
        }
      }
      if (source && source.hasAttribute("aria-current")) {
        link.setAttribute("aria-current", source.getAttribute("aria-current"));
      } else {
        link.removeAttribute("aria-current");
      }
    });
  }

  // Thin top progress bar. It appears only when a navigation takes longer
  // than PROGRESS_DELAY, so fast clicks do not flash anything.
  function ensureProgressBar() {
    if (progressBar) return progressBar;
    var bar = document.createElement("div");
    bar.className = "nav-progress";
    bar.setAttribute("data-nav-progress", "");
    bar.setAttribute("aria-hidden", "true");
    bar.hidden = true;
    document.body.appendChild(bar);
    progressBar = bar;
    return bar;
  }

  function startProgress() {
    document.documentElement.classList.add("is-navigating");
    if (progressTimer) window.clearTimeout(progressTimer);
    progressTimer = window.setTimeout(function () {
      progressTimer = 0;
      ensureProgressBar().hidden = false;
    }, PROGRESS_DELAY);
  }

  function stopProgress() {
    if (progressTimer) {
      window.clearTimeout(progressTimer);
      progressTimer = 0;
    }
    document.documentElement.classList.remove("is-navigating");
    if (progressBar) progressBar.hidden = true;
  }

  function applyDocument(newDoc) {
    var currentMain = document.getElementById("main");
    var nextMain = newDoc.getElementById("main");
    if (!currentMain || !nextMain) return false;

    runLeaveHandlers();
    document.title = newDoc.title;
    document.body.className = newDoc.body.className;

    var oldMessages = document.querySelector("body > .messages");
    if (oldMessages) oldMessages.remove();
    currentMain.replaceWith(document.importNode(nextMain, true));
    var nextMessages = newDoc.querySelector("body > .messages");
    if (nextMessages) {
      document.body.insertBefore(
        document.importNode(nextMessages, true),
        document.getElementById("main")
      );
    }

    syncNav(newDoc);
    closeNav();
    localizeTimes();
    return true;
  }

  function loadPageScripts(newDoc, token) {
    var oldScripts = document.querySelectorAll("body script[data-page-script]");
    Array.prototype.forEach.call(oldScripts, function (node) {
      node.remove();
    });
    var scripts = Array.prototype.slice.call(newDoc.querySelectorAll("body script[data-page-script]"));
    return scripts.reduce(function (chain, source) {
      return chain.then(function () {
        if (token !== router.token) return Promise.reject({ stale: true });
        return new Promise(function (resolve, reject) {
          var script = document.createElement("script");
          var settled = false;
          var timer = window.setTimeout(function () {
            if (settled) return;
            settled = true;
            reject({ scriptFailed: true });
          }, SCRIPT_TIMEOUT);
          function done(ok) {
            if (settled) return;
            settled = true;
            window.clearTimeout(timer);
            script.removeEventListener("load", onLoad);
            script.removeEventListener("error", onError);
            if (ok) resolve();
            else reject({ scriptFailed: true });
          }
          function onLoad() { done(true); }
          function onError() { done(false); }
          script.src = source.getAttribute("src");
          script.async = false;
          script.setAttribute("data-page-script", "");
          script.addEventListener("load", onLoad);
          script.addEventListener("error", onError);
          document.body.appendChild(script);
        });
      });
    }, Promise.resolve());
  }

  function deleteCached(key) {
    if (!router.cache[key]) return;
    delete router.cache[key];
    router.cacheKeys = router.cacheKeys.filter(function (item) { return item !== key; });
  }

  function readCached(key) {
    var hit = router.cache[key];
    if (!hit) return null;
    if (Date.now() - hit.at > CACHE_TTL) {
      deleteCached(key);
      return null;
    }
    return hit.html;
  }

  function writeCached(key, html) {
    deleteCached(key);
    router.cache[key] = { html: html, at: Date.now() };
    router.cacheKeys.push(key);
    while (router.cacheKeys.length > MAX_CACHE_ENTRIES) {
      deleteCached(router.cacheKeys[0]);
    }
  }

  function connectionIsConstrained() {
    var conn = navigator.connection || navigator.mozConnection || navigator.webkitConnection;
    if (!conn) return false;
    if (conn.saveData) return true;
    return /^(slow-2g|2g)$/.test(conn.effectiveType || "");
  }

  // One shared HTML loader for navigation and hover prefetch. A click while
  // a prefetch is still running reuses the same request instead of sending a
  // duplicate. Stale results are ignored by the caller's token.
  function loadHtml(key) {
    if (inflightPages[key]) return inflightPages[key];
    var promise = new Promise(function (resolve, reject) {
      var settled = false;
      var timer = window.setTimeout(function () {
        if (settled) return;
        settled = true;
        reject({ timeout: true });
      }, NAV_TIMEOUT);
      function finish(fn, value) {
        if (settled) return;
        settled = true;
        window.clearTimeout(timer);
        fn(value);
      }
      fetch(key, { credentials: "same-origin", headers: { Accept: "text/html" } }).then(
        function (response) {
          if (!response || response.type !== "basic" || !response.ok) {
            finish(reject, { fallback: true });
            return null;
          }
          var type = response.headers.get("content-type") || "";
          if (type.indexOf("text/html") === -1) {
            finish(reject, { fallback: true });
            return null;
          }
          var finalHref = response.url || key;
          var expected;
          var finalUrl;
          try {
            expected = new URL(key, location.href);
            finalUrl = new URL(finalHref, location.href);
          } catch (err) {
            finish(reject, { fallback: true });
            return null;
          }
          if (
            finalUrl.origin !== location.origin ||
            finalUrl.pathname !== expected.pathname ||
            finalUrl.search !== expected.search
          ) {
            finish(reject, { fallback: true });
            return null;
          }
          return response.text().then(function (html) {
            var cacheControl = response.headers.get("cache-control") || "";
            if (cacheControl.indexOf("no-store") === -1 && isPartialPath(finalUrl.pathname)) {
              writeCached(key, html);
            }
            finish(resolve, { html: html, finalHref: finalHref });
          });
        }
      ).catch(function () {
        finish(reject, { fallback: true });
      });
    });
    inflightPages[key] = promise;
    function cleanup() {
      if (inflightPages[key] === promise) delete inflightPages[key];
    }
    promise.then(cleanup, cleanup);
    return promise;
  }

  function eligibleAnchor(event) {
    var node = event.target;
    var anchor = node && node.closest ? node.closest("a[href]") : null;
    if (!anchor) return null;
    if (anchor.hasAttribute("download") || anchor.hasAttribute("data-no-partial")) return null;
    var target = anchor.getAttribute("target");
    if (target && target !== "_self") return null;
    var url;
    try {
      url = new URL(anchor.href, location.href);
    } catch (err) {
      return null;
    }
    if (!canNavigatePartially(url)) return null;
    // Same-document links (including hash links) stay a native browser action.
    if (url.pathname === location.pathname && url.search === location.search) return null;
    return url;
  }

  function prefetchUrl(rawHref) {
    if (!router.enabled || connectionIsConstrained()) return;
    var url;
    try {
      url = new URL(rawHref, location.href);
    } catch (err) {
      return;
    }
    if (!canNavigatePartially(url)) return;
    var key = stripHash(url.href);
    if (readCached(key) || inflightPages[key]) return;
    if (Object.keys(inflightPages).length >= 2) return;
    loadHtml(key).catch(function () {});
  }

  function navigate(href, options) {
    options = options || {};
    if (!router.enabled) {
      window.location.assign(href);
      return;
    }
    var url;
    try {
      url = new URL(href, location.href);
    } catch (err) {
      window.location.assign(href);
      return;
    }
    if (!isPartialUrl(url)) {
      window.location.assign(url.href);
      return;
    }

    var token = ++router.token;
    if (options.push) saveScroll();
    var restoreY = options.restoreY;
    var cacheKey = stripHash(url.href);

    function isCurrent() {
      return token === router.token;
    }

    function fallback() {
      if (!isCurrent()) return;
      stopProgress();
      window.location.assign(url.href);
    }

    function finish(html, finalHref) {
      if (!isCurrent()) return;
      var newDoc;
      try {
        newDoc = new DOMParser().parseFromString(html, "text/html");
      } catch (err) {
        fallback();
        return;
      }
      if (!newDoc || !newDoc.getElementById("main")) {
        fallback();
        return;
      }
      // A sign-in state change is safest as a normal full page load.
      if (isMemberDocument(document) !== isMemberDocument(newDoc)) {
        fallback();
        return;
      }
      // HTML from another deployment can point at old asset URLs. Load it
      // normally instead of swapping in a page whose scripts may not exist.
      var currentVersion = assetVersionOf(document);
      if (!currentVersion || assetVersionOf(newDoc) !== currentVersion) {
        fallback();
        return;
      }
      var finalUrl;
      try {
        finalUrl = new URL(finalHref || url.href, location.href);
      } catch (err) {
        finalUrl = url;
      }
      // fetch() drops the fragment from response.url, so carry the link's
      // hash over when the final page is the same path and query.
      if (!finalUrl.hash && url.hash && finalUrl.pathname === url.pathname && finalUrl.search === url.search) {
        finalUrl.hash = url.hash;
      }
      if (!applyDocument(newDoc)) {
        fallback();
        return;
      }
      try {
        if (options.push) {
          history.pushState({ clipPartial: true }, "", finalUrl.href);
        } else if (options.replace) {
          var state = Object.assign({}, history.state || {}, { clipPartial: true });
          history.replaceState(state, "", finalUrl.href);
        }
      } catch (err) {
        /* the document is already swapped; keep the old URL rather than reload */
      }
      router.lastHref = stripHash(finalUrl.href);

      if (!scrollToHash(finalUrl.hash)) {
        if (options.pop && typeof restoreY === "number") scrollToY(restoreY);
        else scrollTop();
      }
      if (document.activeElement && document.activeElement.blur) {
        try { document.activeElement.blur(); } catch (err) { /* ignore */ }
      }

      loadPageScripts(newDoc, token).then(
        function () {
          if (!isCurrent()) return;
          stopProgress();
          try {
            document.dispatchEvent(
              new CustomEvent("clipnetic:navigate", {
                detail: { url: finalUrl.href, partial: true }
              })
            );
          } catch (err) {
            /* CustomEvent is available in every supported browser */
          }
        },
        function (failure) {
          if (!isCurrent()) return;
          if (failure && failure.stale) return;
          // A page script did not load: reload this URL as a normal page so
          // the visitor never sees a page whose controls are inactive.
          stopProgress();
          window.location.assign(finalUrl.href);
        }
      );
    }

    startProgress();
    var cached = readCached(cacheKey);
    if (cached) {
      finish(cached, cacheKey);
      return;
    }
    loadHtml(cacheKey).then(
      function (page) {
        if (!isCurrent()) return;
        finish(page.html, page.finalHref);
      },
      function () {
        fallback();
      }
    );
  }

  function bindRouter() {
    if (!router.enabled) return;

    document.addEventListener("click", function (event) {
      if (event.defaultPrevented || event.button !== 0) return;
      if (event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
      var url = eligibleAnchor(event);
      if (!url) return;
      event.preventDefault();
      navigate(url.href, { push: true });
    });

    window.addEventListener("popstate", function (event) {
      // This document only owns history entries while the visitor is on a
      // partial page. Native pages keep all history handling in the browser.
      if (!isPartialPath(location.pathname)) return;
      var target;
      try {
        target = new URL(location.href);
      } catch (err) {
        window.location.reload();
        return;
      }
      if (!isPartialUrl(target)) {
        window.location.reload();
        return;
      }
      if (stripHash(target.href) === router.lastHref) {
        // Same document with a different hash: the browser handles it.
        return;
      }
      var state = event.state || {};
      var restoreY = typeof state.clipScrollY === "number" ? state.clipScrollY : null;
      navigate(location.href, { pop: true, restoreY: restoreY });
    });

    var pointerTimer = 0;
    var pointerTarget = null;

    function clearPointerPrefetch() {
      if (pointerTimer) {
        window.clearTimeout(pointerTimer);
        pointerTimer = 0;
      }
      pointerTarget = null;
    }

    document.addEventListener("pointerover", function (event) {
      if (event.pointerType === "touch") return;
      var anchor = event.target && event.target.closest ? event.target.closest("a[href]") : null;
      if (!anchor || anchor === pointerTarget) return;
      clearPointerPrefetch();
      var url = eligibleAnchor(event);
      if (!url) return;
      pointerTarget = anchor;
      pointerTimer = window.setTimeout(function () {
        pointerTimer = 0;
        if (pointerTarget === anchor) prefetchUrl(url.href);
      }, 65);
    });

    document.addEventListener("pointerout", function (event) {
      var anchor = event.target && event.target.closest ? event.target.closest("a[href]") : null;
      if (!anchor || anchor !== pointerTarget) return;
      if (event.relatedTarget && anchor.contains(event.relatedTarget)) return;
      clearPointerPrefetch();
    });

    window.addEventListener("pagehide", stopProgress);
    window.addEventListener("pageshow", function (event) {
      if (event.persisted) stopProgress();
    });
  }

  Clipnetic.api = api;
  Clipnetic.getCookie = getCookie;
  Clipnetic.copyText = copyText;
  Clipnetic.announce = announce;
  Clipnetic.errorMessage = errorMessage;
  Clipnetic.formatBytes = formatBytes;
  Clipnetic.formatCountdown = formatCountdown;
  Clipnetic.formatDateTime = formatDateTime;
  Clipnetic.el = el;
  Clipnetic.onReady = onReady;
  Clipnetic.onLeave = onLeave;
  Clipnetic.navigate = navigate;
  Clipnetic.prefetch = prefetchUrl;

  window.Clipnetic = Clipnetic;

  onReady(function () {
    localizeTimes();
    bindNav();
    bindRouter();
  });
})();
