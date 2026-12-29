"""Altas, edición, fotos e inscripciones."""

from __future__ import annotations

from datetime import date, datetime, timezone

from flask import Blueprint, abort, current_app, redirect, render_template, request, url_for
from sqlalchemy import select
from sqlalchemy.orm import selectinload

from akua.extensions import db_session
from akua.models import Enrollment, Guardian, Person, PersonGuardian
from akua.services.cleaning import (
    blank_tutor_block,
    collect_tutors,
    posted_tutor_blocks,
    primary_phone_error,
    validate_enrollment,
    validate_person,
    validate_tutor,
)
from akua.services.duplicates import find_dni_owner, find_guardian_by_dni, find_guardians, find_people
from akua.services.format import format_dni
from akua.services.inscriptions import (
    blank_enrollment_values,
    confirmed_paid_cents,
    create_enrollment,
    date_inconsistency,
    enrollment_values,
    load_catalog,
    overlap_messages,
    posted_enrollment_values,
    suggest_group,
    update_enrollment,
)
from akua.services.labels import KINSHIP_OPTIONS, MODALITY_OPTIONS, SHIFT_OPTIONS
from akua.services.legajo import load_kid
from akua.services.people import (
    create_person,
    person_form_values,
    posted_person_values,
    set_record_status,
    update_person,
)
from akua.services.photos import PhotoError, prepare_portrait, remove_portrait, restore_portrait, swap_portrait
from akua.services.roster import current_filters
from akua.services.tutors import add_link, complete_missing_phone, linked_ids, search_unlinked, unlink, update_link
from akua.text_norm import compact_alnum

bp = Blueprint("records", __name__)


@bp.get("/chicos/nuevo")
def new_kid():
    return _render_person(None, posted_person_values(request.args), {}, [], [])


@bp.get("/tutores/buscar")
def search_tutors():
    query = (request.args.get("q") or "").strip()
    folded = compact_alnum(query)
    digits = "".join(ch for ch in query if ch.isdigit())
    if len(folded) < 2 and len(digits) < 7:
        return render_template("kids/_tutor_search.html", adults=[], short=True)
    rows = db_session.scalars(select(Guardian).order_by(Guardian.full_name, Guardian.id)).all()
    adults = []
    for guardian in rows:
        name_hit = folded and folded in compact_alnum(guardian.full_name)
        dni_hit = digits and digits in "".join(ch for ch in (guardian.dni or "") if ch.isdigit())
        if name_hit or dni_hit:
            adults.append(guardian)
    return render_template("kids/_tutor_search.html", adults=adults[:8], short=False)


