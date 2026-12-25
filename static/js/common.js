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

  function announce(message) {
    var region = document.getElementById("toast-region");
    if (!region) return;
    region.textContent = "";
    window.setTimeout(function () { region.textContent = message || ""; }, 30);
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

  window.Clipnetic = Clipnetic;

  onReady(function () {
    localizeTimes();
    bindNav();
  });
})();
