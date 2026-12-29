# AKUA · Gestión de Colonia

**1.1.0 para Windows** · [Descargas y guía de uso](https://github.com/martinez-marianodaniel/akua-gestion-colonia/releases/tag/v1.1.0)

AKUA reúne las inscripciones, la cuenta de cada temporada, los contactos y la documentación de una colonia de verano. Está pensado para una operadora que atiende a las familias desde una PC. Las capturas muestran la aplicación de escritorio con datos ficticios.

![Listado de chicos y vista rápida con dos teléfonos en tema claro](docs/capturas/chicos.png)

## Trabajo diario

- Importá una planilla de Excel, revisá las hojas y confirmá los registros aprobados. Podés volver a analizar una planilla actualizada y resolver casos individuales sin editar el archivo original.
- Buscá un chico por nombre o DNI. En el legajo podés gestionar responsables, turnos, períodos, importes acordados y documentación.
- Cada tutor conserva hasta dos teléfonos. Los botones de WhatsApp identifican cada número válido y agrupan formatos equivalentes. Correo abre un borrador de Gmail. La operadora revisa el destino y decide si envía el mensaje.
- Registrá señas y cobros, consultá movimientos y saldos, emití recibos PDF y anulá con motivo. Las opciones de débito y crédito registran el medio informado. El cobro se procesa fuera de AKUA.
- Completá fichas médicas localmente, imprimí formularios y registrá la recepción de documentos. Google Forms es opcional y requiere configuración.
- Creá y verificá copias cifradas en otra unidad. Guardá la clave de respaldo por separado. Antes de restaurar, verificá el archivo y hacé una copia del estado actual.

![Cuenta de la temporada, pagos y saldos por mes en tema oscuro](docs/capturas/pagos.png)

## Del Excel a los legajos

Una misma persona puede aparecer en varias hojas. La revisión muestra cuántos legajos y períodos propone importar, las coincidencias y las dudas de identidad. Antes de confirmar, la operadora puede revisar las señas por mes y dejar pendientes los datos que falta comprobar.

![Revisión de tres hojas y veinticuatro inscripciones ficticias](docs/capturas/importacion.png)

## Instalación en Windows

Usá Windows 10 u 11 de 64 bits compatible con Microsoft Edge WebView2 Runtime. Cerrá AKUA antes de actualizar y hacé una copia verificada.

1. Para presentar, extraé **AKUA-Portable.zip** en una carpeta con permiso de escritura. Abrí **AKUA-Presentacion.exe** junto a su carpeta `_internal`. Usá información ficticia. Conservá el ZIP sin abrir para obtener otra copia limpia.
2. Para instalar, ejecutá **AKUA-Instalador.exe** y seguí el asistente. Abrí **AKUA Colonia** desde el escritorio o el menú Inicio.
3. Comprobá el perfil indicado en la pantalla. En una carpeta nueva, creá una contraseña de al menos 12 caracteres. Elegí importar Excel o registrar el primer chico manualmente.

Presentación guarda los datos junto al ejecutable en `DatosPresentacion`. La instalación usa `%LOCALAPPDATA%\AKUA\GestionColoniaOficial`, fuera de la carpeta del programa. Desinstalar conserva los datos. Cerrá la ventana y esperá a que termine el proceso antes de mover una copia.

## Arquitectura

Aplicación de escritorio para un puesto de trabajo. PyWebView y WebView2 muestran HTML, CSS y JavaScript locales. Waitress reserva un puerto libre en la interfaz de loopback. Flask y Jinja procesan las vistas. SQLAlchemy administra SQLite con migraciones hasta v019. Los importes se guardan en centavos.

Openpyxl lee Excel. ReportLab y pypdf intervienen en los documentos PDF. Pillow procesa imágenes y phonenumbers valida los contactos. El núcleo funciona sin conexión. WhatsApp, Gmail y los servicios opcionales de Google requieren conectividad y cuenta externa.

El portable y el instalador incluyen el entorno de Python. Las descargas se distribuyen en GitHub Releases con sus sumas SHA-256. Para comprobar un archivo en PowerShell, ejecutá `Get-FileHash .\AKUA-Instalador.exe -Algorithm SHA256` y compará el resultado con el correspondiente en `SHA256SUMS.txt`.

## Ejecutar la edición pública desde las fuentes

Con Python 3.12 de 64 bits, abrí PowerShell en la raíz de este repositorio.

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m unittest discover -s comprobaciones -v
& ".\Iniciar AKUA.bat"
```

El lanzador de evaluación abre el navegador en el puerto local 8765 y reserva una carpeta independiente en `%LOCALAPPDATA%\AKUA\GestionColoniaPortfolio`. Creá una contraseña, usá datos ficticios y presioná Ctrl+C en la consola para cerrar el servidor. Las comprobaciones públicas crean un Excel temporal en memoria y verifican el primer ingreso, la reimportación y las señas mensuales.

## Alcance y privacidad

El repositorio conserva la edición de portfolio, separada de las herramientas internas de desarrollo, empaquetado y ensayo. La distribución de escritorio se compiló con PyInstaller e Inno Setup. Las copias externas están cifradas. Protegé el acceso a Windows y a la unidad que contiene la base activa y los adjuntos.

**Mariano Daniel Martínez** · [GitHub](https://github.com/martinez-marianodaniel)

Desarrollo asistido por IA con relevamiento de necesidades, implementación iterativa y validación funcional y visual. Publicación para presentación profesional.