@bp.post("/chicos/nuevo")
def create_kid():
    values = posted_person_values(request.form)
    blocks_view = posted_tutor_blocks(request.form)
    cleaned, errors = validate_person(request.form, require_dni=True)
    tutors, tutor_errors = collect_tutors(request.form)
    errors.update(tutor_errors)
    _claim_tutor_dni(tutors)
    if not tutors and not tutor_errors:
        errors["tutor_phone"] = "Agregá un tutor con teléfono o vinculá uno existente."
    if tutors and not any(t["is_primary"] for t in tutors):
        tutors[0]["is_primary"] = True
    # Resolver vínculos y teléfonos antes de escribir cualquier dato compartido.
    linked = set()
    for tutor in tutors:
        if "guardian_id" not in tutor or tutor["guardian_id"] is None:
            continue
        gid, prefix = tutor["guardian_id"], tutor["prefix"]
        adult = db_session.get(Guardian, gid)
        if adult is None or gid in linked:
            errors[prefix + "guardian_id"] = "Elegí un tutor existente sin repetirlo."
            continue
        linked.add(gid)
        block = next(b for b in blocks_view if b["prefix"] == prefix)
        block.update({prefix + "guardian_id": str(gid), prefix + "name": adult.full_name,
                      prefix + "dni": adult.dni or "",
                      "has_phone": bool((adult.phone_1 or "").strip() or (adult.phone_2 or "").strip())})
        if block["has_phone"]:
            block[prefix + "phone"] = adult.phone_1 or ""
            block[prefix + "phone_2"] = adult.phone_2 or ""
        else:
            number, problem = _link_phone(prefix)
            if problem:
                errors[prefix + "phone"] = problem
            else:
                tutor["complete_phone"] = number
    duplicates: list[dict] = []
    tutor_matches: list[dict] = []
    if not errors and cleaned.get("dni") and find_dni_owner(db_session, cleaned["dni"]):
        errors["dni"] = "Ya hay un legajo con ese DNI."
    if not errors:
        tutor_matches = _tutor_dni_matches(tutors)
    if tutor_matches:
        return _render_person(None, values, errors, duplicates, tutor_matches, tutor_blocks=blocks_view), 400
    if not errors:
        phones = []
        for tutor in tutors:
            if tutor.get("guardian_id"):
                continue
            phones.extend([tutor.get("phone_1"), tutor.get("phone_2")])
        duplicates = find_people(db_session, cleaned, extra_phones=phones)
        for tutor in tutors:
            if tutor.get("guardian_id"):
                continue
            tutor_matches.extend(
                find_guardians(
                    db_session,
                    tutor["full_name"],
                    [tutor.get("phone_1"), tutor.get("phone_2")],
                )
            )
        confirmed = request.form.get("confirmar_duplicado") == "1" or request.form.get("despues") == "inscribir_ok"
        if (duplicates or tutor_matches) and not confirmed:
            return _render_person(
                None, values, errors, duplicates, tutor_matches, tutor_blocks=blocks_view
            )
    prepared = _optional_photo(errors)
    if errors:
        return _render_person(None, values, errors, duplicates, tutor_matches, tutor_blocks=blocks_view), 400
    person = create_person(db_session, cleaned)
    for tutor in tutors:
        _attach_tutor(person, tutor)
    previous = None
    if prepared is not None:
        previous = swap_portrait(current_app.config["SETTINGS"].data_dir, person.id, prepared[0], prepared[1])
        person.photo_kind = "cargada"
        person.has_example_photo = False
    try:
        _commit()
    except Exception:
        if prepared is not None:
            restore_portrait(
                current_app.config["SETTINGS"].data_dir,
                person.id,
                None if previous is None else previous[0],
                None if previous is None else previous[1],
            )
        raise
    if request.form.get("despues") in {"inscribir", "inscribir_ok"}:
        return redirect(
            url_for(
                "records.new_enrollment",
                person_id=person.id,
                aviso="guardado",
                paso="alta",
                **_filters().query(),
            )
        )
    return redirect(_detail_url(person.id, "guardado"))


@bp.get("/chicos/<int:person_id>/editar")
def edit_kid(person_id: int):
    person = _person_or_404(person_id)
    return _render_edit(person, person_form_values(person), {})


@bp.post("/chicos/<int:person_id>/editar")
def save_kid(person_id: int):
    person = _person_or_404(person_id)
    values = posted_person_values(request.form)
    cleaned, errors = validate_person(request.form, require_dni=bool(person.dni))
    duplicates: list[dict] = []
    if not errors and find_dni_owner(db_session, cleaned["dni"], exclude_id=person.id):
        errors["dni"] = "Ya hay un legajo con ese DNI."
    if not errors:
        duplicates = find_people(db_session, cleaned, exclude_id=person.id)
        if duplicates and request.form.get("confirmar_duplicado") != "1":
            return _render_edit(person, values, errors, duplicates=duplicates)
    if errors:
        return _render_edit(person, values, errors, duplicates=duplicates), 400
    update_person(person, cleaned)
    _commit()
    return redirect(_detail_url(person.id, "actualizado"))


