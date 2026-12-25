(function () {
  try {
    var stored = window.localStorage.getItem("clipnetic-theme");
    var theme = stored === "light" || stored === "dark" ? stored : "dark";
    document.documentElement.setAttribute("data-theme", theme);
  } catch (err) {
    document.documentElement.setAttribute("data-theme", "dark");
  }
})();
