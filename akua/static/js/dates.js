// Una sola ventana por página. La fecha civil viaja en el control ISO original.
(() => {
  "use strict";
  const fields = [...document.querySelectorAll('input[type="date"]')];
  if (!fields.length || !window.HTMLDialogElement || !HTMLDialogElement.prototype.showModal || !window.MutationObserver) return;

  const pad = n => String(n).padStart(2, "0");
  const local = (y,m,d) => {
    const dt = new Date(2000,0,1,12);
    dt.setFullYear(y,m-1,d);
    return dt;
  };
  const iso = dt => [String(dt.getFullYear()).padStart(4,"0"),pad(dt.getMonth()+1),pad(dt.getDate())].join("-");
  const dateOf = s => local(...s.split("-").map(Number));
  const today = () => iso(new Date());
  const show = value => value.split("-").reverse().join("/");
  const months = "Enero Febrero Marzo Abril Mayo Junio Julio Agosto Septiembre Octubre Noviembre Diciembre".split(" ");
  const plus = (s,n) => {
    const d = dateOf(s);
    d.setDate(d.getDate()+n);
    return d.getFullYear()<1 ? "0001-01-01" : d.getFullYear()>9999 ? "9999-12-31" : iso(d);
  };
  const dialog = document.createElement("dialog");
  dialog.className = "date-window";
  dialog.id = "fechas";
  dialog.setAttribute("aria-labelledby","calendar-title");
  dialog.innerHTML = `
    <div class="date-title"><strong id="calendar-title"></strong><button type="button" aria-label="Cerrar calendario" data-close>×</button></div>
    <div class="date-toolbar">
      <button type="button" aria-label="Mes anterior" data-prev>‹</button>
      <select aria-label="Mes"></select>
      <input type="number" inputmode="numeric" aria-label="Año" step="1">
      <button type="button" aria-label="Mes siguiente" data-next>›</button>
    </div>
    <div class="weekdays" aria-hidden="true"><span>Lu</span><span>Ma</span><span>Mi</span><span>Ju</span><span>Vi</span><span>Sá</span><span>Do</span></div>
    <div class="days" role="group" aria-label="Días"></div>
    <div class="date-footer"><button type="button" data-today>Hoy</button><span class="date-value" aria-live="polite"></span><button type="button" data-clear>Limpiar</button></div>`;
  document.body.append(dialog);
  const get = selector => dialog.querySelector(selector);
  const year = get("input"), month = get("select"), days = get(".days");
  months.forEach((name,i) => month.add(new Option(name, String(i+1))));
  let current, cursor;
  function bounds(entry) {
    const {native} = entry;
    let min = native.min || "0001-01-01", max = native.max || "9999-12-31";
    if (["starts_on","ends_on"].includes(native.name)) {
      const form = native.form.elements;
      const range = form.period_id.selectedOptions[0]?.dataset;
      min = range?.start || min;
      max = range?.end || max;
      const start = form.starts_on.value;
      if (native.name === "ends_on" && start >= min && start <= max) min = start;
    }
    return {min,max};
  }
  function limit(value) {
    const {min,max} = bounds(current);
    return value < min ? min : value > max ? max : value;
  }
  function paint(value, focus=false) {
    cursor = limit(value);
    const [y,m] = cursor.split("-").map(Number);
    const {min,max} = bounds(current);
    year.min = Number(min.slice(0,4));
    year.max = Number(max.slice(0,4));
    year.value = y;
    month.value = m;
    const key = cursor.slice(0,7);
    const allowed = k => k >= min.slice(0,7) && k <= max.slice(0,7);
    for (const opt of month.options) opt.disabled = !allowed(key.slice(0,5)+pad(opt.value));
    get("[data-prev]").disabled = key === min.slice(0,7);
    get("[data-next]").disabled = key === max.slice(0,7);
    get("[data-today]").disabled = today() !== limit(today());
    get("[data-clear]").hidden = current.text.required;
    get(".date-value").textContent = show(current.native.value) || "Sin fecha";
    const offset = (local(y,m,1).getDay()+6)%7;
    const last = local(y,m+1,0).getDate(), now = today();
    days.replaceChildren();
    for (let n=0; n<offset; n++) days.append(document.createElement("span"));
    for (let n=1; n<=last; n++) {
      const date = key+"-"+pad(n), btn = document.createElement("button");
      btn.type = "button";
      btn.textContent = n;
      btn.dataset.day = date;
      btn.setAttribute("aria-label", n+" de "+months[m-1]+" de "+y);
      btn.setAttribute("aria-pressed", String(date === current.native.value));
      if (date === now) btn.setAttribute("aria-current","date");
      btn.disabled = date < min || date > max;
      btn.tabIndex = date === cursor ? 0 : -1;
      days.append(btn);
    }
    if (focus) get('[tabindex="0"]').focus({preventScroll:true});
  }
  function shift(n, focus=false) {
    const d = dateOf(cursor), next = local(d.getFullYear(),d.getMonth()+1+n,1);
    if (next.getFullYear()<1 || next.getFullYear()>9999) return;
    const last = local(next.getFullYear(),next.getMonth()+2,0).getDate();
    next.setDate(Math.min(last,d.getDate()));
    paint(iso(next),focus);
  }
  function select(date) {
    const {text} = current;
    text.value = show(date);
    text.dispatchEvent(new Event("input",{bubbles:true}));
    text.dispatchEvent(new Event("change",{bubbles:true}));
    dialog.close();
  }
  get("[data-prev]").onclick = () => shift(-1);
  get("[data-next]").onclick = () => shift(1);
  get("[data-today]").onclick = () => select(today());
  get("[data-clear]").onclick = () => select("");
  get("[data-close]").onclick = () => dialog.close();
  dialog.addEventListener("click", event => {
    const day = event.target.dataset.day;
    if (day) select(day);
    if (event.target === dialog) {
      const r = dialog.getBoundingClientRect();
      if (event.clientX<r.left || event.clientX>r.right || event.clientY<r.top || event.clientY>r.bottom) dialog.close();
    }
  });
  dialog.addEventListener("close", () => {
    current?.button.setAttribute("aria-expanded","false");
    current?.text.focus({preventScroll:true});
  });
  month.onchange = () => shift(Number(month.value)-Number(cursor.slice(5,7)));
  year.onfocus = () => year.select();
  year.onchange = () => {
    const y = Math.max(Number(year.min), Math.min(Number(year.max), Number(year.value) || Number(cursor.slice(0,4))));
    shift((Math.trunc(y)-Number(cursor.slice(0,4)))*12);
  };
  year.onkeydown = e => {
    if (e.key === "Enter") {
      e.preventDefault();
      year.onchange();
      get('[tabindex="0"]').focus();
    }
  };
  days.onkeydown = e => {
    const weekday = (dateOf(cursor).getDay()+6)%7;
    const move = {ArrowLeft:-1,ArrowRight:1,ArrowUp:-7,ArrowDown:7,Home:-weekday,End:6-weekday};
    if (Object.hasOwn(move,e.key)) {
      e.preventDefault();
      paint(plus(cursor, move[e.key]), true);
    } else if (["PageUp","PageDown"].includes(e.key)) {
      e.preventDefault();
      shift((e.key === "PageUp"?-1:1)*(e.shiftKey?12:1), true);
    }
  };
  function open(entry) {
    current = entry;
    get("#calendar-title").textContent = entry.caption;
    paint(entry.native.value || today());
    dialog.showModal();
    entry.button.setAttribute("aria-expanded","true");
    get('[tabindex="0"]').focus({preventScroll:true});
  }
  function enhance(native,i) {
    const wrap = document.createElement("span");
    wrap.dataset.calendar = native.name;
    wrap.innerHTML = `<input type="text" maxlength="10" autocomplete="off" placeholder="DD/MM/AAAA">
      <button type="button" aria-haspopup="dialog" aria-controls="fechas" aria-expanded="false">
        <svg viewBox="0 0 24 24" width="19" height="19" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" aria-hidden="true"><rect x="3" y="5" width="18" height="16" rx="3"/><path d="M7.5 3v4m9-4v4M3 10h18m-13 5h3m3 0h2"/></svg>
      </button>`;
    const text = wrap.querySelector("input"), button = wrap.querySelector("button");
    const label = native.closest("label");
    const caption = label?.textContent.trim().split(/\*|\(|\n/)[0].trim() || "Fecha";
    const entry = {native,text,button,caption};
    text.id = "fecha-"+i;
    text.value = show(native.value);
    text.setAttribute("aria-label",caption+" · DD/MM/AAAA");
    button.setAttribute("aria-label","Abrir calendario de "+caption);
    button.onclick = () => open(entry);
    text.addEventListener("keydown", e => {
      if (e.key === "ArrowDown" || e.key === "F4") {
        e.preventDefault();
        open(entry);
      }
    });
    const validate = () => {
      const raw = text.value.trim();
      const match = /^(\d{2})\/(\d{2})\/(\d{4})$/.exec(raw);
      const date = match && [match[3],match[2],match[1]].join("-");
      const {min,max} = bounds(entry);
      let message = "";
      if (raw && (!date || date.slice(0,4)==="0000" || iso(dateOf(date)) !== date)) message = "Escribí una fecha válida en formato DD/MM/AAAA.";
      else if (date && date < min) message = "La primera fecha permitida es "+show(min)+".";
      else if (date && date > max) message = "La última fecha permitida es "+show(max)+".";
      native.value = !message && date ? date : "";
      text.setCustomValidity(message);
      text.setAttribute("aria-invalid",String(Boolean(message)));
    };
    const sync = () => {
      const enrollment = ["starts_on","ends_on"].includes(native.name);
      const inactive = enrollment && label.hidden;
      button.disabled = text.disabled = native.disabled || inactive;
      text.required = !text.disabled && (native.required || enrollment);
      validate();
    };
    text.addEventListener("input",validate);
    text.addEventListener("change", () => {
      validate();
      native.dispatchEvent(new Event("change",{bubbles:true}));
    });
    native.addEventListener("invalid",e => e.preventDefault());
    native.form?.addEventListener("reset", () => setTimeout(() => {text.value=show(native.value); sync();},0));
    if (["starts_on","ends_on"].includes(native.name)) {
      native.form.addEventListener("change",sync);
      native.form.elements.starts_on.addEventListener("change",sync);
    }
    new MutationObserver(sync).observe(native,{attributes:true,attributeFilter:["disabled","required","min","max"]});
    sync();
    native.after(wrap);
    native.hidden = true;
    if (label) label.htmlFor = text.id;
  }
  // El control nativo se conserva hasta que la alternativa está lista.
  fields.forEach((field,i) => {
    try { enhance(field,i); } catch { field.hidden = false; }
  });
})();
