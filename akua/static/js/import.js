(function () {
  "use strict";

  function fileSize(bytes) {
    if (bytes < 1024) return bytes + " B";
    if (bytes < 1024 * 1024) return (bytes / 1024).toFixed(0) + " KB";
    return (bytes / (1024 * 1024)).toFixed(1).replace(".", ",") + " MB";
  }

  document.querySelectorAll("[data-excel]").forEach(function (zone) {
    var input = zone.querySelector("input[type=file]");
    var name = zone.querySelector("[data-excel-name]");
    var reset = zone.querySelector("[data-excel-clear]");
    var label = zone.querySelector("[data-excel-label]");
    var error = zone.querySelector("[data-excel-error]");
    var go = zone.closest("form").querySelector("[data-excel-go]");
    var ext = zone.dataset.ext || "xlsx";
    if (!input) return;
    var show = function () {
      var file = input.files && input.files[0];
      var excel = file && input.files.length === 1 && file.size > 0 && file.name.toLowerCase().endsWith("." + ext);
      if (name) {
        name.hidden = !file;
        name.textContent = file ? file.name + " · " + fileSize(file.size) : "";
      }
      if (error) {
        error.hidden = !file || excel;
        error.textContent = file && !excel ? "Elegí un solo archivo ." + ext + " con contenido." : "";
      }
      if (go) go.disabled = !excel;
      if (reset) reset.hidden = !file;
      if (label) label.textContent = file ? "Cambiar archivo" : "Elegir archivo";
    };
    zone.addEventListener("dragover", function (event) {
      event.preventDefault();
      zone.classList.add("is-over");
    });
    zone.addEventListener("dragleave", function () { zone.classList.remove("is-over"); });
    zone.addEventListener("drop", function (event) {
      event.preventDefault();
      zone.classList.remove("is-over");
      if (!event.dataTransfer || !event.dataTransfer.files.length) return;
      input.files = event.dataTransfer.files;
      show();
    });
    input.addEventListener("change", show);
    input.addEventListener("cancel", show);
    if (reset) {
      reset.addEventListener("click", function () {
        input.value = "";
        show();
      });
    }
    window.addEventListener("pageshow", show);
    show();
  });

  document.querySelectorAll("form[data-import-wait]:not([data-save])").forEach(function (form) {
    form.addEventListener("submit", function () {
      var button = form.querySelector("[data-excel-go], button[type=submit]");
      if (!button || button.disabled) return;
      button.disabled = true;
      button.textContent = form.getAttribute("data-import-wait") || "Trabajando";
    });
  });

  function blockClose(pending) {
    let locking = false;
    document.querySelector('form[action="/bloquear"]')?.addEventListener("submit", () => {locking = true;});
    window.addEventListener("beforeunload", event => {
      if (locking || document.body.hidden || !pending()) return;
      event.preventDefault();
      event.returnValue = "";
    });
  }

  document.querySelectorAll("form[data-save]").forEach(form => {
    const notice = form.querySelector("[data-save-error]");
    let revision = 0, saved = 0, writing = null, leaving = false;

    // Serializar instantáneas. Cancelar un fetch no cancela su escritura en SQLite.
    async function flush() {
      while (saved < revision) {
        const stamp = revision;
        const body = new FormData(form);
        body.set("accion", "decisiones");
        body.delete("confirmo");
        try {
          const result = await fetch(form.dataset.save, {
            method: "POST", body, headers: { "X-Requested-With": "fetch" },
            redirect: "error"
          });
          if (!result.ok || (await result.json()).ok !== true) throw Error();
          saved = stamp;
          notice.hidden = true;
        } catch {
          notice.hidden = false;
          notice.scrollIntoView({block:"center"});
          return false;
        }
      }
      return true;
    }
    function save() {
      if (!writing) writing = flush().finally(() => {writing = null;});
      return writing;
    }
    function change(event) {
      if (!/^(decision|persona|modalidad|turno|consolidar|acuerdo)-/.test(event.target.name || "")) return;
      revision++;
      save();
    }
    form.addEventListener("change", change);
    form.addEventListener("input", e => {
      if (e.target.name?.startsWith("acuerdo-")) change(e);
    });
    form.querySelector("[data-retry]").addEventListener("click", save);
    blockClose(() => saved !== revision);
    async function leave(next) {
      if (leaving) return;
      leaving = true;
      if (await save() && saved === revision) next();
      else leaving = false;
    }
    document.addEventListener("click", event => {
      const a = event.target.closest("a[href]");
      if (!a || event.defaultPrevented || saved === revision) return;
      event.preventDefault();
      leave(() => location.assign(a.href));
    });
    document.addEventListener("submit", event => {
      const target = event.target;
      if (target !== form && !target.matches(".filters")) return;
      event.preventDefault();
      leave(() => {
        if (target === form) {
          const button = form.querySelector("button[type=submit]");
          button.disabled = true;
          button.textContent = form.dataset.importWait;
        }
        target.submit();
      });
    });
  });

  // Una decisión de cobro requiere una confirmación explícita, incluso al salir.
  const review = document.querySelector("[data-account-review]");
  if (review) {
    const pending = review.querySelector("[data-pending]");
    let dirty = Boolean(review.querySelector("[data-posted]"));
    const changed = () => {dirty = true;};
    review.addEventListener("input", changed);
    review.addEventListener("change", changed);
    review.addEventListener("submit", () => {dirty = false;});
    review.addEventListener("reset", () => {
      dirty = false;
      pending.hidden = true;
      setTimeout(() => review.querySelectorAll("[data-use]").forEach(e => {
        e.value = "";
        e.dispatchEvent(new Event("change"));
      }), 0);
    });
    blockClose(() => dirty);
    document.addEventListener("click", event => {
      if (!dirty || !event.target.closest("a[href]")) return;
      event.preventDefault();
      pending.hidden = false;
      pending.scrollIntoView({block:"center"});
    });
  }
})();

// Elegir un vínculo también selecciona la acción que lo aplica.
document.querySelectorAll('.import-case select[name^="persona-"]').forEach(function (select) {
  select.addEventListener("change", function () {
    const box = select.closest(".import-case");
    const action = select.value ? "asociar" : "pendiente";
    const radio = box.querySelector('input[type=radio][value="' + action + '"]');
    if (radio) radio.checked = true;
    box.querySelectorAll('input[type=checkbox]').forEach(input => input.checked = false);
  });
});

document.querySelectorAll("[data-finance]").forEach(function (row) {
  const choice = row.querySelector("[data-use]");
  if (!choice) return;
  function showFields() {
    row.querySelectorAll("[data-for]").forEach(function (field) {
      field.hidden = !field.dataset.for.split(" ").includes(choice.value);
      field.querySelector("input,select").disabled = field.hidden;
    });
  }
  choice.addEventListener("change", showFields);
  showFields();
});

document.querySelectorAll('.import-case select[name^="modalidad-"]').forEach(function (select) {
  select.addEventListener("change", function () {
    const box = select.closest(".import-case");
    const choice = box.querySelector('input[type=radio]:checked');
    if (!select.value || choice?.value !== "pendiente") return;
    const keep = box.querySelector('input[value="conservar"]');
    if (keep && !box.querySelector('select[name^="persona-"]')) keep.checked = true;
  });
});
