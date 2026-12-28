# AKUA · Gestión de colonia de verano

**1.0.4 · Versión A Final · Edición de portfolio para Windows**

AKUA reúne en un legajo la asistencia, los contactos familiares, los pagos, los recibos y la documentación de cada chico. Funciona en la PC de la colonia, incluso cuando no hay conexión a Internet.

En la planilla de una temporada, un chico puede aparecer con el apellido primero en diciembre, con una abreviatura en enero y sin turno en febrero. Otra dificultad son las anotaciones de pago repetidas. AKUA lee las hojas en conjunto, propone una interpretación y permite que la persona a cargo confirme lo que pudo verificar.

![Pantalla de revisión por grupos con datos ficticios](docs/capturas/importacion.png)

## Del Excel al legajo

1. **Importar.** Se reconocen los encabezados, grupos y períodos. Las pestañas ajenas quedan identificadas y las hojas dudosas se señalan. El libro original se conserva.
2. **Revisar.** La operadora puede comparar nombres, períodos, turnos y referencias familiares. Si dos hermanos comparten teléfono, se mantienen separados. Una coincidencia aproximada requiere una decisión.
3. **Confirmar.** Las propuestas compatibles admiten selección por grupo y exclusiones. Lo dudoso puede quedar pendiente. La reimportación aprovecha los vínculos ya confirmados cuando los datos siguen siendo compatibles.
4. **Trabajar con la cuenta.** La jornada completa es un turno. El contrato puede ser mensual o de temporada. Cada seña se descuenta del período que corresponde. Al unificar meses se conservan los movimientos.

### Pagos y recibos

El historial muestra importes, fechas y medios cuando se conocen. Permite emitir recibos PDF y anular un pago con motivo. Si se confirmó que diciembre está pago y solo se conoce la seña, se distingue el importe registrado del total todavía desconocido. Completar el monto posteriormente permite registrar únicamente la diferencia.

![Pago parcial e historial en tema oscuro](docs/capturas/pagos.png)

### Documentación y resguardo

- Fichas médicas, recepción de la ficha firmada y registro de documentos en papel o adjuntos digitales.
- Búsqueda por chico o tutor, filtros, datos de contacto y exportación de listados.
- Inicio con contraseña, bloqueo por inactividad y copias cifradas con verificación y restauración.
- Integración opcional con Google Forms. La lectura de respuestas requiere conexión y autorización propia. Los cambios se revisan antes de incorporarlos. Ver la [guía de formularios](formularios/GUIA-GOOGLE.md).

![Edición de la inscripción y del precio acordado](docs/capturas/inscripcion.png)

Las capturas provienen de ensayos locales de A Final con datos ficticios. La edición publicada arranca vacía. La aprobación de la versión por el desarrollador no implica su instalación en una institución.

## Arquitectura

| Componente | Responsabilidad |
|---|---|
| Flask, Waitress y Jinja2 | Aplicación local en la interfaz de red de la propia PC, rutas y vistas |
| HTML, CSS y JavaScript | Formularios, búsqueda, revisión de propuestas y temas claro y oscuro |
| SQLAlchemy y SQLite | Persistencia, transacciones y migraciones versionadas |
| openpyxl, ReportLab, Pillow y pypdf | Planillas, recibos, imágenes y documentación |
| PyWebView y Edge WebView2 | Ventana de escritorio opcional en Windows |

En `akua/routes` se reciben las solicitudes. Los servicios de `akua/services` validan y aplican decisiones. Los modelos y las migraciones están en `akua/models` y `akua/migrations`. La interfaz se guarda en `akua/templates` y `akua/static`. La interpretación del Excel es local y determinista. No envía el archivo a modelos remotos.

## Ejecutar en Windows 10 u 11

Usá Python 3.12 de 64 bits y PowerShell en la raíz del repositorio. La preparación inicial de dependencias necesita acceso a los paquetes.

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
$env:AKUA_PROFILE = "produccion"
$env:AKUA_DATA_DIR = "$env:LOCALAPPDATA\AKUA\GestionColoniaPortfolio"
$env:AKUA_PORT = "8765"
.\.venv\Scripts\python.exe -m akua --abrir
```

Abrí [AKUA local](http://127.0.0.1:8765/acceso) y creá una contraseña de al menos 12 caracteres. En una carpeta nueva se carga el catálogo de temporada. Usá únicamente información ficticia para evaluar el proyecto. Para detener el servidor presioná Ctrl+C en PowerShell. También podés usar `Iniciar AKUA.bat` con el entorno preparado. La opción `--ventana` en lugar de `--abrir` requiere WebView2.

## Probar la edición pública

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s comprobaciones -v
```

Los controles usan carpetas temporales y un Excel ficticio creado en memoria. Verifican el primer inicio, una hoja ajena, la reimportación y tres señas de igual valor para meses distintos. La batería de escritorio y los recursos de desarrollo se mantienen separados del portfolio.

## Privacidad y alcance

Las copias de seguridad externas se cifran. Para proteger la base activa y los adjuntos locales se necesitan controles de acceso y protección del dispositivo. El repositorio no distribuye bases, planillas originales, credenciales ni instaladores. La personalización para otras colonias queda pendiente.

## Autor y metodología

**Mariano Daniel Martínez** · [GitHub](https://github.com/martinez-marianodaniel)

Desarrollo asistido por IA con relevamiento de necesidades, implementación iterativa y validación funcional y visual. Publicación para presentación profesional. No se concede una licencia de reutilización por defecto.