@bp.post("/chicos/<int:person_id>/tutores")
def add_tutor(person_id: int):
    person = _person_or_404(person_id)
    cleaned, errors = validate_tutor(request.form, manual=True)
    if cleaned is None and not errors:
        errors = {"tutor_name": "Escribí el nombre del tutor."}
    matches: list[dict] = []
    if cleaned and not errors and cleaned.get("dni"):
        owner = find_guardian_by_dni(db_session, cleaned["dni"])
        if owner is not None and owner.id in linked_ids(person):
            errors = {"tutor_dni": "Ese tutor ya está vinculado a este chico."}
        elif owner is not None:
            errors = {
                "tutor_dni": f"Ya hay un tutor con ese DNI: {owner.full_name}. Vinculalo, no se crea otro."
            }
    if cleaned and not errors:
        matches = find_guardians(
            db_session,
            cleaned["full_name"],
            [cleaned["phone_1"], cleaned["phone_2"]],
            exclude_ids=linked_ids(person),
        )
        if matches and request.form.get("confirmar_tutor") != "1":
            return _render_edit(
                person,
                person_form_values(person),
                {},
                tutor_matches=matches,
                tutor_values=_tutor_values(),
            )
    if errors or cleaned is None:
        return (
            _render_edit(
                person,
                person_form_values(person),
                {},
                tutor_errors=errors,
                tutor_values=_tutor_values(),
            ),
            400,
        )
    add_link(db_session, person, cleaned)
    _commit()
    return redirect(_edit_url(person.id, "tutor"))


@bp.post("/chicos/<int:person_id>/tutores/<int:guardian_id>")
def save_tutor(person_id: int, guardian_id: int):
    person = _person_or_404(person_id)
    guardian = _guardian_or_404(person, guardian_id)
    cleaned, errors = validate_tutor(request.form, manual=True)
    if cleaned is None and not errors:
        errors = {"tutor_name": "El nombre del tutor es obligatorio."}
    if cleaned and not errors and cleaned.get("dni"):
        owner = find_guardian_by_dni(db_session, cleaned["dni"], exclude_id=guardian.id)
        if owner is not None:
            errors = dict(errors)
            errors["tutor_dni"] = f"Ya hay un tutor con ese DNI: {owner.full_name}."
    if errors or cleaned is None:
        return (
            _render_edit(
                person,
                person_form_values(person),
                {},
                tutor_errors=errors,
                tutor_values=_tutor_values(), tutor_error_id=guardian_id,
            ),
            400,
        )
    if len(guardian.links)>1 and request.form.get("compartido")!="1" and any(
        getattr(guardian,k)!=cleaned[k] for k in ("full_name","dni","phone_1","phone_2","email","occupation")
    ):
        return _render_edit(person,person_form_values(person),{},
            tutor_errors={"tutor_name":"Confirmá el cambio en todos los legajos vinculados."},
            tutor_values=_tutor_values(), tutor_error_id=guardian_id),400
    update_link(person, guardian, cleaned)
    _commit()
    return redirect(_edit_url(person.id, "tutor"))


def _link_phone(prefix):
    number = request.form.get(prefix + "phone", "").strip()
    error = primary_phone_error(number)
    if not error and request.form.get(prefix + "confirm_phone") != "1":
        error = "Confirmá que el teléfono se va a completar en todos los legajos de este tutor."
    return number, error


@bp.post("/chicos/<int:person_id>/tutores/vincular")
def link_tutor(person_id: int):
    person = _person_or_404(person_id)
    raw_id = (request.form.get("guardian_id") or "").strip()
    kinship = (request.form.get("tutor_kinship") or "").strip()
    if not raw_id.isascii() or not raw_id.isdigit() or len(raw_id) > 18 or kinship not in dict(KINSHIP_OPTIONS):
        abort(400)
    guardian = db_session.get(Guardian, int(raw_id))
    if guardian is None or guardian.id in linked_ids(person):
        abort(404)
    if not ((guardian.phone_1 or "").strip() or (guardian.phone_2 or "").strip()):
        number, problem = _link_phone("tutor_")
        if problem:
            return _render_edit(person, person_form_values(person), {"link_phone": problem}), 400
        complete_missing_phone(guardian, number)
    add_link(
        db_session,
        person,
        {"kinship": kinship, "is_primary": request.form.get("tutor_primary") == "1"},
        guardian=guardian,
    )
    _commit()
    return redirect(_edit_url(person.id, "vinculo"))


@bp.post("/chicos/<int:person_id>/tutores/<int:guardian_id>/desvincular")
def unlink_tutor(person_id: int, guardian_id: int):
    if request.form.get("confirmo") != "1":
        abort(400)
    person = _person_or_404(person_id)
    _guardian_or_404(person, guardian_id)
    unlink(db_session, person, guardian_id)
    _commit()
    return redirect(_edit_url(person.id, "desvinculado"))


