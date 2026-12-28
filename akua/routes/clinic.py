"""Ficha médica y documentos del legajo."""

from __future__ import annotations

from flask import Blueprint, Response, abort, current_app, redirect, render_template, request, url_for
from sqlalchemy import select
from sqlalchemy.orm import selectinload

from akua.extensions import db_session
from akua.models import Person, PersonGuardian
from akua.routes.kids import present_legajo
from akua.services.documents import (
    DocumentError,
    add_document,
    attach_copy,
    discard_file,
    list_documents,
    open_document,
    replace_document,
    withdraw_document,
)
from akua.services.health import confirm_reception, load_health_page, save_health
from akua.services.health_pdf import build_health_pdf
from akua.services.profile import is_demonstration
from akua.services.roster import current_filters

bp = Blueprint("clinic", __name__)


@bp.post("/chicos/<int:person_id>/ficha")
def save_health_form(person_id: int):
    _person_or_404(person_id)
    errors = save_health(db_session, person_id, request.form)
    if errors:
        db_session.rollback()
        return present_legajo(person_id, health_errors=errors, posted_health=request.form), 400
    db_session.commit()
    return redirect(_back(person_id, "ficha"))


@bp.post("/chicos/<int:person_id>/ficha/recepcion")
def confirm_health_reception(person_id: int):
    _person_or_404(person_id)
    message, path = confirm_reception(
        db_session,
        person_id,
        request.form,
        request.files.get("archivo"),
        current_app.config["SETTINGS"].data_dir,
    )
    if message and (path is None or "modo" in request.form):
        db_session.rollback()
        if path is not None:
            discard_file(path)
        return present_legajo(person_id, document_error=message), 400
    try:
        db_session.commit()
    except Exception:
        db_session.rollback()
        discard_file(path)
        raise
    if message:
        return present_legajo(person_id, document_error=message), 400
    aviso = "recepcion" if request.form.get("accion") == "confirmar" else "documento_sin_recepcion"
    return redirect(_back(person_id, aviso))


@bp.get("/chicos/<int:person_id>/ficha.pdf")
def health_pdf(person_id: int):
    person = _person_or_404(person_id)
    blank = request.args.get("blanco") == "1"
    season_id = (request.args.get("season_id") or "").strip()
    page = load_health_page(db_session, person_id, posted={"season_id": season_id} if season_id else None)
    form = None
    season = None
    if page.season_id is not None:
        from akua.models import HealthForm, Season

        season = db_session.get(Season, page.season_id)
        if not blank:
            form = db_session.scalar(
                select(HealthForm).where(
                    HealthForm.person_id == person_id,
                    HealthForm.season_id == page.season_id,
                )
            )
    try:
        payload = build_health_pdf(
            person,
            list(person.guardian_links),
            form,
            season,
            blank=blank,
            demo=is_demonstration(db_session),
        )
    except Exception:
        current_app.logger.error("No se pudo armar el PDF de la ficha")
        return render_template("kids/pdf_error.html", person_id=person_id, heading="ficha"), 500
    download = request.args.get("descarga") == "1"
    name = "ficha-en-blanco.pdf" if blank else "ficha-medica.pdf"
    disposition = "attachment" if download else "inline"
    response = Response(payload, mimetype="application/pdf")
    response.headers["Content-Disposition"] = f'{disposition}; filename="{name}"'
    response.headers["Cache-Control"] = "no-store"
    return response


@bp.post("/chicos/<int:person_id>/documentos")
def upload_document(person_id: int):
    _person_or_404(person_id)
    message, path, _row = add_document(
        db_session,
        current_app.config["SETTINGS"].data_dir,
        person_id,
        request.form,
        request.files.get("archivo"),
    )
    if message:
        db_session.rollback()
        discard_file(path)
        return present_legajo(person_id, document_error=message), 400
    try:
        db_session.commit()
    except Exception:
        db_session.rollback()
        discard_file(path)
        raise
    return redirect(_back(person_id, "documento"))


@bp.post("/chicos/<int:person_id>/documentos/<int:document_id>/copia")
def add_copy(person_id, document_id):
    _person_or_404(person_id)
    message, path = attach_copy(db_session, current_app.config["SETTINGS"].data_dir,
                                person_id, document_id, request.files.get("archivo"))
    if message:
        db_session.rollback()
        return present_legajo(person_id, document_error=message), 400
    try:
        db_session.commit()
    except Exception:
        db_session.rollback()
        discard_file(path)
        raise
    return redirect(_back(person_id, "documento"))


@bp.post("/chicos/<int:person_id>/documentos/<int:document_id>/reemplazar")
def replace_saved_document(person_id: int, document_id: int):
    _person_or_404(person_id)
    message, path = replace_document(
        db_session,
        current_app.config["SETTINGS"].data_dir,
        person_id,
        document_id,
        request.form,
        request.files.get("archivo"),
    )
    if message:
        db_session.rollback()
        discard_file(path)
        return present_legajo(person_id, document_error=message), 400
    try:
        db_session.commit()
    except Exception:
        db_session.rollback()
        discard_file(path)
        raise
    return redirect(_back(person_id, "documento_reemplazado"))


@bp.post("/chicos/<int:person_id>/documentos/<int:document_id>/retirar")
def withdraw_saved_document(person_id: int, document_id: int):
    _person_or_404(person_id)
    message = withdraw_document(db_session, person_id, document_id, request.form)
    if message:
        db_session.rollback()
        return present_legajo(person_id, document_error=message), 400
    db_session.commit()
    return redirect(_back(person_id, "documento_retirado"))


@bp.get("/chicos/<int:person_id>/documentos/<int:document_id>")
def show_document(person_id: int, document_id: int):
    _person_or_404(person_id)
    try:
        row, path = open_document(
            db_session,
            current_app.config["SETTINGS"].data_dir,
            person_id,
            document_id,
        )
        payload = path.read_bytes()
    except (DocumentError, OSError):
        abort(404)
    download = request.args.get("descarga") == "1"
    suffix = "pdf" if row.media_type == "application/pdf" else ("png" if row.media_type == "image/png" else "jpg")
    disposition = "attachment" if download else "inline"
    response = Response(payload, mimetype=row.media_type)
    response.headers["Content-Disposition"] = (
        f'{disposition}; filename="documento-{row.id}.{suffix}"'
    )
    response.headers["Cache-Control"] = "no-store"
    response.headers["X-Content-Type-Options"] = "nosniff"
    return response


def _back(person_id: int, aviso: str) -> str:
    filters = current_filters(db_session, request.form)
    anchor = "ficha" if aviso in {"ficha", "recepcion", "documento_sin_recepcion"} else "documentos"
    return url_for("kids.detail", person_id=person_id, aviso=aviso, **filters.query()) + f"#{anchor}"


def _person_or_404(person_id: int) -> Person:
    person = db_session.scalar(
        select(Person)
        .where(Person.id == person_id)
        .options(selectinload(Person.guardian_links).selectinload(PersonGuardian.guardian))
    )
    if person is None:
        abort(404)
    return person
