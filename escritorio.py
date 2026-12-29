"""Entrada del ejecutable Windows. Nunca hereda datos de demo ni flags de pruebas."""

import ctypes
import multiprocessing
import os
import sys
from pathlib import Path


def run(presentacion=False, *, carpeta_fuentes=None, ensayo=False):
    from akua.__main__ import main

    testing = presentacion or "--pruebas" in sys.argv
    for name in tuple(os.environ):
        if name.startswith("AKUA_"):
            del os.environ[name]
    os.environ.update(AKUA_PROFILE="pruebas" if testing else "produccion", AKUA_SEED="0")
    if presentacion:
        base = carpeta_fuentes or Path(sys.executable).resolve().parent
        os.environ.update(
            AKUA_PRESENTACION="ensayo" if ensayo else "1",
            AKUA_DATA_DIR=str(base / ("DatosEnsayo" if ensayo else "DatosPresentacion")),
        )
    if "--verificar" in sys.argv:
        import tempfile
        import webview
        from akua import create_app
        from akua.extensions import get_engine, dispose_engine
        from akua.migrations import upgrade
        from akua.services.seed import ensure_operating_catalog

        with tempfile.TemporaryDirectory() as tmp:
            os.environ["AKUA_DATA_DIR"] = tmp
            app = create_app()
            with app.app_context():
                upgrade(get_engine())
                ensure_operating_catalog()
            client = app.test_client()
            if client.get("/").location != "/acceso" or client.get("/acceso").status_code != 200:
                return 1
            if client.get("/static/marca-akua.png").status_code != 200:
                return 1
            dispose_engine()
        return 0
    # Bloqueo entre instancias del mismo escritorio durante migraciones y restauración.
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.CreateMutexW.restype = ctypes.c_void_p
    mutex = "Local\\AKUAGestionColonia" + ("Presentacion110" if presentacion else "")
    handle = kernel.CreateMutexW(None, False, mutex)
    if not handle or ctypes.get_last_error() == 183:
        ctypes.windll.user32.MessageBoxW(None, "Ya hay una ventana de AKUA abierta.", "AKUA", 48)
        return 1
    return main(["--ventana"])


def launch(presentacion=False, **options):
    multiprocessing.freeze_support()
    try:
        result = run(presentacion, **options)
    except Exception as exc:
        if "--verificar" not in sys.argv:
            ctypes.windll.user32.MessageBoxW(
                None,
                f"No se pudo iniciar AKUA ({type(exc).__name__}). Revisá WebView2 y la carpeta de datos.",
                "AKUA",
                16,
            )
        result = 1
    sys.exit(result)


if __name__ == "__main__":
    if getattr(sys, "frozen", False):
        launch()
    else:
        launch(presentacion=True, carpeta_fuentes=Path(__file__).resolve().parent)