@bp.post("/chicos/<int:person_id>/baja")
def deactivate(person_id: int):
    if request.form.get("confirmo") != "1":
        abort(400)
    person = _person_or_404(person_id)
    set_record_status(person, "baja")
    _commit()
    return redirect(url_for("kids.index", aviso="baja", **_filters().query()))


@bp.post("/chicos/<int:person_id>/reactivar")
def reactivate(person_id: int):
    person = _person_or_404(person_id)
    set_record_status(person, "activo")
    _commit()
    return redirect(_detail_url(person.id, "reactivado"))


@bp.post("/chicos/<int:person_id>/foto")
def upload_photo(person_id: int):
    person = _person_or_404(person_id)
    upload = request.files.get("foto")
    blob = upload.read() if upload is not None else b""
    try:
        full_png, mini_png = prepare_portrait(blob)
    except PhotoError as exc:
        return _photo_problem(person, str(exc))
    previous = swap_portrait(current_app.config["SETTINGS"].data_dir, person.id, full_png, mini_png)
    person.photo_kind = "cargada"
    person.has_example_photo = False
    person.updated_at = datetime.now(timezone.utc)
    try:
        _commit()
    except Exception:
        db_session.rollback()
        restore_portrait(current_app.config["SETTINGS"].data_dir, person.id, previous[0], previous[1])
        raise
    return redirect(_detail_url(person.id, "foto"))


@bp.post("/chicos/<int:person_id>/foto/quitar")
def delete_photo(person_id: int):
    person = _person_or_404(person_id)
    if request.form.get("confirmo") != "1":
        return _photo_problem(person, "Confirmá que querés quitar la fotografía.")
    remove_portrait(current_app.config["SETTINGS"].data_dir, person.id)
    person.photo_kind = "ninguna"
    person.has_example_photo = False
    person.updated_at = datetime.now(timezone.utc)
    _commit()
    return redirect(_detail_url(person.id, "foto_quitada"))


@bp.get("/chicos/<int:person_id>/inscripciones/nueva")
def new_enrollment(person_id: int):
    _person_or_404(person_id)
    catalog = load_catalog(db_session)
    values = blank_enrollment_values(catalog)
    return _enrollment_page(person_id, catalog, values, {}, [])


@bp.post("/chicos/<int:person_id>/inscripciones/nueva")
def create_kid_enrollment(person_id: int):
    _person_or_404(person_id)
    catalog = load_catalog(db_session)
    values = posted_enrollment_values(request.form)
    cleaned, errors = validate_enrollment(request.form, catalog)
    overlaps: list[str] = []
    if not errors:
        overlaps = overlap_messages(db_session, person_id, cleaned)
        if overlaps and request.form.get("confirmar_superposicion") != "1":
            return _enrollment_page(person_id, catalog, values, errors, overlaps)
    if errors:
        return _enrollment_page(person_id, catalog, values, errors, overlaps), 400
    create_enrollment(db_session, person_id, cleaned)
    _commit()
    return redirect(_detail_url(person_id, "inscripcion", "inscripciones"))


@bp.get("/chicos/<int:person_id>/inscripciones/<int:enrollment_id>/editar")
def edit_enrollment(person_id: int, enrollment_id: int):
    _person_or_404(person_id)
    enrollment = _enrollment_or_404(person_id, enrollment_id)
    catalog = load_catalog(db_session)
    return _enrollment_page(person_id, catalog, enrollment_values(enrollment), {}, [], enrollment=enrollment)


