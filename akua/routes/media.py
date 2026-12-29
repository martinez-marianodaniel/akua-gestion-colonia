from __future__ import annotations

from flask import Blueprint, Response, abort, current_app

from akua.extensions import db_session
from akua.services.avatars import ensure_avatar
from akua.services.legajo import load_kid
from akua.services.photos import PhotoError, stored_portrait

bp = Blueprint("media", __name__)


@bp.get("/media/personas/<int:person_id>/<kind>")
def portrait(person_id: int, kind: str):
    if kind not in {"mini", "legajo"}:
        abort(404)
    kid = load_kid(db_session, person_id)
    if kid is None or not kid.has_photo:
        abort(404)
    data_dir = current_app.config["SETTINGS"].data_dir
    try:
        if kid.photo_kind == "ejemplo":
            path = ensure_avatar(data_dir, person_id, kind, kid.avatar_file)
        else:
            path = stored_portrait(data_dir, person_id, kind)
    except PhotoError:
        abort(404)
    except Exception:
        current_app.logger.error("No se pudo abrir la imagen del legajo")
        abort(404)
    payload = path.read_bytes()
    response = Response(payload, mimetype="image/png")
    response.headers["Cache-Control"] = "no-store"
    return response
