"""Arranque local: python -m akua"""

from __future__ import annotations

import os
import socket
import sys
import threading
import time
import webbrowser

from waitress import create_server, serve

from akua import __version__, create_app
from akua.config import assert_loopback, load_settings
from akua.extensions import get_engine
from akua.migrations import upgrade
from akua.services.seed import ensure_operating_catalog


def main(argv: list[str] | None = None) -> int:
    os.environ.pop("AKUA_TESTING", None)
    os.environ.setdefault("AKUA_PROFILE", "produccion")
    args = list(sys.argv[1:] if argv is None else argv)
    try:
        settings = load_settings()
        host = assert_loopback(settings.host)
    except RuntimeError as exc:
        _console(str(exc))
        return 1
    app = create_app()
    with app.app_context():
        upgrade(get_engine())
        from akua.extensions import db_session
        from akua.services.profile import installation_conflict

        conflict = installation_conflict(db_session)
        if conflict:
            _console(conflict)
            return 1
        ensure_operating_catalog()
        from akua.services.google_forms import settings as form_settings
        from akua.models import Season
        from sqlalchemy import select
        sid = db_session.scalar(select(Season.id).where(Season.is_current.is_(True)))
        if sid:
            form_settings(settings.data_dir,sid)
    if "--ventana" in args:
        return _window(app, host, 0)
    return _serve(app, host, settings.port, open_browser="--abrir" in args)


def _serve(app, host: str, port: int, open_browser: bool) -> int:
    if not _port_free(host, port):
        _console(_busy_port(port))
        return 1
    thread = threading.Thread(
        target=lambda: serve(app, host=host, port=port, threads=4, ident="akua"),
        name="akua-http",
        daemon=True,
    )
    thread.start()
    if not _wait(host, port):
        _console("El servidor no respondió.")
        return 1
    url = f"http://{host}:{port}/"
    _console(f"AKUA Gestión de Colonia {__version__}")
    _console(url)
    _console(f"Datos: {app.config['SETTINGS'].data_dir}")
    if open_browser:
        webbrowser.open(url)
    try:
        while thread.is_alive():
            thread.join(0.5)
    except KeyboardInterrupt:
        _console("Cerrado.")
    return 0


def _window(app, host: str, port: int) -> int:
    try:
        import webview
    except ImportError:
        _console("PyWebView no está instalado. Usá: python -m akua --abrir")
        return 1
    # Reservar el socket antes de abrir WebView2. El puerto 0 deja que Windows
    # asigne uno libre, incluso si se están revisando otras ediciones de AKUA.
    server = create_server(app, host=host, port=port, threads=4, ident="akua", asyncore_loop_timeout=0.25)
    thread = threading.Thread(target=server.run, name="akua-http", daemon=True)
    thread.start()
    try:
        webview.settings["ALLOW_DOWNLOADS"] = True
        webview.settings["OPEN_EXTERNAL_LINKS_IN_BROWSER"] = False
        app.extensions["desktop"] = webview.create_window(
            f"AKUA Gestión de Colonia · {__version__}",
            f"http://{host}:{server.effective_port}/",
            width=1366,
            height=768,
            min_size=(1024, 700),
        )
        webview.start(gui="edgechromium")
        return 0
    finally:
        server.close()
        server.task_dispatcher.shutdown(cancel_pending=False, timeout=10)
        thread.join(timeout=2)


def _busy_port(port: int) -> str:
    message = (
        f"El puerto {port} ya está en uso. "
        "Si es otra ventana de AKUA, cerrala desde esa ventana. "
        "No se cierra ningún otro programa."
    )
    if os.name != "nt":
        return message
    try:
        import subprocess

        owner = subprocess.check_output(
            [
                "powershell",
                "-NoProfile",
                "-Command",
                (
                    f"$c = Get-NetTCPConnection -LocalPort {port} -State Listen -ErrorAction SilentlyContinue | "
                    "Select-Object -First 1; "
                    "if ($c) { $p = Get-Process -Id $c.OwningProcess -ErrorAction SilentlyContinue; "
                    "Write-Output ($c.OwningProcess.ToString() + ' ' + $p.ProcessName) }"
                ),
            ],
            text=True,
            timeout=8,
        ).strip()
    except (OSError, subprocess.TimeoutExpired):
        return message
    if not owner:
        return message
    return message + f" En este momento escucha: {owner}."


def _port_free(host: str, port: int) -> bool:
    family = socket.AF_INET6 if host == "::1" else socket.AF_INET
    with socket.socket(family, socket.SOCK_STREAM) as sock:
        try:
            sock.bind((host, port))
        except OSError:
            return False
    return True


def _wait(host: str, port: int) -> bool:
    for _ in range(50):
        try:
            with socket.create_connection((host, port), timeout=0.2):
                return True
        except OSError:
            time.sleep(0.05)
    return False


def _console(text: str) -> None:
    if sys.stdout is None and os.name == "nt":
        import ctypes
        ctypes.windll.user32.MessageBoxW(None, text, "AKUA", 48)
        return
    try:
        print(text, flush=True)
    except UnicodeEncodeError:
        print(text.encode("ascii", "replace").decode("ascii"), flush=True)


if __name__ == "__main__":
    raise SystemExit(main())