@bp.post("/chicos/<int:person_id>/inscripciones/<int:enrollment_id>/editar")
def save_enrollment(person_id: int, enrollment_id: int):
    _person_or_404(person_id)
    enrollment = _enrollment_or_404(person_id, enrollment_id)
    catalog = load_catalog(db_session)
    values = posted_enrollment_values(request.form)
    cleaned, errors = validate_enrollment(request.form, catalog)
    from akua.services.historical import latest
    history = latest(db_session,enrollment.id)
    if not errors and history and history["action"]=="confirmar" and (
            enrollment.modality!=cleaned["modality"] or enrollment.period_id!=getattr(cleaned["period"],"id",None)
            or enrollment.season_id!=cleaned["season"].id):
        errors["modality"]="Antes de cambiar el período, completá el monto del pago anterior o deshacé su confirmación."
    if not errors and enrollment.modality=="mes" and cleaned["modality"]=="temporada":
        from akua.services.season_accounts import active_accounts
        if len(active_accounts(db_session,person_id,enrollment.season_id))>1:
            errors["modality"]="En Inscripciones, elegí Unificar meses en temporada completa para conservar los pagos y revisar qué meses cubre."
    paid = confirmed_paid_cents(enrollment)
    if not errors and paid and (cleaned["agreed_total_cents"] is None or cleaned["agreed_total_cents"] < paid):
        errors["agreed_total"] = "El total tiene que cubrir los pagos confirmados."
    overlaps: list[str] = []
    if not errors:
        overlaps = overlap_messages(db_session, person_id, cleaned, exclude_id=enrollment.id)
        if overlaps and request.form.get("confirmar_superposicion") != "1":
            return _enrollment_page(person_id, catalog, values, errors, overlaps, enrollment=enrollment)
    if errors:
        return _enrollment_page(person_id, catalog, values, errors, overlaps, enrollment=enrollment), 400
    if enrollment.modality == cleaned["modality"] and cleaned["modality"] in {"temporada", "mes"}:
        cleaned["starts_on"] = enrollment.starts_on
        cleaned["ends_on"] = enrollment.ends_on
    update_enrollment(enrollment, cleaned)
    _commit()
    return redirect(_detail_url(person_id, "inscripcion", "inscripciones"))


def _render_person(person, values, errors, duplicates, tutor_matches, **extra):
    return render_template(
        "kids/person_form.html",
        person=person,
        kid=load_kid(db_session, person.id) if person is not None else None,
        values=values,
        errors=errors,
        duplicates=duplicates,
        tutor_matches=tutor_matches,
        today=date.today().isoformat(),
        tutor_blocks=extra.pop("tutor_blocks", None) or [blank_tutor_block()],
        filters=_filters(),
        kinship_options=KINSHIP_OPTIONS,
        editing=person is not None,
        **extra,
    )


def _render_edit(person, values, errors, *, duplicates=None, tutor_errors=None, tutor_values=None, tutor_matches=None, tutor_error_id=None, photo_error=None):
    query = (request.values.get("tutor") or "").strip()
    short_query = bool(query) and len(compact_alnum(query)) < 2
    found = [] if short_query else search_unlinked(db_session, person, query)
    return _render_person(
        person,
        values,
        errors,
        duplicates or [],
        tutor_matches or [],
        tutor_errors=tutor_errors or {},
        tutor_values=tutor_values or {},
        adult_targets=_adult_targets(person),
        tutor_error_id=tutor_error_id,
        tutor_query=query,
        tutor_short=short_query,
        tutor_found=found,
        photo_error=photo_error,
    )


def _enrollment_page(person_id, catalog, values, errors, overlaps, enrollment=None):
    kid = load_kid(db_session, person_id)
    person = db_session.get(Person, person_id)
    alta = enrollment is None and request.args.get("paso") == "alta"
    group_hint = ""
    if enrollment is None and not errors and person is not None and not values.get("group_id"):
        current = next((row for row in catalog["seasons"] if row.is_current), None)
        on = current.starts_on if current is not None else date.today()
        suggested = suggest_group(person.birth_date, on, catalog["groups"])
        if suggested is not None:
            values = dict(values)
            values["group_id"] = suggested[0]
            group_hint = f"Sugerido por la edad: {suggested[1]}. Podés elegir otro."
    return render_template(
        "kids/enrollment_form.html",
        kid=kid,
        catalog=catalog,
        values=values,
        errors=errors,
        overlaps=overlaps,
        filters=_filters(),
        shift_options=SHIFT_OPTIONS,
        modality_options=MODALITY_OPTIONS,
        editing=enrollment is not None,
        enrollment=enrollment,
        date_note=date_inconsistency(enrollment) if enrollment is not None else "",
        alta=alta,
        group_hint=group_hint,
    )


def _enrollment_or_404(person_id: int, enrollment_id: int) -> Enrollment:
    enrollment = db_session.get(Enrollment, enrollment_id)
    if enrollment is None or enrollment.person_id != person_id:
        abort(404)
    return enrollment


