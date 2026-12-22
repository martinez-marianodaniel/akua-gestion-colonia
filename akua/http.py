"""Cabezales locales y páginas de error sin volcar datos."""

from __future__ import annotations

from ipaddress import ip_address

from flask import Flask, current_app, render_template, request


def install_http(app: Flask) -> None:
    @app.before_request
    def _host():
        if _host_allowed() and _local_origin():
            return None
        return (
            render_template(
                "errors/400.html",
                message="Esta aplicación solo responde en esta computadora.",
            ),
            400,
        )

    @app.after_request
    def _headers(response):
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; img-src 'self'; style-src 'self'; "
            "script-src 'self'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'"
        )
        if response.mimetype in {"application/pdf", "image/jpeg", "image/png"} and not request.path.startswith("/static/"):
            response.headers["X-Frame-Options"] = "SAMEORIGIN"
            response.headers["Content-Security-Policy"] = "default-src 'none'; frame-ancestors 'self'"
        if request.path.startswith("/static/"):
            response.headers["Cache-Control"] = "no-cache"
        else:
            response.headers["Cache-Control"] = "no-store"
        return response

    @app.errorhandler(400)
    def _rejected(_error):
        return (
            render_template(
                "errors/400.html",
                message="No pudimos confirmar el formulario. Volvé a abrirlo e intentá de nuevo.",
            ),
            400,
        )

    @app.errorhandler(413)
    def _too_large(_error):
        return (
            render_template(
                "errors/400.html",
                message="El archivo supera el tamaño máximo admitido.",
            ),
            413,
        )

    @app.errorhandler(404)
    def _missing(_error):
        path = request.path
        if path.startswith("/media/"):
            message = "No encontramos esa imagen."
        elif path.startswith("/chicos/"):
            message = "No encontramos ese legajo."
        else:
            message = "Esa página no existe."
        return render_template("errors/404.html", message=message), 404

    @app.errorhandler(500)
    def _failed(error):
        original = getattr(error, "original_exception", None) or error
        current_app.logger.error("Error interno (%s)", type(original).__name__)
        return render_template("errors/500.html"), 500


def _local_origin() -> bool:
    try:
        return ip_address(request.remote_addr or "").is_loopback
    except ValueError:
        return False


def _host_allowed() -> bool:
    settings = current_app.config["SETTINGS"]
    allowed = {"127.0.0.1", "localhost"}
    if settings.host == "::1":
        allowed.add("::1")
    return _hostname(request.host) in allowed


def _hostname(value: str) -> str:
    text = (value or "").strip().lower()
    if text.startswith("["):
        end = text.find("]")
        return text[1:end] if end > 1 else ""
    if text.count(":") == 1:
        return text.split(":", 1)[0]
    return text
