from __future__ import annotations

from datetime import date
from sqlalchemy import select, text
from akua.models import AgeGroup, Guardian, Person, PersonGuardian
from akua.services import invitations
from akua.services.inscriptions import suggest_group
from akua.services.responses import digest
from flask import Blueprint, abort, jsonify, redirect, render_template, request, url_for

from akua.extensions import db_session
from akua.services.labels import METHOD_OPTIONS
from akua.services.legajo import load_kid
from akua.services.payments import blank_payment_form, chosen_enrollment_id
from akua.services.roster import build_roster, current_filters, focus_enrollments, hint_for_person

bp = Blueprint("kids", __name__)

_FILTER_KEYS = ("q", "grupo", "periodo", "turno", "estado", "situacion", "ficha", "buscar")


@bp.get("/")
def index():
    if any(key in request.args and request.args.get(key) == "" for key in _FILTER_KEYS):
        filters = current_filters(db_session, request.args)
        return redirect(url_for("kids.index", **filters.query()))
    roster = build_roster(db_session, request.args)
    if roster.redirect_to is not None:
        return redirect(url_for("kids.index", **roster.filters.query()))
    return render_template("kids/list.html", roster=roster, filters=roster.filters)


@bp.get("/chicos/<int:person_id>")
def detail(person_id: int):
    return present_legajo(person_id)


def present_legajo(
    person_id: int,
    *,
    cuenta_id: int | None = None,
    payment_form: dict | None = None,
    payment_errors: dict | None = None,
    void_form: dict | None = None,
    health_errors: dict | None = None,
    posted_health=None,
    document_error: str = "",
    photo_error: str = "",
    season_error: str = "",
):
    from akua.routes.responses import family
    from akua.services.documents import list_documents
    from akua.services.health import load_health_page

    kid = load_kid(db_session, person_id)
    if kid is None:
        abort(404)
    source = request.form if request.method == "POST" and request.form else request.args
    filters = current_filters(db_session, source)
    chosen = chosen_enrollment_id(
        kid, cuenta_id if cuenta_id is not None else request.args.get("inscripcion")
    )
    if cuenta_id is None and not request.args.get("inscripcion"):
        # El legajo puede incluir cuentas activas de otra temporada.
        ids = {e.id for e in db_session.get(Person, person_id).enrollments
               if e.status == "activa" and e.season.is_current}
        chosen = next((e.id for e in kid.enrollments if e.id in ids), chosen)
    if payment_form is None:
        payment_form = blank_payment_form(chosen)
    health = load_health_page(
        db_session,
        person_id,
        posted=posted_health,
        errors=health_errors,
    )
    documents = list_documents(db_session, person_id)
    health.editing = bool(health_errors or posted_health is not None or request.args.get("editar") == "1")
    from akua.services.import_finance import review_items, FIELDS, STATES
    from akua.services.intake import GROUP_LABELS, PERIOD_LABELS

    from akua.services.season_accounts import summary
    from akua.services.format import format_ars
    items = review_items(db_session, person_id, include_unconfirmed=True)
    ledger = summary(db_session, kid, chosen, items)
    pending = [i for i in items if i["status"] != "revisado" and
               (not ledger or not i["account"] or i["account"].season_id == ledger["id"])]
    previous = {"volver_" + key: val for key, val in filters.query(inscripcion=chosen).items()}
    return render_template(
        "kids/detail.html",
        group_warnings=list(group_alerts(person_id)),
        today=date.today().isoformat(),
        review_url=url_for("transfer.finance", chico=person_id, **previous) if pending else None,
        season_error=season_error, ledger=ledger, ars=format_ars,
        imported_money=pending, finance_fields=FIELDS, finance_states=STATES,
        finance_groups=GROUP_LABELS, finance_periods=PERIOD_LABELS,
        finance_return=previous,
        family=family(person_id, health.season_id) if health.ready else None,
        initial_tab=(
            "pagos"
            if payment_errors or void_form or season_error
            else "ficha"
            if health.editing or request.endpoint == "clinic.confirm_health_reception"
            else "documentos"
            if document_error
            else "datos"
        ),
        kid=kid,
        filters=filters,
        cuenta_id=chosen,
        methods=METHOD_OPTIONS,
        payment_form=payment_form,
        payment_errors=payment_errors or {},
        void_form=void_form,
        health=health,
        documents=documents,
        document_error=document_error,
        photo_error=photo_error,
    )


@bp.get("/chicos/<int:person_id>/panel")
def panel(person_id: int):
    kid = load_kid(db_session, person_id)
    if kid is None:
        abort(404)
    filters = current_filters(db_session, request.args)
    focus_enrollments(kid, filters)
    kid.match_hint = hint_for_person(db_session, person_id, filters.q)
    return render_template("kids/_panel.html", kid=kid, filters=filters)


@bp.post("/chicos/<int:person_id>/tutores/<int:guardian_id>/contactar")
def contact(person_id, guardian_id):
    guardian = db_session.scalar(
        select(Guardian).join(PersonGuardian).where(
            PersonGuardian.person_id == person_id, Guardian.id == guardian_id
        )
    )
    if not guardian:
        return jsonify(error="El tutor ya no está vinculado. Actualizá la vista."), 404
    try:
        link = invitations.direct_url(guardian, request.form.get("campo"), request.form.get("destino"))
    except ValueError as exc:
        return jsonify(error=str(exc)), 409
    if not invitations.open_external(link):
        return jsonify(error="No se pudo abrir el navegador externo. Probá de nuevo."), 503
    return jsonify(opened=True)


def group_alerts(person_id):
    person = db_session.get(Person, person_id)
    if not person or not person.birth_date:
        return
    groups = list(db_session.scalars(select(AgeGroup)))
    for enrollment in person.enrollments:
        if enrollment.status != "activa" or not enrollment.season.is_current:
            continue
        on = enrollment.season.starts_on
        born = person.birth_date
        age = on.year - born.year - ((on.month, on.day) < (born.month, born.day))
        suggested = suggest_group(born, on, groups)
        if suggested and suggested[0] == str(enrollment.group_id):
            continue
        stamp = digest(
            [person_id, born, on, enrollment.id, enrollment.group_id, enrollment.season_id, suggested]
        )
        if not db_session.scalar(
            text("SELECT id FROM group_ack WHERE enrollment_id=:i AND fingerprint=:f"),
            dict(i=enrollment.id, f=stamp),
        ):
            yield dict(
                id=enrollment.id,
                stamp=stamp,
                age=age,
                current=enrollment.group.label,
                suggested=suggested[1] if suggested else "fuera de los rangos definidos",
                period=enrollment.period.label if enrollment.period else "Temporada",
            )


@bp.post("/chicos/<int:person_id>/mantener-grupo")
def keep_group(person_id):
    item = next((x for x in group_alerts(person_id) if x["stamp"] == request.form.get("sello")), None)
    if not item:
        abort(409)
    db_session.execute(text("INSERT INTO group_ack(enrollment_id,fingerprint) VALUES(:id,:stamp)"), item)
    db_session.commit()
    filters = current_filters(db_session, request.form)
    return redirect(url_for("kids.detail", person_id=person_id, _anchor="ficha", **filters.query()))
