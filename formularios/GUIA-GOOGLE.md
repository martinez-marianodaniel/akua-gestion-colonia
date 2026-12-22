# AKUA 1.0.4 · Probar el formulario familiar

**Para mostrar el programa a la colonia podés omitir esta guía.** La contraseña, la importación de Excel, la ficha manual, los PDF y la recepción del papel funcionan sin conectar Google. La presentación arranca en una carpeta independiente. Para aprovechar tu autorización de 1.0.3 volvés a **Pruebas** en la misma PC y con el mismo usuario de Windows.

## 1. Elegí qué querés probar

| Objetivo | Pasos |
|---|---|
| Seguir usando el formulario anterior | Conservá el enlace y el ID actuales. En Pruebas abrí Formularios y pulsá **Buscar respuestas nuevas**. |
| Probar las seis páginas y las cuadrículas | Creá un formulario de prueba independiente y cambiá solo B1 y B2 en AKUA, como se explica abajo. |
| Probar la revisión sin Internet | Importá un CSV de ensayo desde **Configuración de temporada, conexión y alternativa CSV**. |
| Configurar la instalación del club | Esperá a que la colonia apruebe la entrega, cree su contraseña e importe su Excel. Usá la cuenta institucional y el perfil oficial. |

Antes de actualizar, creá y verificá una copia y guardá aparte la carpeta de datos cerrada siguiendo **LEEME-PRIMERO.txt**. Abrí **Preparar y probar.bat** desde las fuentes nuevas. Confirmá **Pruebas · v1.0.4** y entrá con tu contraseña habitual. En una base que ya tiene clave, si aparece **Creá tu contraseña**, cerrá y revisá el perfil y la ruta antes de continuar.

## 2. Crear otro modelo de prueba sin alterar el anterior

