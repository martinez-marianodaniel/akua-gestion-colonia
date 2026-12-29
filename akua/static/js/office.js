(() => {
  "use strict";
  // El legajo se puede recorrer mientras se cargan los controles de cada ficha.
  const nav = document.querySelector("nav.tabs");
  if (nav) {
    const tabs = Array.from(nav.querySelectorAll('[role="tab"]'));
    history.scrollRestoration = "manual";
    function selectTab(hash, focus) {
      const active = tabs.find(t => t.hash === hash) || tabs[0];
      for (const tab of tabs) {
        const selected = tab === active;
        const panel = document.getElementById(tab.getAttribute("aria-controls"));
        tab.classList.toggle("is-current", selected);
        tab.setAttribute("aria-selected", String(selected));
        tab.tabIndex = selected ? 0 : -1;
        panel.hidden = !selected;
        panel.classList.toggle("is-open", selected);
      }
      if (focus) active.focus({preventScroll:true});
      // A distintas resoluciones la hoja, el espacio de trabajo o la página desplazan.
      for (let el = nav.parentElement; el; el = el.parentElement) el.scrollTop = 0;
      document.scrollingElement.scrollTop = 0;
    }
    function activate(tab) {
      if (!tab.classList.contains("is-current")) {
        const notice=document.querySelector(".workspace > .banner");
        if (notice) notice.hidden=true;
      }
      if (location.hash !== tab.hash) history.replaceState(history.state, "", tab.hash);
      selectTab(tab.hash, true);
    }
    tabs.forEach((tab, index) => {
      tab.addEventListener("click", event => {
        if (event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
        event.preventDefault();
        activate(tab);
      });
      tab.addEventListener("keydown", event => {
        const keys = {ArrowLeft:(index+tabs.length-1)%tabs.length, ArrowRight:(index+1)%tabs.length,
                      Home:0, End:tabs.length-1, " ":index};
        if (!Object.hasOwn(keys, event.key)) return;
        event.preventDefault();
        activate(tabs[keys[event.key]]);
      });
    });
    function fromUrl() { selectTab(location.hash || "#" + nav.dataset.initial, false); }
    fromUrl();
    window.addEventListener("pageshow", fromUrl);
    window.addEventListener("hashchange", () => {
      if (location.hash !== "#contenido") fromUrl();
    });
  }

  document.querySelector("[data-dismiss]")?.addEventListener("click", event => {
    event.currentTarget.closest(".banner").remove();
  });
  document.querySelectorAll("[data-jump]").forEach(button => {
    button.addEventListener("click", () => {
      const target = document.getElementById(button.dataset.jump);
      if (!target) return;
      target.focus({preventScroll:true});
      target.scrollIntoView({block:"start"});
    });
  });
  const reveal = document.querySelector("[data-reveal-password]");
  if (reveal) {
    const fields = reveal.form.querySelectorAll('input[type=password]');
    const hide = () => {
      reveal.checked = false;
      fields.forEach(field => { field.type = "password"; });
    };
    reveal.addEventListener("change", () => {
      fields.forEach(field => { field.type = reveal.checked ? "text" : "password"; });
    });
    reveal.form.addEventListener("submit", hide);
    window.addEventListener("pageshow", hide);
    document.addEventListener("visibilitychange", () => { if (document.hidden) hide(); });
  }
})();

// El panel de la lista se reemplaza sin recargar la página.
document.addEventListener("click", async event => {
  const button = event.target.closest("button[data-direct]");
  if (!button || button.hasAttribute("aria-busy")) return;
  const list = button.closest("[data-contact-url]");
  const message = list.querySelector(".contact-status");
  button.setAttribute("aria-busy", "true");
  message.textContent = "";
  try {
    const response = await fetch(list.dataset.contactUrl, {
      method: "POST", redirect: "error",
      body: new URLSearchParams({
        csrf: list.dataset.csrf, campo: button.dataset.direct, destino: button.dataset.destination
      })
    });
    const result = await response.json();
    if (!result.opened) message.textContent = result.error || "No se pudo abrir el contacto.";
  } catch {
    message.textContent = "No se pudo abrir el contacto. Actualizá la vista y probá de nuevo.";
  } finally {
    button.removeAttribute("aria-busy");
  }
});
