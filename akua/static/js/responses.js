(() => {
  const $ = selector => document.querySelector(selector);
  const notice = (message, failed=false) => {
    const out=$("[data-result]");
    if (out) {
      out.setAttribute("role",failed ? "alert":"status");
      out.textContent=message;
    }
  };
  async function response(url, opts) {
    const res=await fetch(url,opts);
    if(res.redirected) {
      location.replace("/acceso");
      throw Error("Volvé a ingresar.");
    }
    if (!(res.headers.get("Content-Type")||"").includes("application/json"))
      throw Error("Volvé a abrir la pantalla y revisá la sesión.");
    const result=await res.json();
    if(!res.ok) throw Error(result.error || "No se completó la operación.");
    return result;
  }
  function post(e, handler) {
    e.preventDefault();
    const form=e.currentTarget, body=new FormData(form);
    if (!e.submitter) return;
    body.set("accion",e.submitter.value);
    response(form.action,{method:"POST",body}).then(handler).catch(err=>notice(err.message,true));
  }
  const family=$(".family-form");
  const poll=()=>response(family?.dataset.statusUrl || "/formularios/estado")
    .then(update).catch(err=>notice(err.message,true));
  function update(result) {
    if(family && !result.busy && !result.error && !result.pending) return poll();
    notice(result.message, result.error);
    if(result.busy) {
      setTimeout(poll,1200);
    } else if(!result.error) {
      if (family) {
        $("[data-reply]").textContent=result.label;
        $("[data-reply]").closest("p").hidden=result.label==="Sin recibir";
        const next=$("[data-next-step]");
        const links=next || $("[data-reviews]");
        if (next && !result.pending.length) {
          if(next.hasAttribute("data-reviews")) location.reload();
          return;
        }
        if (next) {
          next.setAttribute("data-reviews","");
          $("[data-family-state]").textContent="Recibido para revisar";
        }
        links.replaceChildren();
        for (const item of next? result.pending.slice(0,1) : result.pending) {
          const a=document.createElement("a");
          a.className="btn btn-primary";
          a.href=item.url;
          a.textContent="Revisar respuesta recibida"+(result.pending.length>1?" · "+result.pending.length+" pendientes":"");
          links.append(a);
        }
      } else if ($("[data-inbox-url]")) {
        location.replace($("[data-inbox-url]").dataset.inboxUrl);
      }
    }
  }
  if ($("[data-busy]")) poll();
  document.querySelectorAll("[data-google]").forEach(form=>form.addEventListener("submit",e=>post(e,update)));
  const contact=$("[data-contact]");
  if(contact){
    const selector=contact.elements.contacto;
    const message=contact.querySelector("textarea");
    const whatsapp=contact.querySelector("[value=whatsapp]");
    const gmail=contact.querySelector("[value=gmail]");
    const copy=contact.querySelector("[data-copy]");
    function choose() {
      const info=selector.selectedOptions[0].dataset;
      $("[data-phone-label]").textContent=info.phone?"+"+info.phone:(info.raw?"Revisar número":"Sin informar");
      $("[data-email-label]").textContent=info.email || "Sin correo válido";
      const missing=[!info.phone && "el celular con código de área", !info.email && "el correo"].filter(Boolean);
      $("[data-contact-hint]").textContent=missing.length ?
        "Completá "+missing.join(" y ")+" en Datos personales → Gestionar tutores." :
        "Verificá el celular internacional. El número guardado se conserva.";
      if (whatsapp) {
        whatsapp.disabled=!info.phone;
        gmail.disabled=!info.email;
        contact.elements.confirmo.checked=false;
      }
    }
    if(selector) {choose(); selector.addEventListener("change",choose);}
    let working=false;
    async function perform(action) {
      if(working || !message) return;
      if(action==="informar" && !contact.elements.confirmo?.checked) {
        notice("Marcá la confirmación después de enviar el mensaje.",true);
        return;
      }
      working=true;
      const body=new FormData(contact);
      if(selector) selector.disabled=true;
      try {
        if (!contact.elements.codigo.value) {
          const data=new FormData();
          data.set("csrf",body.get("csrf"));
          data.set("sello",body.get("sello"));
          data.set("preparar","1");
          const result=await response(contact.dataset.prepare,{method:"POST",body:data});
          contact.elements.codigo.value=result.code;
          body.set("codigo",result.code);
          message.value=result.body;
          $("[data-body]").hidden=false;
          if ($("[data-confirm]")) $("[data-confirm]").hidden=false;
          if ($("[data-manual]")) $("[data-manual]").hidden=true;
          $("[data-invitation]").hidden=false;
          const state=$("[data-family-state]");
          if(state?.textContent==="Sin preparar") state.textContent="Pendiente de respuesta";
          $("[data-invitation]").textContent=result.sent?"Envío informado · "+result.sent:"Preparada · "+result.prepared;
        }
        if (action==="preparar") {
          message.closest("details").open=true;
          notice("Invitación preparada. Revisá el destinatario antes de enviar.");
          return;
        }
        if (action==="copiar") {
          try {await navigator.clipboard.writeText(message.value);notice("Mensaje y enlace copiados.");}
          catch {message.closest("details").open=true;message.select();notice("Presioná Ctrl+C para copiar el mensaje seleccionado.");}
          return;
        }
        body.set("accion",action);
        const result=await response(contact.action,{method:"POST",body});
        if (result.sent) {
          if (location.pathname.startsWith("/chicos/")) location.reload();
          else location.replace(contact.dataset.return);
        } else {
          notice("Verificá el destinatario y enviá desde la otra ventana. Después usá Registrar envío.");
        }
      } catch(err) {notice(err.message,true);}
      finally {
        if(selector) selector.disabled=false;
        working=false;
      }
    }
    contact.addEventListener("submit", e=>{
      e.preventDefault();
      if (e.submitter) perform(e.submitter.value);
    });
    if (message) $("[data-manual]")?.addEventListener("submit",e=>{
      e.preventDefault();
      perform("preparar");
    });
    copy?.addEventListener("click",()=>perform("copiar"));
  }
  const filter=$("[data-state]"), query=$("[data-query]");
  if(filter) {
    const normalize=s=>s.toLowerCase().normalize("NFD").replace(/[\u0300-\u036f]/g,"");
    function apply() {
      let visible=0;
      document.querySelectorAll("[data-row]").forEach(row=>{
        const state=filter.value;
        const matches=!state || row.dataset.row===state || (state==="conflicto" && row.dataset.conflict==="1");
        row.hidden=!matches || !normalize(row.dataset.name).includes(normalize(query.value.trim()));
        if (!row.hidden) visible++;
      });
      $("[data-empty]").hidden=visible!==0;
      document.querySelectorAll("[data-filter]").forEach(btn => {
        btn.setAttribute("aria-pressed", String(filter.value === btn.dataset.filter));
      });
    }
    filter.onchange=query.oninput=apply;
    apply();
    document.querySelectorAll("[data-filter]").forEach(btn=>btn.onclick=()=>{
      filter.value=filter.value===btn.dataset.filter?"":btn.dataset.filter;
      apply();
    });
    if(location.hash==="#configurar") $("#configurar").open=true;
  }
  $("[data-safe]")?.addEventListener("click",()=>document.querySelectorAll("[data-safe-field]").forEach(c=>c.checked=true));
  $("[data-uncheck]")?.addEventListener("click",()=>document.querySelectorAll("[name=campo]").forEach(c=>c.checked=false));
})();

