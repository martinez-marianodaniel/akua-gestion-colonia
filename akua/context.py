from __future__ import annotations

from flask import Flask, request
import os
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError

from akua.extensions import db_session
from akua.models import Season
from akua.services.labels import AVISOS
from akua.services.profile import current_profile


def install_context(app: Flask) -> None:
    @app.context_processor
    def _inject() -> dict[str, object]:
        from akua import __version__

        season_label = "Temporada"
        environment_label = "Demostración"
        demo_mode = False
        try:
            season = db_session.scalar(select(Season).where(Season.is_current.is_(True)))
            if season is not None:
                season_label = season.name
            profile = current_profile(db_session)
            environment_label = {
                "demostracion": "Demostración",
                "pruebas": {"1": "Presentación", "ensayo": "Ensayo"}.get(
                    os.getenv("AKUA_PRESENTACION"), "Pruebas"
                ),
                "produccion": "Producción",
            }.get(profile, "Demostración")
            demo_mode = profile == "demostracion"
        except SQLAlchemyError:
            db_session.rollback()
        code = (request.args.get("aviso") or "").strip()
        from akua.services.faces import illustration_file, name_lists

        return {
            "app_version": __version__,
            "season_label": season_label,
            "demo_mode": demo_mode,
            "environment_label": environment_label,
            "aviso": AVISOS.get(code, ""),
            "ilustracion": illustration_file,
            "nombres_ilustracion": name_lists(),
        }
