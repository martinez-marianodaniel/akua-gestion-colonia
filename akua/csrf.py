"""Token del formulario, guardado en la sesión local."""

from __future__ import annotations

import hashlib
import secrets
from pathlib import Path

from flask import Flask, abort, request, session, redirect, url_for


def install_csrf(app: Flask) -> None:
    app.secret_key = _secret(app.config["SETTINGS"].data_dir)
    # Aislar la cookie de otros perfiles y aplicaciones en localhost.
    app.config["SESSION_COOKIE_NAME"] = "akua_" + hashlib.sha256(app.secret_key).hexdigest()[:16]

    @app.before_request
    def _check_csrf():
        if request.method != "POST":
            return
        expected = session.get("_csrf") or ""
        sent = request.form.get("csrf") or ""
        if not expected or not sent or not sent.isascii() or not secrets.compare_digest(expected, sent):
            if request.endpoint == "access.login":
                return redirect(url_for("access.login", renovar=1), code=303)
            abort(400)

    @app.context_processor
    def _csrf() -> dict[str, str]:
        token = session.get("_csrf")
        if not token:
            token = secrets.token_urlsafe(32)
            session["_csrf"] = token
        return {"csrf_token": token}


def _secret(data_dir: Path) -> bytes:
    path = data_dir / "local.key"
    if path.is_file() and path.stat().st_size >= 32:
        return path.read_bytes()
    key = secrets.token_bytes(32)
    path.write_bytes(key)
    return key