(() => {
  const review=document.querySelector("[data-review]");
  if(!review) return;
  const fields=Array.from(review.querySelectorAll("[name=campo]"));
  const targets=document.querySelector("[data-targets]");
  const key="revision-"+review.dataset.review;
  const remember=()=>{
    // Solo identificadores opacos de las casillas marcadas para el regreso.
    try {sessionStorage.setItem(key,JSON.stringify({
      stamp:review.elements.sello.value,expires:Date.now()+900000,keys:fields.filter(c=>c.checked && !c.disabled).map(c=>c.dataset.version)
    }));} catch {}
  };
  targets?.addEventListener("submit",remember);
  targets?.querySelector("[data-manage]")?.addEventListener("click",remember);
  targets?.addEventListener("change",()=>{
    review.querySelector("[value=aplicar]").disabled=true;
    targets.querySelector("button").focus();
  });
  try {
    const saved=JSON.parse(sessionStorage.getItem(key));
    sessionStorage.removeItem(key);
    if(saved && saved.expires>Date.now()) {
      const stale=saved.stamp!==review.elements.sello.value;
      fields.forEach(c=>c.checked=saved.keys.includes(c.dataset.version));
      const notice=review.querySelector("[data-restored]");
      notice.hidden=false;
      notice.textContent=stale?"Cambió la comparación. Se conservaron tus elecciones para los datos que siguen iguales. Revisá el responsable y las diferencias.":"Se recuperó tu selección. Revisala antes de confirmar.";
    }
  } catch {}
  function count(){
    let added=0,changed=0,kept=review.querySelectorAll("[data-locked-difference]").length;
    fields.forEach(c=>{
      const mode=Array.from(review.querySelectorAll("[data-adult-mode]")).find(m=>c.value.startsWith(m.dataset.adultMode));
      c.disabled=!!mode && ["conservar","pendiente"].includes(mode.value);
      const use=c.checked && !c.disabled;
      if(use) c.dataset.change==="new"?added++:changed++;
      else if(c.dataset.change==="modify") kept++;
      const keep=c.closest("[data-comparison-row]").querySelector("[data-keep]");
      keep.setAttribute("aria-pressed",String(!use));
      keep.disabled=c.disabled;
    });
    const out=review.querySelector("[data-count]");
    if(out) out.textContent="Datos para completar · "+added+" · Para cambiar · "+changed+" · Diferencias sin aplicar · "+kept;
  }
  review.querySelectorAll("[data-keep]").forEach(button=>{
    button.addEventListener("click",()=>{
      button.closest("[data-comparison-row]").querySelector("[name=campo]").checked=false;
    });
  });
  review.addEventListener("change",count);
  review.addEventListener("click",count);
  count();
  // La restauración es síncrona, pero el script diferido puede ejecutarse
  // después de que el HTML ya sea visible. No permitir editar ni salir a
  // Gestionar tutores hasta haber recuperado la selección y sus controles.
  review.removeAttribute("inert");
  targets?.removeAttribute("inert");
  const loading=document.querySelector("[data-review-loading]");
  if(loading) loading.hidden=true;
  review.dataset.reviewReady="1";
})();

(() => {
  function reveal(selector){
    const section=document.querySelector(selector);
    if(!section) return;
    if(section.tagName==="DETAILS") section.open=true;
    section.scrollIntoView({block:"nearest"});
    section.querySelector("summary,select,button:not([disabled]),a")?.focus({preventScroll:true});
  }
  document.querySelector("[data-go-family]")?.addEventListener("click",()=>reveal(".family-form"));
  document.querySelector("[data-go-complete]")?.addEventListener("click",()=>reveal("#consulta-completa"));
  document.querySelector("[data-search-family]")?.addEventListener("click",()=>{
    document.querySelector(".family-form [value=buscar]")?.click();
    reveal(".family-form");
  });
})();
