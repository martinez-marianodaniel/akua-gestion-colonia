(function () {
  var imageTypes = { "image/jpeg": true, "image/png": true, "image/webp": true };

  document.querySelectorAll("form:not([data-contact]):not([data-google])").forEach(function (form) {
    form.addEventListener("submit", function (event) {
      if (pagoInvalido(form)) {
        event.preventDefault();
        return;
      }
      if (form.dataset.sending === "1") {
        event.preventDefault();
        return;
      }
      form.dataset.sending = "1";
      window.setTimeout(function () {
        form.querySelectorAll("button[type=submit]").forEach(function (button) {
          button.disabled = true;
        });
      }, 0);
    });
  });

  document.querySelectorAll("form[data-vigilar]").forEach(function (form) {
    var mark = function () { form.dataset.dirty = "1"; };
    form.addEventListener("input", mark);
    form.addEventListener("change", mark);
    form.addEventListener("submit", function () { delete form.dataset.dirty; });
  });

  window.addEventListener("beforeunload", function (event) {
    if (!document.querySelector("form[data-dirty='1']")) return;
    event.preventDefault();
    event.returnValue = "";
  });

  document.addEventListener("click", function (event) {
    var link = event.target.closest("a");
    if (!link || !link.href || !document.querySelector("form[data-dirty='1']")) return;
    var next = new URL(link.href, window.location.href);
    var here = new URL(window.location.href);
    if (next.pathname === here.pathname && next.search === here.search) return;
    if (!window.confirm("Hay cambios sin guardar. ¿Querés salir igual?")) {
      event.preventDefault();
      return;
    }
    document.querySelectorAll("form[data-dirty]").forEach(function (form) {
      delete form.dataset.dirty;
    });
  });

  document.querySelectorAll("[data-drop]").forEach(bindPhoto);

  var modality = document.getElementById("modality");
  if (modality) {
    modality.addEventListener("change", syncModality);
    syncModality();
  }

  document.querySelectorAll("[data-ampliar]").forEach(function (button) {
    button.addEventListener("click", function () {
      var dialog = document.getElementById("foto-ampliada");
      if (!dialog) return;
      var image = dialog.querySelector("img");
      image.src = button.getAttribute("data-ampliar");
      image.alt = button.getAttribute("data-alt") || "Fotografía ampliada";
      dialog.showModal();
    });
  });
  var dialog = document.getElementById("foto-ampliada");
  if (dialog) {
    dialog.querySelector("[data-cerrar-foto]").addEventListener("click", function () {
      dialog.close();
    });
    dialog.addEventListener("click", function (event) {
      if (event.target === dialog) dialog.close();
    });
    dialog.addEventListener("close", function () {
      var image = dialog.querySelector("img");
      image.removeAttribute("src");
    });
  }

  if (!document.querySelector("nav.tabs") && location.hash) {
    const target = document.getElementById(location.hash.slice(1));
    if (target) target.scrollIntoView({ block: "start" });
  }

  function bindPhoto(zone) {
    var input = zone.querySelector("input[type=file]");
    var confirmBar = zone.querySelector(".photo-confirm");
    var cancel = zone.querySelector("[data-photo-cancel]");
    var label = zone.querySelector(".photo-pick-label");
    var form = zone.closest("form");
    var chosen = null;
    var ticket = 0;
    if (!input || !zone.querySelector(".photo-frame")) return;

    input.addEventListener("click", function () {
      input.value = "";
    });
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
      input.dispatchEvent(new Event("change", { bubbles: true }));
    });
    input.addEventListener("change", function () {
      if (!input.files || !input.files[0]) return;
      chosen = input.files[0];
      paint(zone, chosen, confirmBar, label, function () { return ++ticket; }());
    });
    if (cancel) {
      cancel.addEventListener("click", function () {
        ticket += 1;
        chosen = null;
        input.value = "";
        clearPreview(zone);
        clearClientError(zone);
        if (confirmBar) confirmBar.hidden = true;
        if (label) label.textContent = label.getAttribute("data-idle") || label.textContent;
        if (zone.dataset) delete zone.dataset.dirty;
        if (form) delete form.dataset.dirty;
      });
    }
    if (form) {
      form.addEventListener("submit", function () {
        if (!chosen || (input.files && input.files.length)) return;
        var transfer = new DataTransfer();
        transfer.items.add(chosen);
        input.files = transfer.files;
      });
    }

    function paint(currentZone, file, bar, pickLabel, token) {
      clearClientError(currentZone);
      clearPreview(currentZone);
      if (!imageTypes[file.type] && !/\.(jpe?g|png|webp)$/i.test(file.name || "")) {
        chosen = null;
        input.value = "";
        rejectPreview(currentZone, bar, pickLabel, "Ese archivo no es una imagen JPG, PNG o WEBP.");
        return;
      }
      createImageBitmap(file).then(function (bitmap) {
        if (token !== ticket) {
          bitmap.close();
          return;
        }
        var frame = currentZone.querySelector(".photo-frame");
        var canvas = document.createElement("canvas");
        canvas.className = "photo-preview";
        canvas.width = bitmap.width;
        canvas.height = bitmap.height;
        canvas.setAttribute("role", "img");
        canvas.setAttribute("aria-label", "Vista previa de la fotografía");
        canvas.getContext("2d").drawImage(bitmap, 0, 0);
        bitmap.close();
        frame.appendChild(canvas);
        if (bar) bar.hidden = false;
        if (pickLabel) pickLabel.textContent = "Reemplazar";
      }).catch(function () {
        if (token !== ticket) return;
        chosen = null;
        input.value = "";
        rejectPreview(currentZone, bar, pickLabel, "No se pudo leer esa imagen. Probá con otro JPG, PNG o WEBP.");
      });
    }
  }

  function clearPreview(zone) {
    var preview = zone.querySelector(".photo-preview");
    if (preview) preview.remove();
  }

  function rejectPreview(zone, bar, pickLabel, message) {
    clearPreview(zone);
    if (bar) bar.hidden = true;
    if (pickLabel) pickLabel.textContent = pickLabel.getAttribute("data-idle") || "Cargar foto";
    showClientError(zone, message);
  }

  function showClientError(zone, message) {
    var error = zone.querySelector(".photo-client-error");
    if (!error) return;
    error.textContent = message;
    error.hidden = false;
  }

  function clearClientError(zone) {
    var error = zone.querySelector(".photo-client-error");
    if (!error) return;
    error.textContent = "";
    error.hidden = true;
  }

  function syncModality() {
    var mode = modality.value;
    var period = document.getElementById("periodo-inscripcion");
    var fromWrap = document.getElementById("campo-desde");
    var toWrap = document.getElementById("campo-hasta");
    var fromLabel = document.getElementById("etiqueta-desde");
    var help = document.getElementById("ayuda-fechas");
    var ends = document.querySelector("[name=ends_on]");
    var ranged = mode === "semana" || mode === "quincena";
    var dated = mode === "dia" || ranged;
    if (period) period.hidden = mode === "" || mode === "temporada";
    if (fromWrap) fromWrap.hidden = !dated;
    if (toWrap) toWrap.hidden = !ranged;
    if (ends) ends.disabled = mode === "dia";
    if (fromLabel) fromLabel.textContent = mode === "dia" ? "Fecha" : "Desde";
    document.querySelectorAll("[data-fecha-obligatoria]").forEach(function (mark) {
      mark.hidden = !dated || (mark.id === "asterisco-hasta" && mode !== "semana" && mode !== "quincena");
    });
    var fromMark = document.getElementById("marca-desde");
    var toMark = document.getElementById("marca-hasta");
    if (fromMark) fromMark.hidden = true;
    if (toMark) toMark.hidden = true;
    if (!help) return;
    if (mode === "temporada") {
      help.hidden = false;
      help.textContent = "Se usan las fechas de la temporada. No hace falta cargar un rango aparte.";
    } else if (mode === "mes") {
      help.hidden = false;
      help.textContent = "Se usa el mes elegido.";
    } else if (ranged) {
      help.hidden = false;
      help.textContent = "Indicá el inicio y el fin. La fecha de fin no puede ser anterior.";
    } else {
      help.hidden = true;
      help.textContent = "";
    }
  }

  function configureTutor(block) {
    const linked = Boolean(block.querySelector("[name$='_guardian_id']").value);
    const existing = linked && block.dataset.hasPhone === "1";
    block.querySelector("[data-linked-info]").hidden = !linked;
    block.querySelector("[data-fill-phone]").hidden = !linked || existing;
    const check = block.querySelector("[name$='_confirm_phone']");
    check.disabled = !linked || existing;
    check.required = !check.disabled;
    for (const input of block.querySelectorAll("input:not([type=hidden],[type=checkbox])")) {
      const isPhone = input.hasAttribute("data-contact-phone");
      input.readOnly = isPhone ? existing : linked;
      const showAlternate = existing && input.hasAttribute("data-contact-alt");
      const extra = !showAlternate && !isPhone && !input.name.endsWith("_name") && !input.name.endsWith("_dni");
      input.disabled = linked && extra;
      input.closest("label").hidden = linked && extra;
    }
    checkPhones(block.querySelector("[data-contact-phone]"));
  }

  function checkPhones(first) {
    const second = first.form.elements.namedItem(first.name + "_2");
    const values = [first, second].filter(field => field && !field.disabled).map(field => field.value.trim());
    first.required = !first.readOnly && !values[1];
    const valid = values.some(value => {
      if (!/^\+?[\d\s()./–-]+(?:\s*(?:int\.?|ext\.?|x)\s*\d+)?$/i.test(value)) return false;
      const digits = value.split(/int\.?|ext\.?|x/i, 1)[0].replace(/\D/g, "");
      if (!value.startsWith("+") && !digits.startsWith("00")) return digits.length >= 6;
      const number = value.startsWith("+") ? digits : digits.slice(2);
      const minimum = number.startsWith("549") ? 13 : number.startsWith("54") ? 12 : 7;
      return number.length >= minimum && number.length <= 15;
    });
    first.setCustomValidity(!first.readOnly && values.some(Boolean) && !valid
      ? "Ingresá al menos un teléfono válido. Si usás un prefijo internacional, incluí el número completo." : "");
  }

  document.querySelectorAll("[data-contact-phone]").forEach(checkPhones);
  document.addEventListener("input", event => {
    const input = event.target;
    if (input.matches("[data-contact-phone]")) checkPhones(input);
    if (input.matches("[data-contact-alt]")) checkPhones(input.form.elements.namedItem(input.name.slice(0, -2)));
  });

  var tutorList = document.querySelector("[data-tutor-list]");
  if (tutorList) {
    tutorList.querySelectorAll("[data-tutor-block]").forEach(configureTutor);
    tutorList.addEventListener("click", event => {
      if (!event.target.closest("[data-clear-link]")) return;
      const block = event.target.closest("[data-tutor-block]");
      block.dataset.hasPhone = "0";
      for (const input of block.querySelectorAll("input")) {
        if (input.type === "checkbox") input.checked = false;
        else input.value = "";
        input.setCustomValidity("");
      }
      configureTutor(block);
      block.querySelector("[name$='_name']").focus();
    });
    var nextTutor = 2;
    tutorList.querySelectorAll("[name]").forEach(function (field) {
      var match = field.name.match(/^tutor_(\d+)_/);
      if (match) nextTutor = Math.max(nextTutor, Number(match[1]) + 1);
    });
    var addTutor = document.querySelector("[data-agregar-tutor]");
    if (addTutor) {
      addTutor.addEventListener("click", function () {
        var blocks = tutorList.querySelectorAll("[data-tutor-block]");
        var copy = blocks[blocks.length - 1].cloneNode(true);
        var prefix = "tutor_" + nextTutor + "_";
        nextTutor += 1;
        copy.querySelectorAll("[name]").forEach(function (field) {
          field.name = field.name.replace(/^tutor_(?:\d+_)?/, prefix);
          if (field.type === "checkbox") field.checked = false;
          else field.value = "";
          field.readOnly = false;
        });
        copy.querySelectorAll(".field-error").forEach(function (error) { error.remove(); });
        var remove = copy.querySelector("[data-quitar-tutor]");
        if (remove) remove.hidden = false;
        copy.dataset.hasPhone = "0";
        tutorList.appendChild(copy);
        configureTutor(copy);
      });
    }
    tutorList.addEventListener("click", function (event) {
      var button = event.target.closest("[data-quitar-tutor]");
      if (!button) return;
      var block = button.closest("[data-tutor-block]");
      var first = tutorList.querySelector("[data-tutor-block]");
      if (!block || block === first) return;
      block.remove();
    });
    var searchButton = document.querySelector("[data-buscar-tutor-btn]");
    if (searchButton) {
      searchButton.addEventListener("click", function () {
        var input = document.querySelector("[data-buscar-tutor]");
        var box = document.querySelector("[data-tutor-resultados]");
        if (!box) return;
        var query = input ? input.value.trim() : "";
        fetch("/tutores/buscar?q=" + encodeURIComponent(query), { headers: { Accept: "text/html" } })
          .then(function (response) {
            if (response.redirected) location.assign("/acceso");
            if (!response.ok || response.redirected) throw new Error();
            return response.text();
          })
          .then(function (html) { box.innerHTML = html; })
          .catch(function () { box.textContent = "No se pudo buscar. Probá de nuevo."; });
      });
    }
    document.addEventListener("click", function (event) {
      var choice = event.target.closest("[data-usar-tutor]");
      if (!choice || !tutorList) return;
      var block = emptyTutorBlock() || appendTutorBlock();
      if (!block) return;
      var idField = block.querySelector("[name$='guardian_id']");
      var nameField = block.querySelector("[name$='name']");
      var dniField = block.querySelector("[name$='dni']");
      if (idField) idField.value = choice.getAttribute("data-id") || "";
      if (nameField) {
        nameField.value = choice.getAttribute("data-name") || "";
        nameField.readOnly = true;
      }
      if (dniField) dniField.value = choice.getAttribute("data-dni") || "";
      const phone = block.querySelector("[data-contact-phone]");
      phone.value = (choice.dataset.phone || "").trim();
      const alternate = block.querySelector("[data-contact-alt]");
      alternate.value = choice.dataset.phoneAlt || "";
      block.dataset.hasPhone = phone.value || alternate.value.trim() ? "1" : "0";
      configureTutor(block);
      block.querySelector("select").focus();
      idField.dispatchEvent(new Event("change", {bubbles:true}));
    });
  }

  function emptyTutorBlock() {
    var blocks = tutorList.querySelectorAll("[data-tutor-block]");
    for (var index = 0; index < blocks.length; index += 1) {
      var idField = blocks[index].querySelector("[name$='guardian_id']");
      var nameField = blocks[index].querySelector("[name$='name']");
      var emptyId = !idField || !idField.value;
      var emptyName = !nameField || !nameField.value.trim();
      if (emptyId && emptyName && !Array.from(blocks[index].querySelectorAll("input:not([type=checkbox]),select")).some(field => field.value.trim())) return blocks[index];
    }
    return null;
  }

  var pago = document.querySelector("form[data-pago]");
  if (pago) {
    var concept = pago.querySelector("[name=concept]");
    var detail = pago.querySelector("[data-concepto-otro]");
    var syncConcept = function () {
      if (!detail) return;
      detail.hidden = !concept || concept.value !== "otro";
    };
    if (concept) concept.addEventListener("change", syncConcept);
    syncConcept();
    // Solo anticipa el saldo de la cuenta elegida. El servidor vuelve a validarlo.
    const projection = pago.querySelector("[data-after-payment]");
    if (projection) {
      const amount = pago.elements.amount;
      const balance = Number(pago.dataset.saldo);
      function previewBalance() {
        const value = leerImporte(amount.value);
        const valid = Number.isSafeInteger(balance) && Number.isSafeInteger(value) && value > 0;
        projection.hidden = !valid;
        projection.classList.toggle("excess", valid && value > balance);
        if (!valid) {
          projection.textContent = "";
        } else if (value > balance) {
          projection.textContent = "Supera el saldo pendiente.";
        } else {
          const left = balance - value;
          const pesos = Math.floor(left / 100).toLocaleString("es-AR");
          projection.textContent = "Saldo después del cobro · $ " + pesos + "," + String(left % 100).padStart(2, "0");
        }
      }
      amount.addEventListener("input", previewBalance);
      previewBalance();
    }
    var fill = pago.querySelector("[data-completar-saldo]");
    if (fill) {
      fill.addEventListener("click", function () {
        var cents = parseInt(fill.getAttribute("data-completar-saldo"), 10);
        var input = pago.querySelector("[name=amount]");
        if (!input || !isFinite(cents) || cents <= 0) return;
        var pesos = Math.floor(cents / 100);
        var centavos = cents % 100;
        var miles = String(pesos).replace(/\B(?=(\d{3})+(?!\d))/g, ".");
        input.value = miles + "," + String(centavos).padStart(2, "0");
        input.dispatchEvent(new Event("input", {bubbles:true}));
        input.focus();
      });
    }
  }

  function pagoInvalido(form) {
    if (!form.hasAttribute("data-pago")) return false;
    var box = form.querySelector("[data-pago-error]");
    var amountInput = form.querySelector("[name=amount]");
    var amount = amountInput ? amountInput.value.trim() : "";
    var parsed = leerImporte(amount);
    var message = "";
    if (!amount) message = "Indicá el importe recibido.";
    else if (parsed === null) message = "Usá un importe como 1.500,50. El punto es de miles y la coma, de centavos.";
    else if (parsed <= 0) message = "El importe tiene que ser mayor que cero.";
    else if (form.hasAttribute("data-saldo")) {
      var max = parseInt(form.getAttribute("data-saldo"), 10);
      if (isFinite(max) && max < 0) message = "Lo abonado ya supera el importe acordado.";
      else if (isFinite(max) && parsed > max) message = "Supera el saldo pendiente.";
    }
    var method = form.querySelector("[name=method]");
    if (!message && (!method || !method.value || method.selectedOptions[0].disabled)) message = "Elegí el medio de pago.";
    var conceptField = form.querySelector("[name=concept]");
    var conceptValue = conceptField ? conceptField.value : "";
    if (!message && !conceptValue) message = "Elegí el concepto.";
    var detailField = form.querySelector("[name=concept_detail]");
    if (!message && conceptValue === "otro" && (!detailField || !detailField.value.trim())) message = "Describí el otro concepto.";
    var paidOn = form.querySelector("[name=paid_on]");
    if (!message && (!paidOn || !paidOn.value)) message = "Indicá la fecha del pago.";
    if (box) {
      box.hidden = !message;
      box.textContent = message;
    }
    return !!message;
  }

  function leerImporte(raw) {
    var text = raw.replace(/\$/g, "").replace(/\s/g, "");
    if (!text || /[^0-9.,]/.test(text) || (text.match(/,/g) || []).length > 1) return null;
    var lastComma = text.lastIndexOf(",");
    var lastDot = text.lastIndexOf(".");
    if (lastComma >= 0 && lastDot >= 0) {
      if (lastComma < lastDot) return null;
      var parts = text.split(",");
      var pesos = milesValidos(parts[0]) ? parts[0].replace(/\./g, "") : null;
      if (pesos === null || !/^\d{1,2}$/.test(parts[1])) return null;
      return parseInt(pesos, 10) * 100 + parseInt(parts[1].padEnd(2, "0"), 10);
    }
    if (lastComma >= 0) {
      var cut = text.split(",");
      if (!/^\d+$/.test(cut[0]) || cut[1].length === 3 || !/^\d{1,2}$/.test(cut[1])) return null;
      return parseInt(cut[0], 10) * 100 + parseInt(cut[1].padEnd(2, "0"), 10);
    }
    if (lastDot >= 0) {
      if (!milesValidos(text)) return null;
      return parseInt(text.replace(/\./g, ""), 10) * 100;
    }
    if (!/^\d+$/.test(text)) return null;
    return parseInt(text, 10) * 100;
  }

  function milesValidos(text) {
    var parts = text.split(".");
    if (parts.length < 2 || !/^\d{1,3}$/.test(parts[0])) return false;
    for (var index = 1; index < parts.length; index += 1) {
      if (!/^\d{3}$/.test(parts[index])) return false;
    }
    return true;
  }

  var voidDialog = document.getElementById("anular-pago");
  if (voidDialog) {
    var voidForm = voidDialog.querySelector("form");
    document.querySelectorAll("[data-anular]").forEach(function (button) {
      button.addEventListener("click", function () {
        voidForm.action = button.getAttribute("data-action");
        voidDialog.querySelector("[data-dlg-importe]").textContent = button.getAttribute("data-importe") || "";
        voidDialog.querySelector("[data-dlg-concepto]").textContent = button.getAttribute("data-concepto") || "";
        voidDialog.querySelector("[data-dlg-recibo]").textContent = button.getAttribute("data-recibo") || "Sin recibo";
        voidDialog.querySelector("[data-dlg-despues]").textContent = button.getAttribute("data-despues") || "";
        var reason = voidForm.querySelector("[name=void_reason]");
        var error = voidDialog.querySelector("[data-dlg-error]");
        if (button.hasAttribute("data-abierta")) {
          reason.value = button.getAttribute("data-motivo") || "";
          error.textContent = button.getAttribute("data-error") || "";
          error.hidden = !error.textContent;
        } else {
          reason.value = "";
          error.hidden = true;
        }
        if (typeof voidDialog.showModal === "function") voidDialog.showModal();
      });
    });
    var closeVoid = voidDialog.querySelector("[data-cerrar-anular]");
    if (closeVoid) closeVoid.addEventListener("click", function () { voidDialog.close(); });
    var pendingVoid = document.querySelector("[data-anular][data-abierta]");
    if (pendingVoid) pendingVoid.click();
  }

  document.querySelectorAll("[data-reveal]").forEach(function (box) {
    var target = document.getElementById(box.getAttribute("data-target") || "");
    var expected = box.getAttribute("data-reveal");
    if (!target || !expected) return;
    var syncReveal = function () {
      var chosen = box.querySelector("input:checked");
      target.hidden = !chosen || chosen.value !== expected;
    };
    box.addEventListener("change", syncReveal);
    syncReveal();
  });

  document.querySelectorAll("[data-archivo]").forEach(function (group) {
    var nuevo = document.getElementById("archivo-nuevo");
    var existente = document.getElementById("archivo-existente");
    var syncArchivo = function () {
      var mode = group.querySelector("input[name=modo]:checked")?.value || "papel";
      var old = mode === "existente";
      nuevo.hidden = old;
      existente.hidden = !old;
      var file=nuevo.querySelector("input[type=file]");
      file.disabled=old;
      file.required=mode==="digital";
      nuevo.querySelector("[data-file-hint]").textContent=mode==="papel" ? "En papel la copia es opcional." : "La copia es obligatoria.";
      var form=group.closest("form");
      var doc=existente.querySelector("select");
      if(doc) { doc.disabled=!old; doc.required=old; }
      form.querySelector("[value=guardar]").hidden=old;
      form.querySelector("[value=confirmar]").disabled=old && !doc;
    };
    group.addEventListener("change", syncArchivo);
    syncArchivo();
  });

  document.querySelectorAll("[data-recepcion]").forEach(function (select) {
    var box = document.getElementById("campo-recepcion");
    var input = box ? box.querySelector("input") : null;
    if (!box || !input) return;
    var syncReception = function () {
      var received = select.value === "recibida";
      box.hidden = !received;
      input.required = received;
      input.disabled = !received;
    };
    select.addEventListener("change", syncReception);
    syncReception();
  });

  document.querySelectorAll("textarea[data-crece]").forEach(function (area) {
    var fit = function () {
      area.style.height = "auto";
      area.style.height = Math.min(area.scrollHeight, 140) + "px";
    };
    area.addEventListener("input", fit);
    fit();
  });

  const docForm = document.querySelector("[data-new-document]");
  if (docForm) {
    const fields = docForm.elements;
    function syncDocument() {
      const medical = fields.kind.value === "ficha_firmada";
      const paper = fields.medium.value === "papel";
      docForm.querySelector("[data-medical-route]").hidden = !medical;
      docForm.querySelectorAll("[data-general]").forEach(node => {
        node.hidden = medical;
        node.querySelector("input,textarea,select,button").disabled = medical;
      });
      docForm.querySelector("[data-doc-drop]").hidden = medical || paper;
      fields.archivo.disabled = medical || paper;
      fields.archivo.required = !fields.archivo.disabled;
      fields.received_on.required = !medical && (fields.medium.value !== "digital" ||
          fields.signature.value !== "sin_informar" || fields.signer.value.trim() !== "");
      docForm.querySelector("[data-date-required]").textContent = fields.received_on.required ? "*" : "(opcional)";
    }
    docForm.addEventListener("input",syncDocument);
    docForm.addEventListener("change",syncDocument);
    syncDocument();
  }

  document.querySelectorAll("[data-doc-drop]").forEach(function (zone) {
    var input = zone.querySelector("input[type=file]");
    var name = zone.querySelector("[data-doc-name]");
    var meta = zone.querySelector("[data-doc-meta]");
    var error = zone.querySelector("[data-doc-error]");
    var discard = zone.querySelector("[data-doc-discard]");
    var pick = zone.querySelector("[data-doc-pick]");
    if (!input || !name) return;
    var allowed = { pdf: true, jpg: true, jpeg: true, png: true };
    var showFile = function () {
      var file = input.files && input.files[0];
      if (!file) {
        name.textContent = "Ningún archivo elegido";
        if (meta) { meta.textContent = ""; meta.hidden = true; }
        if (discard) discard.hidden = true;
        if (pick) pick.textContent = "Elegir archivo";
        return;
      }
      var parts = file.name.split(".");
      var ext = parts.length > 1 ? parts.pop().toLowerCase() : "";
      if (!allowed[ext]) {
        input.value = "";
        if (error) {
          error.textContent = "Elegí un PDF, JPG o PNG.";
          error.hidden = false;
        }
        showFile();
        return;
      }
      if (file.size > 8 * 1024 * 1024) {
        input.value = "";
        if (error) {
          error.textContent = "El archivo supera los 8 MB.";
          error.hidden = false;
        }
        showFile();
        return;
      }
      if (error) { error.textContent = ""; error.hidden = true; }
      name.textContent = file.name;
      if (meta) {
        meta.textContent = ext.toUpperCase() + " · " + fileSize(file.size);
        meta.hidden = false;
      }
      if (discard) discard.hidden = false;
      if (pick) pick.textContent = "Cambiar archivo";
    };
    input.addEventListener("change", showFile);
    if (discard) {
      discard.addEventListener("click", function () {
        input.value = "";
        if (error) { error.textContent = ""; error.hidden = true; }
        showFile();
      });
    }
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
      showFile();
    });
  });

  function fileSize(bytes) {
    if (bytes < 1024) return bytes + " B";
    if (bytes < 1024 * 1024) return Math.round(bytes / 1024) + " KB";
    return (bytes / (1024 * 1024)).toFixed(1).replace(".", ",") + " MB";
  }

  var nameBook = document.getElementById("nombres-ilustracion");
  if (nameBook) {
    var lists = JSON.parse(nameBook.textContent || "{}");
    var choice = document.querySelector("[data-ilustracion-elegir]");
    var firstName = document.querySelector("input[name=first_name]");
    var paintFace = function () {
      var picked = choice ? choice.value : "";
      if (!picked) {
        const tokens = (firstName?.value || "").trim().toLowerCase()
          .normalize("NFD").replace(/[\u0300-\u036f]/g, "").split(/\s+/);
        const boy = lists.chico.includes(tokens[0]) && !tokens.some(t => lists.chica.includes(t));
        const girl = lists.chica.includes(tokens[0]) && !tokens.some(t => lists.chico.includes(t));
        picked = boy ? "chico" : girl ? "chica" : "neutro";
      }
      document.querySelectorAll("[data-ilustracion]").forEach(function (image) {
        var src = image.getAttribute("src") || "";
        var query = "";
        var mark = src.indexOf("?");
        if (mark >= 0) {
          query = src.slice(mark);
          src = src.slice(0, mark);
        }
        var slash = src.lastIndexOf("/");
        if (slash >= 0) image.src = src.slice(0, slash + 1) + picked + ".png" + query;
      });
    };
    if (choice) choice.addEventListener("change", paintFace);
    if (firstName) firstName.addEventListener("input", paintFace);
  }

  function appendTutorBlock() {
    var button = document.querySelector("[data-agregar-tutor]");
    if (!button) return null;
    button.click();
    var blocks = tutorList.querySelectorAll("[data-tutor-block]");
    return blocks[blocks.length - 1];
  }
})();
