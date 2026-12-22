"""Solo se construyen rutas internas. La procedencia no decide qué datos se aplican."""

from flask import abort, request, url_for

from akua.extensions import db_session as db
from akua.models import Enrollment, ImportBatch, Person
from akua.services.roster import current_filters


def identifier(key):
    if key not in request.args:
        return None
    raw = request.args[key]
    if len(request.args.getlist(key)) != 1 or not (
        raw.isascii() and raw.isdigit() and len(raw) <= 18 and int(raw) > 0
    ):
        abort(404)
    return int(raw)


def form_origin():
    pid = identifier("desde")
    return (db.get(Person, pid) or abort(404)) if pid else None


def payment_origin():
    """Separar los filtros de la tabla financiera de los del listado o del Excel."""
    pid = identifier("chico")
    batch_id = identifier("lote")
    source = request.args.get("origen")
    previous = {k[7:]: v for k, v in request.args.items() if k.startswith("volver_")}
    if pid:
        if batch_id or source or not db.get(Person, pid):
            abort(404)
        enrollment = identifier("volver_inscripcion")
        if enrollment:
            account = db.get(Enrollment, enrollment)
            if not account or account.person_id != pid:
                abort(404)
        previous.pop("sel", None)
        params = current_filters(db, previous).query(inscripcion=enrollment)
        back = url_for("kids.detail", person_id=pid, _anchor="pagos", **params)
        args = {"chico": pid}
        title = "Volver al legajo"
    elif batch_id:
        if source not in ("analisis", "resultado") or not db.get(ImportBatch, batch_id):
            abort(404)
        args = {"lote": batch_id, "origen": source}
        params = {}
        if source == "analisis":
            view = previous.get("vista", "")
            if view not in ("", "nuevos", "sin_cambios", "actualizaciones", "revision"):
                abort(400)
            params = dict(vista=view, q=previous.get("q", "")[:500], pagina=identifier("volver_pagina") or 1)
            back = url_for("transfer.preview", batch_id=batch_id, **params)
            title = "Volver al análisis"
        else:
            back = url_for("transfer.result", batch_id=batch_id)
            title = "Volver al resultado"
    elif source or previous:
        abort(400)
    else:
        return {}, url_for("transfer.index"), "Volver a importar"
    args.update({"volver_" + key: value for key, value in params.items()})
    return args, back, title