def _photo_problem(person: Person, message: str):
    from akua.routes.kids import present_legajo

    return present_legajo(person.id, photo_error=message), 400


def _person_or_404(person_id: int) -> Person:
    person = db_session.scalar(
        select(Person)
        .where(Person.id == person_id)
        .options(selectinload(Person.guardian_links).selectinload(PersonGuardian.guardian))
    )
    if person is None or load_kid(db_session, person_id) is None:
        abort(404)
    return person


def _guardian_or_404(person: Person, guardian_id: int) -> Guardian:
    for link in person.guardian_links:
        if link.guardian_id == guardian_id:
            return link.guardian
    abort(404)


def _filters():
    source = request.form if request.method == "POST" and request.form else request.args
    return current_filters(db_session, source)


def _detail_url(person_id: int, aviso: str, fragment: str = "datos") -> str:
    return url_for("kids.detail", person_id=person_id, aviso=aviso, **_filters().query()) + f"#{fragment}"


def _adult_targets(person):
    if not request.values.get("revision", type=int):
        return {}
    valid = {"nuevo", *(str(link.guardian_id) for link in person.guardian_links)}
    return {
        key: request.values[key]
        for key in ("tutor_adulto", "second_adulto")
        if request.values.get(key) in valid
    }


def _edit_url(person_id: int, aviso: str) -> str:
    return url_for("records.edit_kid", person_id=person_id, aviso=aviso,
                   revision=request.values.get("revision",type=int),
                   origen_ficha=request.values.get("origen_ficha",type=int),
                   **_adult_targets(_person_or_404(person_id)), **_filters().query())


def _optional_photo(errors: dict[str, str]) -> tuple[bytes, bytes] | None:
    upload = request.files.get("foto")
    if upload is None or not upload.filename:
        return None
    try:
        return prepare_portrait(upload.read())
    except PhotoError as exc:
        errors["foto"] = str(exc)
        return None


def _tutor_values() -> dict[str, str]:
    keys = (
        "tutor_name",
        "tutor_kinship",
        "tutor_occupation",
        "tutor_phone",
        "tutor_phone_2",
        "tutor_email",
        "tutor_dni",
        "tutor_primary",
    )
    return {key: request.form.get(key) or "" for key in keys}


def _claim_tutor_dni(tutors: list[dict]) -> None:
    digits = "".join(ch for ch in (request.form.get("vincular_dni") or "") if ch.isdigit())
    if not digits:
        return
    owner = find_guardian_by_dni(db_session, digits)
    if owner is None:
        return
    for tutor in tutors:
        if tutor.get("dni") == digits and not tutor.get("guardian_id"):
            tutor["guardian_id"] = owner.id


def _tutor_dni_matches(tutors: list[dict]) -> list[dict]:
    matches: list[dict] = []
    seen: set[int] = set()
    for tutor in tutors:
        if tutor.get("guardian_id") or not tutor.get("dni"):
            continue
        owner = find_guardian_by_dni(db_session, tutor["dni"])
        if owner is None or owner.id in seen:
            continue
        seen.add(owner.id)
        matches.append(
            {
                "id": owner.id,
                "full_name": owner.full_name,
                "phone": owner.phone_1 or owner.phone_2 or "Sin informar",
                "dni": tutor["dni"],
                "dni_label": format_dni(tutor["dni"]),
                "reason": "mismo DNI",
            }
        )
    return matches


def _attach_tutor(person: Person, tutor: dict) -> None:
    guardian_id = tutor.get("guardian_id")
    if guardian_id:
        guardian = db_session.get(Guardian, int(guardian_id))
        if guardian is None or guardian.id in linked_ids(person):
            raise LookupError(guardian_id)
        if tutor.get("complete_phone"):
            complete_missing_phone(guardian, tutor["complete_phone"])
        add_link(
            db_session,
            person,
            {"kinship": tutor["kinship"], "is_primary": tutor.get("is_primary")},
            guardian=guardian,
        )
        return
    add_link(db_session, person, tutor)


def _commit() -> None:
    try:
        db_session.commit()
    except Exception:
        db_session.rollback()
        raise
