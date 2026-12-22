"""AKUA Gestión de Colonia."""

from __future__ import annotations

from flask import Flask

from akua.config import load_settings
from akua.context import install_context
from akua.csrf import install_csrf
from akua.extensions import db_session, init_engine
from akua.http import install_http

__version__ = "1.0.4"


def create_app() -> Flask:
    settings = load_settings()
    app = Flask(__name__, static_folder="static", template_folder="templates")
    app.config["SETTINGS"] = settings
    app.config["MAX_CONTENT_LENGTH"] = 12 * 1024 * 1024
    app.config["SEND_FILE_MAX_AGE_DEFAULT"] = 0
    app.config["TEMPLATES_AUTO_RELOAD"] = True
    app.debug = False
    # Flask registra la traza antes de llamar al manejador 500. El manejador
    # registra solo el tipo de error, sin consultas, nombres ni respuestas.
    app.log_exception = lambda _exc_info: None
    app.testing = settings.testing
    app.config["PROPAGATE_EXCEPTIONS"] = settings.testing

    init_engine(settings.database_url)
    import akua.models  # noqa: F401  (registra los mapeos)

    from akua.routes.clinic import bp as clinic_bp
    from akua.routes.kids import bp as kids_bp
    from akua.routes.media import bp as media_bp
    from akua.routes.payments import bp as payments_bp
    from akua.routes.records import bp as records_bp
    from akua.routes.transfer import bp as transfer_bp

    from akua.routes.responses import bp as responses_bp
    app.register_blueprint(responses_bp)
    app.register_blueprint(kids_bp)
    app.register_blueprint(media_bp)
    app.register_blueprint(payments_bp)
    app.register_blueprint(records_bp)
    app.register_blueprint(clinic_bp)
    app.register_blueprint(transfer_bp)
    @app.get("/favicon.ico", endpoint="app_icon")
    def favicon():
        return app.send_static_file("favicon.svg")

    install_http(app)
    from akua.routes.access import install_access
    install_access(app)
    install_context(app)
    install_csrf(app)

    @app.before_request
    def _keep_profile():
        from flask import request

        from akua.services.profile import installation_conflict

        if request.endpoint in {"static", "app_icon"}:
            return None
        message = installation_conflict(db_session)
        if message:
            return message, 409
        return None

    @app.teardown_appcontext
    def _close_session(_exc: BaseException | None) -> None:
        db_session.remove()

    return app
