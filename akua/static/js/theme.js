(function () {
  var root = document.documentElement;
  var stored = read();
  var tema = stored === "oscuro" || stored === "claro" ? stored : null;
  if (!tema) {
    tema = window.matchMedia("(prefers-color-scheme: dark)").matches ? "oscuro" : "claro";
  }
  root.dataset.tema = tema;

  function read() {
    try {
      return localStorage.getItem("akua-tema");
    } catch (error) {
      return null;
    }
  }

  function write(value) {
    try {
      localStorage.setItem("akua-tema", value);
    } catch (error) {
      /* el tema igual cambia en esta visita */
    }
  }

  function sync() {
    var button = document.getElementById("tema");
    if (!button) return;
    var dark = root.dataset.tema === "oscuro";
    button.textContent = dark ? "Tema claro" : "Tema oscuro";
    button.title = button.textContent;
    button.setAttribute("aria-pressed", dark ? "true" : "false");
  }

  document.addEventListener("DOMContentLoaded", function () {
    sync();
    var button = document.getElementById("tema");
    if (!button) return;
    button.addEventListener("click", function () {
      root.dataset.tema = root.dataset.tema === "oscuro" ? "claro" : "oscuro";
      write(root.dataset.tema);
      sync();
    });
  });
})();