1. En el formulario anterior, consultá las respuestas pendientes. Guardá en privado su enlace para responder y el ID de edición para poder volver. Conservá el formulario y su hoja. No hace falta cambiar el proyecto de Google Cloud ni el cliente OAuth si siguen habilitados y tenés acceso.
2. Creá un proyecto separado en [Apps Script](https://script.google.com/home) con tu cuenta de ensayo. Copiá el contenido completo de **formularios/CrearFormulario.gs**. Guardá y ejecutá una vez **crearFormularioPruebaAkua**. Revisá los permisos. No requiere implementar una aplicación web. Cada ejecución crea archivos nuevos. Si hay un error, revisá Drive antes de repetir.
3. En Drive, buscá la hoja recién creada **Respuestas AKUA · PRUEBA · 2026–2027**. Si ya existía otra con ese nombre, comprobá la fecha de creación. Abrí la pestaña privada **Configuración AKUA**.

| Celda | Para qué sirve |
|---|---|
| B1 | Pegá el enlace completo en **Enlace para responder**. Incluye la entrada de Código con el marcador AKUA. |
| B2 | Pegá el **ID de edición** en AKUA. Es distinto del identificador público del enlace. |
| B3 | Abre el editor. Solo sirve para revisar y publicar manualmente cuando corresponda. |

4. Desde B3, verificá las seis secciones, el segundo responsable opcional, las dos cuadrículas de diez filas y la declaración. El modelo se crea sin publicar y sin resumen público. Limitá el acceso al ensayo, mantené privada la hoja y publicá manualmente solo para las cuentas autorizadas de prueba.
5. En **Pruebas → Formularios → Configuración de temporada, conexión y alternativa CSV** pegá B1 y B2 de la misma hoja. Con la cuenta conectada, marcá que verificaste ambos valores y usá **Verificar y cambiar formulario**. Esperá la confirmación. AKUA consulta el modelo nuevo antes de reemplazar la configuración local. No pulses **Revocar** ni **Desconectar** para cambiar de modelo. Si el permiso está vigente y la cuenta tiene acceso, se reutiliza.
6. Si el enlace precompletado falla, generá otro desde el editor del formulario nuevo. Completá solamente **Código** con `AKUA`. Usá el enlace largo con la entrada de ese formulario. Nunca copies la entrada del formulario anterior. Comprobá que el código aparezca en la pregunta correcta.

Si la cuenta figura desconectada, pulsá **Guardar enlace** y, si querés lectura directa, autorizá el cliente de escritorio. Sin conexión a la API también podés enviar el enlace y revisar un CSV. Para volver al modelo anterior, repetí el cambio con su par original de valores. La consulta usa un formulario activo por temporada. Una invitación que ya mandaste sigue apuntando al formulario de ese mensaje. Revisá posibles respuestas tardías allí y recuperalas por CSV o volviendo temporalmente a ese modelo. El historial conserva las revisiones y los identificadores de origen que aportó la API.

## 3. Ensayar una respuesta de punta a punta

1. En **Pruebas**, elegí un legajo ficticio con tutor. Si no existe, creá uno con un DNI inventado disponible. Ingresá tus propios medios de contacto solo en tu equipo. Trabajá con datos de salud inventados.
2. En **Ficha médica**, comprobá el destinatario y elegí WhatsApp, Gmail o copiar. Revisá el borrador y enviátelo únicamente a vos. **Registrar envío** requiere tu confirmación. Si usás un enlace anterior sin prellenado, el mensaje indica el código que hay que escribir. Google permite editarlo, por eso tenés que comprobar la identidad igualmente.
3. Desde el celular, verificá que el primer bloque pida los datos del chico y el segundo los del adulto. Agregá un segundo responsable ficticio. En las grillas marcá un Sí, un No, un No sé y dejá una fila vacía. Revisá que puedas leer todas las opciones y enviá la respuesta.
4. Desde la ficha elegí **Buscar respuestas** o **Buscar respuestas nuevas**. Comprobá el resultado del legajo y abrí **Revisar respuesta recibida**. En la bandeja, los totales corresponden a toda la temporada. Un problema de asociación requiere verificar la identidad antes de incorporar datos.
5. **Completar datos faltantes** marca solo campos compatibles. Verificá los datos sensibles, los DNI y los conflictos individualmente. Las diferencias de escritura son opcionales. Ante otro adulto, seleccioná con quién comparar o elegí **Otro responsable** y actualizá la comparación. Para vincular un adulto ya registrado, usá **Gestionar tutores** y volvé a la respuesta. Revisá el alcance cuando haya hermanos. Podés dejar pendiente al adulto e incorporar los demás campos.
6. Revisá los totales y confirmá. **Conservar todo** registra la revisión sin modificar el legajo. Una respuesta sin información nunca debe transformarse en un No. Verificá historial y saldos. Si cambió la edad, revisá el grupo sugerido. La recepción de la firma se confirma por separado.
7. Repetí la búsqueda. Una lectura idéntica debe figurar sin cambios. Hacé otro envío ficticio por el segundo canal y, si el modelo permite editar respuestas, modificá una anterior. Verificá qué quedó pendiente. Un envío independiente de contenido idéntico puede compartir la revisión y conservar su referencia de origen.

## 4. Alternativa CSV y recuperación del acceso

**Sin red.** Usá un CSV ya descargado desde la pestaña de respuestas de la hoja, con encabezados originales, UTF-8 y comas. Elegí **Respuestas sin conexión → Revisar respuestas**. Máximo 6 MB y 5.000 filas. Una fila inválida impide importar el lote. El lector admite preguntas anteriores y encabezados de cuadrícula como `Enfermedades y antecedentes · 2 de 2 [Asma]`. El CSV no incluye los identificadores internos de la API. Una carga repetida con el mismo contenido se reconoce por sus datos. En Pruebas, **ejemplos/ensayo-sintetico-ficha.csv** usa el DNI ficticio 99000123. Comprobá antes que corresponda al legajo inventado del ejemplo.

**Autorización vencida.** Para una aplicación OAuth externa en estado de prueba, Google limita normalmente a siete días la vigencia del permiso de renovación con estos alcances. Primero comprobá Internet, el ID y el acceso de la cuenta al modelo. Si necesitás volver a autorizar, conservá el cliente de escritorio y el enlace. **Desconectar** quita el permiso guardado en esta PC. Volvé a elegir el JSON privado y pulsá **Autorizar en Google**. **Revocar en Google** retira el permiso en la cuenta. Reservalo para cuando quieras hacerlo. Una restauración o un cambio de usuario de Windows puede requerir autorización nueva.

## 5. Configuración institucional, solo después de la aprobación

- En una instalación nueva el club crea su propia contraseña e importa su planilla. Configurá la ficha después. No copies credenciales, archivos de autorización ni carpetas de tus pruebas.
- Acordá cuenta administradora, destinatarios, consentimiento, datos solicitados, permisos y conservación con el club. Ejecutá **crearFormularioAkua** con la cuenta institucional. Revisá el borrador y su hoja privada. Verificá que el resumen público siga desactivado. La publicación y los permisos de respuesta son decisiones del club.
- Para lectura directa, usá un proyecto del club en [Google Cloud](https://console.cloud.google.com/) con [Google Forms API](https://console.cloud.google.com/apis/library/forms.googleapis.com) habilitada. Configurá el consentimiento y el público apropiado para la organización. Revisá los requisitos de verificación antes del uso estable. Para un ensayo externo agregá la cuenta a usuarios de prueba.
- Creá un cliente OAuth de **Aplicación de escritorio**. Usá únicamente los permisos de lectura `https://www.googleapis.com/auth/forms.body.readonly` y `https://www.googleapis.com/auth/forms.responses.readonly`. Guardá el JSON fuera del código. Desde la cuenta de Windows de la operadora, cargá B1 y B2, marcá la aprobación y autorizá la lectura. AKUA protege la autorización con DPAPI. Probá con una respuesta ficticia antes de habilitar datos reales.

[Permisos y publicación](https://support.google.com/docs/answer/2839588?hl=es) · [Vigencia de la autorización](https://developers.google.com/identity/protocols/oauth2#expiration) · [OAuth de escritorio](https://developers.google.com/identity/protocols/oauth2/native-app) · [Estructura de formularios](https://developers.google.com/workspace/forms/api/reference/rest/v1/forms) · [Respuestas de Google](https://developers.google.com/workspace/forms/api/reference/rest/v1/forms.responses)
