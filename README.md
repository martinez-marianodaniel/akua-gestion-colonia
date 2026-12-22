# AKUA · Gestión de Colonia

Aplicación local para digitalizar y organizar procesos administrativos de una colonia de verano. El proyecto nace de una necesidad real: sustituir tareas dispersas en planillas por un sistema de gestión centralizado, con validaciones y trazabilidad.

**Versión de referencia:** 1.0.4 · edición de portfolio sin datos. Candidata para revisión en Windows; no implica despliegue ni aprobación por parte de la institución.

## Funcionalidades

- Gestión de participantes, tutores, inscripciones y períodos.
- Importación de Excel con análisis previo, detección de conflictos y confirmación de registros. La planilla original no se modifica.
- Gestión de pagos asociados a inscripciones y generación de recibos PDF.
- Fichas médicas, documentación y fotografías, con almacenamiento local.
- Búsqueda, filtros y exportación de listados.
- Integración opcional con Google Forms y recepción de respuestas para revisión manual; requiere configuración y autorización propias.
- Acceso mediante contraseña, bloqueo por inactividad y copias de seguridad cifradas.

## Tecnologías y arquitectura

Python · Flask · SQLAlchemy · SQLite · Jinja2 · HTML · CSS · JavaScript · openpyxl · ReportLab · PyWebView (Windows).

```text
akua/
  migrations/    Migraciones de la base de datos
  models/        Modelos de persistencia
  routes/        Rutas y controladores Flask
  services/      Lógica de negocio e integraciones
  templates/     Interfaz Jinja2
  static/        Estilos, scripts y recursos gráficos
formularios/     Modelo opcional de Google Forms
herramientas/    Generador del modelo de formulario
escritorio.py    Entrada de escritorio para Windows
```

## Ejecución local

Requisitos: Windows 10/11, Python 3.12 (el proyecto declara Python 3.11 o superior), y conexión para instalar dependencias. Para la ventana de escritorio se requiere Microsoft Edge WebView2.

Desde PowerShell, en la carpeta del repositorio:

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
$env:AKUA_PROFILE = "produccion"
$env:AKUA_DATA_DIR = "$env:LOCALAPPDATA\AKUA\GestionColoniaPortfolio"
.\.venv\Scripts\python.exe -m akua --abrir
```

También podés ejecutar `Iniciar AKUA.bat` después de instalar las dependencias. La aplicación escucha únicamente en `127.0.0.1:8765`. Para abrir la ventana PyWebView con la misma carpeta de datos, reemplazá `--abrir` por `--ventana`.

En el primer inicio de una carpeta nueva se crea la estructura SQLite y el catálogo inicial de la temporada (grupos y períodos). No se crean participantes, tutores, inscripciones, pagos ni fichas médicas. Registrá una contraseña de al menos 12 caracteres para comenzar. En arranques posteriores se conservan los datos guardados fuera del repositorio.

## Privacidad y alcance

Esta edición no contiene planillas, registros reales ni ficticios de participantes, bases de datos, fotografías de menores, credenciales ni archivos de pruebas. No se incluye un ejecutable precompilado. El núcleo funciona de forma local; Google Forms requiere una cuenta autorizada y configuración independiente. Consultá [la guía de formularios](formularios/GUIA-GOOGLE.md) para esa integración.

La base activa y los adjuntos no están cifrados por la aplicación; las copias de seguridad externas sí incorporan cifrado. Para datos sensibles se requiere protección del dispositivo, control de acceso y autorización institucional. No se debe utilizar esta edición con datos reales sin validar el entorno y los procedimientos correspondientes.

## Autor y metodología

**Mariano Daniel Martínez** · [GitHub](https://github.com/martinez-marianodaniel)

Proyecto de desarrollo asistido por IA: relevamiento de necesidades, definición de requisitos, implementación iterativa, revisión funcional y ajustes de interfaz. Publicación del código para presentación de portfolio; no se concede una licencia de reutilización por defecto.
