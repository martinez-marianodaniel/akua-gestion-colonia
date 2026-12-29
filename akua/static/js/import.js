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

  // El servidor no informa porcentajes. Mostrar la etapa hasta que responda.
  function processing(form, button) {
    button.disabled = true;
    button.textContent = form.dataset.importWait || "Trabajando";
    const message = document.createElement("div");
    message.className = "processing";
    message.setAttribute("role", "status");
    const title = document.createElement("strong");
    title.textContent = button.textContent;
    message.append(title, "Los archivos grandes pueden tardar unos minutos. Mantené abierta esta ventana.");
    document.body.append(message);
  }

  window.addEventListener("pageshow", event => {
    if (!event.persisted) return;
    if (document.querySelector(".processing")) location.reload();
  });

  document.querySelectorAll("form[data-import-wait]:not([data-save])").forEach(function (form) {
    form.addEventListener("submit", function () {
      var button = form.querySelector("[data-excel-go], button[type=submit]");
      if (button && !button.disabled) processing(form, button);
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
    const status = document.querySelector("[data-save-state]");
    let revision = 0, saved = 0, writing = null, leaving = false;

    // Serializar instantáneas. Cancelar un fetch no cancela su escritura en SQLite.
    async function flush() {
      while (saved < revision) {
        if (status) status.textContent = "Guardando selección…";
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
          if (status && saved === revision) status.textContent = "Selección guardada";
          notice.hidden = true;
        } catch {
          if (status) status.textContent = "Selección sin guardar";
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
      if (event.target.name !== "grupos" && !/^(decision|persona|modalidad|turno|consolidar|ampliar|acuerdo|caso)-/.test(event.target.name || "")) return;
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
          const button = document.querySelector("[data-final]") || form.querySelector("button[type=submit]");
          processing(form, button);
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
  choice.disabled = false;
});

// La salida con cambios pendientes ya está protegida y cada fila está lista.
const accountReview = document.querySelector("[data-account-review]");
if (accountReview) {
  accountReview.hidden = false;
  document.querySelector("[data-finance-loading]")?.remove();
}

document.querySelectorAll('.import-case select[name^="modalidad-"]').forEach(function (select) {
  select.addEventListener("change", function () {
    const box = select.closest(".import-case");
    const choice = box.querySelector('input[type=radio]:checked');
    if (!select.value || choice?.value !== "pendiente") return;
    const keep = box.querySelector('input[value="conservar"]');
    if (keep && !box.querySelector('select[name^="persona-"]')) keep.checked = true;
  });
});

// Una sola decisión de identidad para las hojas relacionadas.
document.querySelectorAll("form[data-save]").forEach(form => {
  const cases = Array.from(form.querySelectorAll("[data-case]"));
  const money = value => "$ " + (value / 100).toLocaleString("es-AR", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
  const summary = document.querySelector("[data-review-total]");
  function show(card, changed) {
    const field = key => card.querySelector('[name$="-' + key + '"]');
    const checked = key => card.querySelector('[name$="-' + key + '"]:checked')?.value;
    if (changed === field("primary")) {
      const source = changed.selectedOptions[0].dataset;
      field("first").value = source.first;
      field("last").value = source.last;
    }
    card.querySelector("[data-title]").textContent = field("first").value + " " + field("last").value;
    const same = field("identity") ? checked("identity") === "same" : checked("approve");
    const different = checked("identity") === "different";
    const season = field("mode").value === "temporada";
    const price = field("price").value.trim();
    const amount = Number(card.dataset.amount);
    const raw = price.replace(/[$.\s]/g, "").replace(",", ".");
    const cents = Math.round(Number(raw) * 100);
    const compatible = season && amount && amount === cents;
    card.querySelector("[data-plan]").hidden = different || checked("identity") === "later";
    card.querySelector("[data-season-plan]").hidden = !season;
    card.querySelector("[data-price-field]").hidden = !season;
    card.querySelector("[data-shift]").textContent = field("shift").selectedOptions[0].text;
    card.querySelector("[data-mode]").textContent = field("mode").selectedOptions[0].text;
    card.querySelector("[data-price]").textContent = cents > 0 ? money(cents) : "Sin definir";
    if (field("money")) {
      card.querySelector("[data-money]").hidden = !compatible;
      if (!compatible || different || checked("identity") === "later") {
        card.querySelectorAll('[name$="-money"]').forEach(el => el.checked = false);
      }
    }
    const decision = checked("money");
    const split = card.querySelector("[data-split]");
    if (split) {
      split.hidden = decision !== "included";
      if (split.hidden) field("split").checked = false;
    }
    const proposed = compatible && decision !== "unknown" ? amount + (decision === "extra" ? Number(card.dataset.deposit) : 0) : 0;
    card.querySelector("[data-paid]").textContent = proposed ? money(proposed) : "Por revisar";
    card.querySelector("[data-due]").textContent = !proposed ? "Saldo por determinar" :
      (proposed > cents ? "Excedente " : "Saldo estimado ") + money(Math.abs(cents - proposed));
    const received = same && decision && field("shift").value ? proposed : 0;
    card.dataset.received = received;
    card.dataset.historical = same && season && checked("historic") && field("shift").value ? "1" : "0";
    const extended = !season || !field("extend") || checked("extend");
    const ready = Boolean(same && field("shift").value && extended);
    card.dataset.ready = String(Number(ready));
    card.dataset.different = String(Number(different));
    card.dataset.matched = String(Number(!field("identity") || same || different));
    card.dataset.season = String(Number(!different && season));
    card.dataset.eligible = String(Boolean(ready && field("identity") && compatible &&
      Number(card.dataset.deposit) && !decision && field("money")));
    const progress = card.closest(".grouped-case")?.querySelector("[data-progress]");
    if (progress) progress.textContent = received ? " · " + money(received) :
      different ? " · Personas diferentes" : same && field("shift").value ? " · Sin cobro" : " · Por revisar";
    card.querySelector("[data-conclusion]").textContent = different ? "Se abrirá un legajo por variante. Los meses sin turno y los pagos quedarán pendientes." :
      !same ? "Sin confirmar. Este caso quedará pendiente." :
      !field("shift").value ? "Elegí un turno para continuar." :
      (season ? "Una inscripción de temporada. " : "Inscripciones mensuales. ") +
      (card.dataset.historical==="1" ? "Se confirmará el pago con monto desconocido." : received ? "Al importar confirmás que se recibieron " + money(received) + "." : "Se importará sin registrar pagos.");
  }
  const groups = Array.from(form.querySelectorAll("[data-bulk]"), box => {
    const all = box.querySelector("[data-all-rule]");
    const options = [...box.querySelectorAll("[data-choose]")];
    const search = box.querySelector("[data-rule-search]");
    const normalized = text => text.normalize("NFD").replace(/[\u0300-\u036f]/g,"").toLowerCase();
    search?.addEventListener("input", () => {
      for (const el of options) el.closest(".bulk-row").hidden = !normalized(el.parentElement.textContent).includes(normalized(search.value));
    });
    search?.addEventListener("keydown", e => { if (e.key === "Enter") e.preventDefault(); });
    function sync(el) {
      const mode = el.closest(".bulk-row").querySelector("[data-mode-choice]");
      if (mode) mode.selectedIndex = el.checked ? Math.max(mode.selectedIndex,1) : 0;
    }
    for (const el of options) {
      const mode = el.closest(".bulk-row").querySelector("[data-mode-choice]");
      if (mode) {
        mode.addEventListener("change",()=>{el.checked=!!mode.value;});
        el.addEventListener("change",()=>sync(el));
      }
    }
    all.addEventListener("change", () => options.forEach(el => {el.checked=all.checked;sync(el);}));
    return {box,all,options};
  });
  if (!summary) return;
  const stats = JSON.parse(document.querySelector("[data-counts]").dataset.counts);
  const exclusions = new Set();
  const chooser = form.querySelector("[data-batch-options]");
  function candidates() {
    return cases.filter(card => card.dataset.eligible === "true");
  }
  function optionsForDeposits() {
    if (!chooser) return;
    chooser.replaceChildren();
    const eligible = candidates();
    for (const card of eligible) {
      const label = document.createElement("label");
      const input = document.createElement("input");
      input.type = "checkbox";
      input.checked = !exclusions.has(card);
      input.addEventListener("change", e => {
        e.stopPropagation();
        if (input.checked) exclusions.delete(card); else exclusions.add(card);
        form.querySelector("[data-included]").disabled = !eligible.some(c => !exclusions.has(c));
      });
      label.append(input, " " + card.querySelector("[data-title]").textContent +
        " · Seña " + money(Number(card.dataset.deposit)) + " incluida en " + money(Number(card.dataset.amount)));
      chooser.append(label);
    }
    if (!eligible.length) chooser.textContent = "No hay señas disponibles para esta selección.";
    form.querySelector("[data-included]").disabled = !eligible.some(c => !exclusions.has(c));
  }
  form.querySelector("[data-included]")?.addEventListener("click", () => {
    const selected = candidates().filter(card => !exclusions.has(card));
    for (const card of selected) {
      card.querySelector('[name$="-money"][value="included"]').checked = true;
      show(card);
    }
    update();
    if (selected.length) selected[0].querySelector('[value="included"]').dispatchEvent(new Event("change",{bubbles:true}));
  });
  function tally(administrative, mergedMonths, mergedSeasons) {
    let pending = stats.otros_pendientes, identities = stats.otras_identidades;
    let payments = stats.otros_pagos, added = stats.nuevos + stats.otras_altas;
    let people = stats.personas + stats.otras_variantes;
    let months = stats.meses + stats.otros_meses, seasons = stats.temporadas + stats.otros_cambios;
    for (const card of cases) {
      const d = card.dataset;
      const separate = d.different === "1", ready = d.ready === "1";
      if (!separate && !ready) pending++;
      if (d.matched === "0") identities++;
      if (separate) people += Number(d.variants)-1;
      added += separate ? Number(d.variants) : Number(ready);
      if (d.payChoice === "1" && !(ready && (Number(d.received) || Number(d.historical)))) payments++;
      const delta = Number(d.season)-Number(d.initialSeason);
      seasons += delta;
      months -= delta*Number(d.rows);
    }
    const linked = new Set(stats.known_ids);
    for (const line of form.querySelectorAll('[data-item][data-review="1"]')) {
      const d = line.dataset;
      const action = line.querySelector('input[name^="decision-"]:checked, input[type=hidden][name^="decision-"]')?.value;
      const target = line.querySelector('select[name^="persona-"]')?.value;
      const resolved = action==="omitir" || action==="crear" || (action==="asociar" && target) ||
                       (d.known && ["usar_excel","conservar"].includes(action));
      if (action==="asociar" && target) {
        if (target.startsWith("fila-") || linked.has(target)) people--;
        else linked.add(target);
      }
      if (action==="crear") added++;
      const modes = Array.from(line.querySelectorAll("[data-original-mode]"));
      months += modes.reduce((n,el)=>n+Number(el.value==="mes")-Number(el.dataset.originalMode==="mes"),0);
      seasons += Number(modes.some(el=>el.value==="temporada")) -
                 Number(modes.some(el=>el.dataset.originalMode==="temporada"));
      const incomplete = d.enrollment==="1" && Array.from(line.querySelectorAll("select")).some(el =>
        /^(turno|modalidad)-/.test(el.name) && !el.value);
      if (!resolved || (action!=="omitir" && incomplete)) pending++;
      if (d.identity==="1" && !resolved) identities++;
    }
    for (const {box, options} of groups) {
      const count = options.filter(el => el.checked).length;
      const left = options.length-count;
      if (box.dataset.bulk==="turnos") {pending+=left; continue;}
      if (box.dataset.bulk==="temporadas") {
        const all = box.querySelector("[data-contracts]:checked");
        added += all ? options.length : count;
        if (!all) pending+=left;
      }
      payments+=left;
    }
    months -= mergedMonths;
    seasons += mergedSeasons;
    const set = (key,value) => {document.querySelector("[data-count-"+key+"]").textContent=value;};
    set("open",pending);
    set("identities",identities);
    set("people",people);
    set("new",added);
    set("payments",payments);
    set("existing",linked.size);
    set("defined",linked.size+added);
    set("modes",months+" / "+seasons);
    document.querySelector("[data-admin-summary]").textContent = administrative + " con monto desconocido · " +
      (months+seasons) + " inscripciones propuestas · " + pending + " para revisar";
    optionsForDeposits();
  }
  function update() {
    let total = Number(summary.dataset.previous);
    cases.forEach(card => { total += Number(card.dataset.received); });
    const selection = {};
    let administrative = Number(summary.dataset.priorAdmin || 0) + cases.reduce((n,card)=>n+Number(card.dataset.historical),0);
    let mergedMonths = 0, mergedSeasons = 0;
    for (const {box,all,options} of groups) {
      const ids = [];
      const modes = {};
      let received=0;
      for (const el of options) {
        if (!el.checked) continue;
        ids.push(el.dataset.choose);
        received+=Number(el.dataset.value);
        if (el.dataset.accounts) {
          const mode = el.closest(".bulk-row").querySelector("[data-mode-choice]")?.value;
          if (mode) modes[el.dataset.choose]=mode;
          administrative += mode==="temporada" ? 1 : Number(el.dataset.accounts);
          if (mode==="temporada") {mergedMonths += Number(el.dataset.accounts); mergedSeasons++;}
        }
      }
      all.checked = ids.length === options.length;
      all.indeterminate = ids.length > 0 && !all.checked;
      box.dataset.selection = all.checked ? "all" : all.indeterminate ? "some" : "none";
      box.querySelector("progress").value = ids.length;
      box.querySelector("[data-chosen]").textContent = ids.length === options.length
        ? "Grupo completo" : ids.length ? "Selección parcial" : "Sin seleccionar";
      box.querySelector("[data-counter]").textContent = " · " + ids.length + " de " + options.length + (received ? " · " + money(received) : "");
      const contracts = !!box.querySelector("[data-contracts]:checked");
      if (ids.length || contracts) selection[box.dataset.bulk]={stamp:box.dataset.stamp,ids,contracts,modes};
      total += received;
    }
    form.elements.sin_importe.value = String(administrative);
    tally(administrative, mergedMonths, mergedSeasons);
    form.elements.grupos.value=JSON.stringify(selection);
    form.elements.total_confirmado.value=String(total);
    summary.textContent = total ? "Dinero a registrar " + money(total) : "Sin cobros seleccionados";
  }
  // Actualizar antes de que el guardado de la página tome la instantánea.
  form.addEventListener("change", e => {
    if (e.target.closest("[data-bulk]") && (e.target.type==="checkbox" || e.target.matches("[data-mode-choice]"))) {
      update();
      form.elements.grupos.dispatchEvent(new Event("change",{bubbles:true}));
    }
  });
  cases.forEach(card => {
    show(card);
    ["input", "change"].forEach(event => card.addEventListener(event, e => {show(card, e.target); update();}));
  });
  form.addEventListener("change", update);
  update();
});
