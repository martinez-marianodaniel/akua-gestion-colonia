for (const picker of document.querySelectorAll("[data-elegir]")) {
  const form=picker.form, kind=picker.dataset.elegir;
  const dialog=document.querySelector("#local-files");
  const error=document.querySelector("[data-picker-error]");
  function select(path) {
    if(!path) return;
    form.elements.ruta.value=path;
    form.elements.ruta.title=path;
    form.querySelector('button[name="accion"]').disabled=false;
    form.querySelector("[data-restore]")?.remove();
    dialog?.close();
  }
  async function choose(folder="") {
    const data=new FormData();
    data.set("csrf", form.elements.csrf.value);
    data.set("tipo",kind);
    data.set("carpeta",folder);
    picker.disabled=true;
    error.hidden=true;
    try {
      const res=await fetch(dialog?"/copias/explorar":"/copias/elegir",{method:"POST",body:data});
      if(res.redirected) return location.replace("/acceso");
      if(!res.ok) throw Error();
      const result=await res.json();
      if(!dialog) return select(result.ruta);
      const up=dialog.querySelector("[data-up]"), use=dialog.querySelector("[data-directory]");
      up.disabled=!folder;
      up.onclick=()=>choose(result.parent);
      use.hidden=kind!=="carpeta";
      use.disabled=!folder;
      use.onclick=()=>select(folder);
      dialog.querySelector("[data-cancel]").onclick=()=>dialog.close();
      dialog.querySelector("[data-location]").textContent=folder || "Unidades y carpetas locales";
      const list=dialog.querySelector("[data-options]");
      list.replaceChildren();
      for(const [name,path,file] of result.options) {
        const button=document.createElement("button");
        button.className="btn";
        button.textContent=(file?"Copia · ":"Carpeta · ")+name;
        button.onclick=()=>file?select(path):choose(path);
        list.append(button);
      }
      if(!list.childElementCount) list.textContent="No hay más carpetas ni archivos compatibles.";
      if(!dialog.open) dialog.showModal();
    } catch {
      dialog?.close();
      error.hidden=false;
      error.textContent="No se pudo abrir la ubicación. Revisá los permisos y volvé a elegir.";
    } finally { picker.disabled=false; }
  }
  picker.onclick=()=>choose();
}
