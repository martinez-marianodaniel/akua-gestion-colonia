// Ejecutar una sola vez. Solo crea un formulario nuevo e independiente de prueba.
// Dejar el borrador sin publicar hasta verificar destinatarios, permisos y consentimiento.
function crearFormularioPruebaAkua() {
  crearModelo_(true);
}

// Conservar el modelo institucional para una cuenta del club autorizada.
function crearFormularioAkua() {
  crearModelo_(false);
}

function crearModelo_(prueba) {
  const temporada = "2026–2027";
  const preguntas = [
    ["Código", []],
    ["Nombre", []],
    ["Apellido", []],
    ["DNI", []],
    ["Fecha de nacimiento", []],
    ["Domicilio", []],
    ["Nombre del tutor", []],
    ["Parentesco", ["Madre", "Padre", "Tía", "Tío", "Abuela", "Abuelo", "Tutora", "Tutor", "Tutor/a legal", "Otro responsable"]],
    ["Teléfono del tutor", []],
    ["Correo del tutor", []],
    ["DNI del tutor", []],
    ["Teléfono alternativo del tutor", []],
    ["Ocupación del tutor", []],
    ["Nombre del segundo responsable", []],
    ["Parentesco del segundo responsable", ["Madre", "Padre", "Tía", "Tío", "Abuela", "Abuelo", "Tutora", "Tutor", "Tutor/a legal", "Otro responsable"]],
    ["Teléfono del segundo responsable", []],
    ["Correo del segundo responsable", []],
    ["DNI del segundo responsable", []],
    ["Teléfono alternativo del segundo responsable", []],
    ["Ocupación del segundo responsable", []],
    ["Tiene cobertura", ["Sí", "No", "Sin informar"]],
    ["Obra social", []],
    ["Número de afiliado", []],
    ["Teléfono de cobertura", []],
    ["Domicilio de cobertura", []],
    ["Alergias", ["Sí", "No", "Sin informar"]],
    ["Detalle de alergias", []],
    ["Qué evitar", []],
    ["Medicación", ["Sí", "No", "Sin informar"]],
    ["Detalle de medicación", []],
    ["Tratamiento", ["Sí", "No", "Sin informar"]],
    ["Detalle de tratamiento", []],
    ["Problemas de coagulación", ["Sí", "No", "Sin informar"]],
    ["Vacunas completas", ["Sí", "No", "Sin informar"]],
    ["Vacunas faltantes", []],
    ["Notas sobre vacunas", []],
    ["Grupo sanguíneo", ["A", "B", "O", "AB"]],
    ["Factor RH", ["Positivo", "Negativo"]],
    ["Cirugías", []],
    ["Traumatismos", []],
    ["Fracturas", []],
    ["Antecedentes relevantes", []],
    ["Notas de antecedentes", []],
    ["Enfermedades y antecedentes · 1 de 2", ["Sí", "No", "No sé / Sin informar"], ["Sarampión", "Tos compulsiva", "Paperas", "Escarlatinas", "Escoliosis", "Varicela", "Bronquitis", "Hernias", "Diabetes", "Rubéola"]],
    ["Enfermedades y antecedentes · 2 de 2", ["Sí", "No", "No sé / Sin informar"], ["Otitis", "Meningitis", "Asma", "Reumatismo", "Problemas neurológicos", "Celiaquía", "Epilepsia", "Cardiopatía", "Sinusitis", "Hepatitis"]],
    ["Otras enfermedades", ["Sí", "No", "Sin informar"]],
    ["Notas sobre enfermedades", []],
    ["Observaciones", []]
  ];
  const tituloPrueba = "AKUA — Formulario de prueba — Sin datos reales de menores";
  const form = FormApp.create(prueba ? tituloPrueba : "AKUA · Colonia de verano " + temporada, false);
  form.setDescription((prueba ? "ENSAYO. Usá un chico ficticio y respuestas inventadas. " : "") + "Completá un formulario por participante. Usá el código de su invitación. Dejá sin informar lo que desconocés. La respuesta no reemplaza la firma ni certifica aptitud médica.");
  form.setCollectEmail(false);
  form.setLimitOneResponsePerUser(false);
  form.setPublishingSummary(false);
  form.setProgressBar(true);
  form.addSectionHeaderItem().setTitle("1 · Datos del hijo o hija")
    .setHelpText("Escribí los datos del chico o la chica que asistirá a la colonia. Los tuyos van en la página siguiente.");
  const secciones = {
    "Nombre del tutor":["2 · Datos familiares y de contacto","Primero completá tus datos. Podés indicar otro adulto a continuación."],
    "Tiene cobertura":["3 · Cobertura médica","Si tiene cobertura, completá los datos que tengas a mano."],
    "Alergias":["4 · Información médica","Agregá los detalles cuando correspondan. Si desconocés una respuesta, dejala sin informar."],
    "Enfermedades y antecedentes · 1 de 2":["5 · Enfermedades y antecedentes","Indicá si tuvo o tiene cada enfermedad. Podés dejar filas sin responder."]
  };
  let codigo;
  for (const [titulo, opciones, filas] of preguntas) {
    const pagina = secciones[titulo];
    if (pagina) form.addPageBreakItem().setTitle(pagina[0]).setHelpText(pagina[1]);
    if (titulo === "Nombre del segundo responsable") form.addSectionHeaderItem().setTitle("Otro responsable · opcional");
    if (filas) {
      form.addGridItem().setTitle(titulo).setRows(filas).setColumns(opciones).setRequired(false);
      continue;
    }
    const item = opciones.length ? form.addMultipleChoiceItem().setChoiceValues(opciones) :
      /Notas|Detalle|Observaciones|Antecedentes|Qué evitar/.test(titulo) ? form.addParagraphTextItem() : form.addTextItem();
    item.setTitle(titulo).setRequired(["Código","Nombre","Apellido"].includes(titulo));
    if (titulo === "Fecha de nacimiento") {
      item.setHelpText("Usá una fecha válida en formato DD/MM/AAAA.");
      item.setValidation(FormApp.createTextValidation()
        .requireTextMatchesPattern("^(0[1-9]|[12][0-9]|3[01])/(0[1-9]|1[0-2])/[0-9]{4}$")
        .setHelpText("Usá DD/MM/AAAA.").build());
    }
    if (titulo.startsWith("DNI")) {
      item.setValidation(FormApp.createTextValidation().requireTextMatchesPattern("^[0-9]{7,8}$")
        .setHelpText("Solo 7 u 8 dígitos, sin puntos.").build());
    }
    if (titulo.startsWith("Correo del")) {
      item.setValidation(FormApp.createTextValidation().requireTextIsEmail().build());
    }
    if (titulo === "Notas sobre enfermedades") item.setHelpText("Si marcaste Otras enfermedades, indicá cuáles. También podés ampliar cualquier respuesta de esta sección.");
    if (titulo === "Vacunas faltantes") item.setHelpText("Indicá cuáles faltan si marcaste No en Vacunas completas.");
    if (titulo === "Obra social") item.setHelpText("Si completás los datos de cobertura, marcá Sí en Tiene cobertura.");
    if (titulo.startsWith("Detalle de")) item.setHelpText("Completá este detalle solo si marcaste Sí.");
    if (titulo === "Código") {
      codigo = item;
      item.setHelpText("Código de identificación de AKUA. Este campo se completa automáticamente. No lo modifiques");
    }
    if (titulo === "Nombre del tutor") item.setHelpText("Nombre y apellido de la madre, padre o tutor.");
  }
  form.addPageBreakItem().setTitle("6 · Declaración y envío")
    .setHelpText("Leé la declaración antes de enviar. Completar el formulario no reemplaza la firma ni certifica aptitud médica.");
  form.addSectionHeaderItem().setTitle("Declaración de AKUA").setHelpText("DEJO CONSTANCIA QUE CONOZCO Y ACEPTO LAS ACTIVIDADES QUE REALIZA MI HIJO/A EN LAS INSTALACIONES DE AKUA. Y DEJO CONSTANCIA DE HABERLE REALIZADO LOS CONTROLES MEDICOS QUE LE PERMITEN REALIZAR DICHA ACTIVIDAD.");
  form.setConfirmationMessage("Gracias. La firma y la entrega del documento se realizan por separado en AKUA.");
  const hoja = SpreadsheetApp.create((prueba ? "Respuestas AKUA · PRUEBA · " : "Respuestas AKUA · ") + temporada);
  form.setDestination(FormApp.DestinationType.SPREADSHEET, hoja.getId());
  // Guardar una plantilla privada sin enviar ni publicar respuestas.
  const prellenado = form.createResponse().withItemResponse(codigo.createResponse("AKUA")).toPrefilledUrl();
  // No copiar otras preguntas ni parámetros accidentales al mensaje.
  const entrada = prellenado.match(/[?&](entry[.][0-9]+)=AKUA(?:&|$)/);
  if (!entrada) throw new Error("Generá el enlace precompletado desde el editor con AKUA en Código.");
  const enlace = prellenado.split("?")[0] + "?usp=pp_url&" + entrada[1] + "=AKUA";
  const config = hoja.insertSheet("Configuración AKUA");
  config.getRange("A1:B3").setValues([["Enlace para responder", enlace], ["ID de edición", form.getId()],
    ["Abrir el editor para revisar y publicar", form.getEditUrl()]]);
  config.setColumnWidth(1, 290);
  config.setColumnWidth(2, 520);
  hoja.setActiveSheet(config);
}
