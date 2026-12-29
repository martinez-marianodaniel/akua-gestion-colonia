(function () {
  document.querySelectorAll("select[data-auto]").forEach(function (select) {
    select.addEventListener("change", function () {
      if (select.form && select.form.requestSubmit) select.form.requestSubmit();
      else if (select.form) select.form.submit();
    });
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

  var list = document.getElementById("listado");
  if (!list) return;

  var token = 0;
  let pendingPanel;
  var box = document.getElementById("vista-rapida");

  list.addEventListener("keydown", event => {
    const link = event.target.closest(".kid-hit");
    if (!link || event.altKey || event.ctrlKey || event.metaKey) return;
    if (!["ArrowUp", "ArrowDown", " "].includes(event.key)) return;
    event.preventDefault();
    const row = link.closest(".kid-row");
    const other = event.key === "ArrowDown" ? row.nextElementSibling :
      event.key === "ArrowUp" ? row.previousElementSibling : row;
    if (!other) return;
    const next = other.querySelector(".kid-hit");
    next.focus({preventScroll:true});
    next.scrollIntoView({block:"nearest"});
    openPanel(next);
  });

  list.addEventListener("click", function (event) {
    var link = event.target.closest(".kid-hit");
    if (!link || !list.contains(link)) return;
    if (event.defaultPrevented || event.button !== 0) return;
    if (event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
    if (event.detail === 0 || (event.clientX === 0 && event.clientY === 0)) return;
    event.preventDefault();
    openPanel(link);
  });

  function openPanel(link) {
    if (!box) return;
    var current = ++token;
    pendingPanel?.abort();
    pendingPanel = new AbortController();
    box.inert = true;
    box.setAttribute("aria-busy", "true");
    fetch(panelUrl(link), { signal: pendingPanel.signal, headers: { Accept: "text/html" } })
      .then(function (response) {
        if (response.redirected) {
          if (current === token) location.assign("/acceso");
          throw new Error("acceso");
        }
        if (!response.ok) throw new Error("panel");
        return response.text();
      })
      .then(function (html) {
        if (current !== token) return;
        box.innerHTML = html;
        box.scrollTop = 0;
        if (matchMedia("(max-width: 760px)").matches) box.scrollIntoView({block:"start"});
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
        if (current === token) {
          pendingPanel = null;
          box.removeAttribute("aria-busy");
          box.inert = false;
        }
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
