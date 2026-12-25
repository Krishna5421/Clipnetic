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

    return fetch(path, init).then(
      function (response) {
        return response.text().then(function (text) {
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
        });
      },
      function () {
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

  var localTimeNodes = null;
  function localizeTimes() {
    // Cache the node list per page; the page swap resets it.
    localTimeNodes = document.querySelectorAll("[data-local-time]");
    Array.prototype.forEach.call(localTimeNodes, function (node) {
      var raw = node.getAttribute("data-local-time");
      var text = formatDateTime(raw);
      if (text) {
        node.textContent = text;
        node.setAttribute("datetime", raw);
      }
    });
    localTimeNodes = null;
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
  // Page lifecycle: scripts register cleanup and leave guards here so a
  // partial page swap never leaves old listeners, timers or observers.
  // ------------------------------------------------------------------
  var leaveHandlers = [];
  var leaveGuards = [];

  function onLeave(handler) {
    if (typeof handler === "function") leaveHandlers.push(handler);
  }

  function onBeforeLeave(guard) {
    if (typeof guard === "function") leaveGuards.push(guard);
  }

  function runLeaveHandlers() {
    var handlers = leaveHandlers;
    leaveHandlers = [];
    leaveGuards = [];
    handlers.forEach(function (handler) {
      try {
        handler();
      } catch (err) {
        /* a cleanup failure must not block navigation */
      }
    });
  }

  function hasLeaveGuard() {
    for (var i = 0; i < leaveGuards.length; i += 1) {
      try {
        if (leaveGuards[i]()) return true;
      } catch (err) {
        /* ignore guard errors */
      }
    }
    return false;
  }

  // ------------------------------------------------------------------
  // Fast page navigation (progressive enhancement).
  // Internal page links load HTML with fetch, swap the main region and
  // re-run that page's scripts. The URL, history, back/forward, direct
  // URLs, reload and new tabs behave like normal page loads.
  // ------------------------------------------------------------------
  var PAGE_PATHS = {
    "/": 1,
    "/share/": 1,
    "/access/": 1,
    "/about/": 1,
    "/account/": 1,
    "/accounts/login/": 1
  };
  // Only public, content-stable pages are kept in the per-tab memory cache.
  // Account and login pages always come fresh from the server.
  var CACHEABLE_PATHS = { "/": 1, "/share/": 1, "/access/": 1, "/about/": 1 };
  var PREFETCH_TTL = 15000;
  var MAX_CACHE_ENTRIES = 8;
  var router = {
    enabled: !!(window.fetch && window.history && window.history.pushState && window.DOMParser && window.Promise),
    cache: {},
    cacheKeys: [],
    controller: null,
    token: 0,
    lastHref: stripHash(location.href)
  };
  var prefetchInflight = 0;
  var prefetchSeen = {};

  function stripHash(href) {
    var index = href.indexOf("#");
    return index === -1 ? href : href.slice(0, index);
  }

  function isInternalPage(url) {
    return url.origin === location.origin && Object.prototype.hasOwnProperty.call(PAGE_PATHS, url.pathname);
  }

  function isMemberDocument(doc) {
    return !!doc.querySelector(".site-header .nav-account");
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
        if (token !== router.token) return;
        return new Promise(function (resolve) {
          var script = document.createElement("script");
          script.src = source.getAttribute("src");
          script.async = false;
          script.setAttribute("data-page-script", "");
          script.addEventListener("load", function () { resolve(); }, { once: true });
          script.addEventListener("error", function () { resolve(); }, { once: true });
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
    if (Date.now() - hit.at > PREFETCH_TTL) {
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
    if (!isInternalPage(url)) return null;
    // Same document (including a hash change) stays a native browser action.
    if (url.pathname === location.pathname && url.search === location.search) return null;
    return url;
  }

  function prefetchUrl(rawHref) {
    if (!router.enabled || connectionIsConstrained()) return;
    var href = stripHash(rawHref);
    if (readCached(href) || prefetchSeen[href] || prefetchInflight >= 2) return;
    prefetchSeen[href] = true;
    prefetchInflight += 1;
    function release() {
      prefetchInflight = Math.max(0, prefetchInflight - 1);
      window.setTimeout(function () { delete prefetchSeen[href]; }, 3000);
    }
    fetch(href, { credentials: "same-origin", headers: { Accept: "text/html" } }).then(
      function (response) {
        if (!response || !response.ok || response.type !== "basic") return null;
        var type = response.headers.get("content-type") || "";
        if (type.indexOf("text/html") === -1) return null;
        var cacheControl = response.headers.get("cache-control") || "";
        if (cacheControl.indexOf("no-store") !== -1) return null;
        var finalUrl;
        try {
          finalUrl = new URL(response.url || href);
        } catch (err) {
          return null;
        }
        if (finalUrl.origin !== location.origin) return null;
        if (finalUrl.pathname !== new URL(href).pathname) return null;
        return response.text().then(function (html) {
          writeCached(href, html);
        });
      }
    ).then(release, release);
  }

  var pointerTimer = 0;
  var pointerTarget = null;

  function clearPointerPrefetch() {
    if (pointerTimer) {
      window.clearTimeout(pointerTimer);
      pointerTimer = 0;
    }
    pointerTarget = null;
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
    var token = ++router.token;
    if (router.controller) {
      try { router.controller.abort(); } catch (err) { /* ignore */ }
    }
    router.controller = typeof AbortController !== "undefined" ? new AbortController() : null;

    if (options.push) saveScroll();
    var restoreY = options.restoreY;
    var cacheKey = stripHash(url.href);

    function fallback() {
      if (token !== router.token) return;
      window.location.assign(url.href);
    }

    function finish(html, finalHref) {
      if (token !== router.token) return;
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

      loadPageScripts(newDoc, token).then(function () {
        if (token !== router.token) return;
        try {
          document.dispatchEvent(
            new CustomEvent("clipnetic:navigate", {
              detail: { url: finalUrl.href, partial: true }
            })
          );
        } catch (err) {
          /* CustomEvent is available in every supported browser */
        }
      });
    }

    var cached = readCached(cacheKey);
    if (cached) {
      finish(cached, cacheKey);
      return;
    }

    var init = { credentials: "same-origin", headers: { Accept: "text/html" } };
    if (router.controller) init.signal = router.controller.signal;
    fetch(url.href, init).then(
      function (response) {
        if (token !== router.token) return null;
        if (response.type !== "basic") {
          fallback();
          return null;
        }
        var type = response.headers.get("content-type") || "";
        if (!response.ok || type.indexOf("text/html") === -1) {
          fallback();
          return null;
        }
        return response.text().then(function (html) {
          if (token !== router.token) return;
          var finalHref = response.url || url.href;
          if (Object.prototype.hasOwnProperty.call(CACHEABLE_PATHS, url.pathname)) {
            var cacheControl = response.headers.get("cache-control") || "";
            var finalUrl = null;
            try {
              finalUrl = new URL(finalHref, location.href);
            } catch (err) {
              finalUrl = null;
            }
            if (
              cacheControl.indexOf("no-store") === -1 &&
              finalUrl &&
              finalUrl.origin === location.origin &&
              finalUrl.pathname === url.pathname &&
              finalUrl.search === url.search
            ) {
              writeCached(cacheKey, html);
            }
          }
          finish(html, finalHref);
        });
      }
    ).catch(function (err) {
      if (token !== router.token) return;
      if (err && err.name === "AbortError") return;
      fallback();
    });
  }

  function bindRouter() {
    if (!router.enabled) return;

    document.addEventListener("click", function (event) {
      if (event.defaultPrevented || event.button !== 0) return;
      if (event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
      var url = eligibleAnchor(event);
      if (!url) return;
      // While a page holds unsaved work (for example an upload), let the
      // browser handle the link so its normal leave warning can appear.
      if (hasLeaveGuard()) return;
      event.preventDefault();
      navigate(url.href, { push: true });
    });

    window.addEventListener("popstate", function (event) {
      var target;
      try {
        target = new URL(location.href);
      } catch (err) {
        return;
      }
      if (!isInternalPage(target)) {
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

    document.addEventListener("pointerover", function (event) {
      if (event.pointerType === "touch") return;
      var url = eligibleAnchor(event);
      if (!url) return;
      var anchor = event.target.closest ? event.target.closest("a[href]") : null;
      if (!anchor || anchor === pointerTarget) return;
      clearPointerPrefetch();
      pointerTarget = anchor;
      pointerTimer = window.setTimeout(function () {
        pointerTimer = 0;
        if (pointerTarget) prefetchUrl(new URL(pointerTarget.href, location.href).href);
      }, 65);
    });

    document.addEventListener("pointerout", function (event) {
      var anchor = event.target.closest ? event.target.closest("a[href]") : null;
      if (!anchor || anchor !== pointerTarget) return;
      if (event.relatedTarget && anchor.contains(event.relatedTarget)) return;
      clearPointerPrefetch();
    });

    document.addEventListener("touchstart", function (event) {
      var url = eligibleAnchor(event);
      if (url) prefetchUrl(url.href);
    }, { passive: true });

    document.addEventListener("focusin", function (event) {
      var url = eligibleAnchor(event);
      if (url) prefetchUrl(url.href);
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
  Clipnetic.onBeforeLeave = onBeforeLeave;
  Clipnetic.navigate = navigate;
  Clipnetic.prefetch = prefetchUrl;

  window.Clipnetic = Clipnetic;

  onReady(function () {
    localizeTimes();
    bindNav();
    bindRouter();
  });
})();
