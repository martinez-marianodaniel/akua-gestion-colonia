(() => {
  const lock = document.querySelector('form[action="/bloquear"]');
  const duration = 900000;
  let last = Date.now(), ping = last, closed = false;
  function check() {
    if (closed || Date.now() - last < duration) return;
    closed = true;
    document.body.hidden = true;
    lock.submit();
  }
  function active(e) {
    if (!e.isTrusted || closed) return;
    check();
    if (closed) return;
    last = Date.now();
    if (last - ping < 60000) return;
    ping = last;
    fetch("/actividad", {method:"POST", body:new FormData(lock)})
      .then(res => { if (res.status !== 204) location.replace("/acceso"); })
      .catch(() => { location.replace("/acceso"); });
  }
  for (const event of ["pointerdown","keydown","wheel"]) {
    document.addEventListener(event,active,{passive:true});
  }
  setInterval(check, 1000);
  document.addEventListener("visibilitychange",check);
  window.addEventListener("pageshow", e => { if (e.persisted) location.reload(); });

  // Los documentos protegidos usan la misma sesión que la ventana de escritorio.
  document.addEventListener("click", e => {
    const link = e.target.closest('a[target="_blank"]');
    if (!link || link.origin !== location.origin || !link.pathname.startsWith("/chicos/")) return;
    e.preventDefault();
    const modal = document.createElement("dialog");
    modal.className = "doc-view";
    const close = document.createElement("button");
    close.className = "btn";
    close.textContent = "Volver al legajo";
    close.onclick = () => modal.close();
    const frame = document.createElement("iframe");
    frame.title = "Documento del legajo";
    frame.src = link.href;
    modal.append(close,frame);
    modal.onclose = () => modal.remove();
    document.body.append(modal);
    modal.showModal();
  });
})();
