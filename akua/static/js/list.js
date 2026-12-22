(function () {
  document.querySelectorAll("select[data-auto]").forEach(function (select) {
    select.addEventListener("change", function () {
      if (select.form && select.form.requestSubmit) select.form.requestSubmit();
      else if (select.form) select.form.submit();
    });
  });

  var list = document.getElementById("listado");
  if (!list) return;

  var token = 0;
  var box = document.getElementById("vista-rapida");

  list.addEventListener("click", function (event) {
    var link = event.target.closest(".kid-hit");
    if (!link || !list.contains(link)) return;
    if (event.defaultPrevented || event.button !== 0) return;
    if (event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
    if (event.detail === 0 || (event.clientX === 0 && event.clientY === 0)) return;
    event.preventDefault();
    openPanel(link);
  });

  document.addEventListener("keydown", function (event) {
    if (event.key !== "/" || event.altKey || event.ctrlKey || event.metaKey) return;
    var tag = document.activeElement ? document.activeElement.tagName : "";
    if (tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT") return;
    var field = document.getElementById("q");
    if (!field) return;
    event.preventDefault();
    field.focus();
    field.select();
  });

  function openPanel(link) {
    if (!box) return;
    var current = ++token;
    box.setAttribute("aria-busy", "true");
    fetch(panelUrl(link), { headers: { Accept: "text/html" } })
      .then(function (response) {
        if (!response.ok) throw new Error("panel");
        return response.text();
      })
      .then(function (html) {
        if (current !== token) return;
        box.innerHTML = html;
        mark(link);
        var next = new URL(window.location.href);
        next.searchParams.set("sel", link.dataset.id);
        history.replaceState(null, "", next);
      })
      .catch(function () {
        if (current !== token) return;
        box.innerHTML = '<p class="panel-error">No se pudo abrir la vista rápida. Podés usar el legajo.</p>';
      })
      .finally(function () {
        if (current === token) box.removeAttribute("aria-busy");
      });
  }

  function panelUrl(link) {
    var url = new URL(link.dataset.panel, window.location.href);
    var current = new URL(window.location.href);
    ["q", "grupo", "periodo", "turno", "estado", "situacion", "pagina", "buscar", "ficha"].forEach(function (key) {
      var value = current.searchParams.get(key);
      if (value) url.searchParams.set(key, value);
      else url.searchParams.delete(key);
    });
    return url;
  }

  function mark(link) {
    document.querySelectorAll(".kid-row").forEach(function (row) {
      row.classList.toggle("is-selected", row.contains(link));
    });
    document.querySelectorAll(".kid-hit").forEach(function (other) {
      if (other === link) other.setAttribute("aria-current", "true");
      else other.removeAttribute("aria-current");
    });
  }
})();
