"""Listado paginado. El estado de pago usa la misma regla que el legajo."""

from __future__ import annotations

import json

from sqlalchemy import and_, case, func, or_, select

from akua.models import (
    AgeGroup,
    Enrollment,
    Guardian,
    HealthForm,
    ImportRow,
    Payment,
    Period,
    Person,
    PersonGuardian,
    Season,
)
from akua.services.format import format_dni
from akua.services.labels import (
    FICHA_FILTER_OPTIONS,
    MEDICAL_LABELS,
    SHIFT_LABELS,
    SHIFT_OPTIONS,
    STATUS_LABELS,
    STATUS_OPTIONS,
    people_count_label,
    schedule_line,
)
from akua.services.legajo import load_kid
from akua.services.payments import payment_status
from akua.services.viewmodels import Badge, Filters, KidRow, RosterPage
from akua.text_norm import initials, legajo_number, person_label, query_search_text

PER_PAGE = 12


def current_filters(session, args) -> Filters:
    groups, periods = _codes(session)
    return _parse(args, groups=groups, periods=periods)


def build_roster(session, args) -> RosterPage:
    group_rows = list(session.scalars(select(AgeGroup).order_by(AgeGroup.sort_order)))
    period_rows = list(session.scalars(select(Period).order_by(Period.sort_order)))
    groups = [(row.code, row.label) for row in group_rows]
    periods = [(row.code, row.label) for row in period_rows]
    filters = _parse(
        args,
        groups={code for code, _label in groups},
        periods={code for code, _label in periods},
    )
    asked = _asked_page(args)
    people = _people(session, filters)
    total = len(people)
    pages = (total + PER_PAGE - 1) // PER_PAGE if total else 1
    page = filters.pagina if filters.pagina <= pages else pages
    filters.pagina = page
    if asked is not None and asked != page:
        return RosterPage(
            filters=filters,
            rows=[],
            total=total,
            page=page,
            pages=pages,
            start=0,
            end=0,
            total_label=people_count_label(total),
            selected=None,
            groups=groups,
            periods=periods,
            shift_options=SHIFT_OPTIONS,
            status_options=STATUS_OPTIONS,
            redirect_to=page,
        )
    chunk = people[(page - 1) * PER_PAGE : page * PER_PAGE] if total else []
    _apply_hints(session, chunk, filters.q)
    start = (page - 1) * PER_PAGE + 1 if chunk else 0
    end = start + len(chunk) - 1 if chunk else 0
    selected = None
    if chunk:
        visible = {row.id for row in chunk}
        chosen = filters.sel if filters.sel in visible else chunk[0].id
        selected = load_kid(session, chosen)
        if selected is not None:
            focus_enrollments(selected, filters)
            for row in chunk:
                if row.id == selected.id:
                    selected.match_hint = row.match_hint
                    break
    return RosterPage(
        filters=filters,
        rows=chunk,
        total=total,
        page=page,
        pages=pages,
        start=start,
        end=end,
        total_label=people_count_label(total),
        selected=selected,
        groups=groups,
        periods=periods,
        shift_options=SHIFT_OPTIONS,
        status_options=STATUS_OPTIONS,
    )


def focus_enrollments(kid, filters: Filters) -> None:
    """En el listado, el estado visible es el de la inscripción que cumple el filtro."""

    if not any((filters.grupo, filters.periodo, filters.turno, filters.estado)):
        return
    if filters.estado == "sin_inscripcion":
        kid.enrollments = []
        kid.groups_label = "Sin grupo"
        return
    kept = []
    for item in kid.enrollments:
        if filters.grupo and item.group_code != filters.grupo:
            continue
        if filters.turno and item.shift_code != filters.turno:
            continue
        if filters.periodo and item.period_code != filters.periodo and item.modality != "temporada":
            continue
        if filters.estado and item.status_code != filters.estado:
            continue
        kept.append(item)
    kid.enrollments = kept
    labels: list[str] = []
    for item in kept:
        if item.group_label not in labels:
            labels.append(item.group_label)
    if labels:
        kid.groups_label = " · ".join(labels)


def _codes(session) -> tuple[set[str], set[str]]:
    groups = set(session.scalars(select(AgeGroup.code)))
    periods = set(session.scalars(select(Period.code)))
    return groups, periods


def _asked_page(args) -> int | None:
    raw = (args.get("pagina") or "").strip()
    if not raw:
        return None
    try:
        return int(raw)
    except ValueError:
        return -1


def _parse(args, *, groups: set[str], periods: set[str]) -> Filters:
    grupo = (args.get("grupo") or "").strip()
    periodo = (args.get("periodo") or "").strip()
    turno = (args.get("turno") or "").strip()
    estado = (args.get("estado") or "").strip()
    raw_page = (args.get("pagina") or "").strip()
    try:
        pagina = int(raw_page) if raw_page else 1
    except ValueError:
        pagina = 1
    raw_sel = (args.get("sel") or "").strip()
    sel = int(raw_sel) if raw_sel.isdigit() else None
    return Filters(
        q=(args.get("q") or "").strip()[:80],
        grupo=grupo if grupo in groups else "",
        periodo=periodo if periodo in periods else "",
        turno=turno if turno in dict(SHIFT_OPTIONS) else "",
        estado=estado if estado in STATUS_LABELS else "",
        situacion=(args.get("situacion") or "").strip() if (args.get("situacion") or "").strip() in {"baja", "incompleto"} else "",
        ficha=(args.get("ficha") or "").strip() if (args.get("ficha") or "").strip() in dict(FICHA_FILTER_OPTIONS) else "",
        pagina=pagina if pagina >= 1 else 1,
        sel=sel,
        buscar=(args.get("buscar") or "").strip() if (args.get("buscar") or "").strip() in {"chicos", "tutores", "todos"} else "chicos",
    )


def _people(session, filters: Filters) -> list[KidRow]:
    if filters.estado == "sin_inscripcion":
        if filters.grupo or filters.periodo or filters.turno:
            return []
        return _without_active_enrollment(session, filters)
    confirmed = Payment.status == "confirmado"
    paid = (
        select(
            Payment.enrollment_id.label("enrollment_id"),
            func.coalesce(func.sum(case((confirmed, Payment.amount_cents), else_=0)), 0).label("paid"),
            func.coalesce(
                func.sum(case((and_(confirmed, Payment.concept == "sena"), 1), else_=0)),
                0,
            ).label("sena_n"),
            func.coalesce(
                func.sum(case((and_(confirmed, Payment.concept != "sena"), 1), else_=0)),
                0,
            ).label("other_n"),
        )
        .group_by(Payment.enrollment_id)
        .subquery()
    )
    statement = (
        select(
            Person.id.label("person_id"),
            Person.first_name,
            Person.last_name,
            Person.dni,
            Person.photo_kind,
            Person.avatar_choice,
            Person.record_status,
            Person.sort_name,
            AgeGroup.label.label("group_label"),
            Period.code.label("period_code"),
            Enrollment.id.label("account_id"),
            Enrollment.modality,
            Enrollment.shift,
            Enrollment.agreed_total_cents,
            func.coalesce(paid.c.paid, 0).label("paid"),
            func.coalesce(paid.c.sena_n, 0).label("sena_n"),
            func.coalesce(paid.c.other_n, 0).label("other_n"),
            HealthForm.delivery_status.label("form_delivery"),
            HealthForm.content_state.label("content_state"),
        )
        .join(Enrollment, Enrollment.person_id == Person.id)
        .join(AgeGroup, AgeGroup.id == Enrollment.group_id)
        .outerjoin(Period, Period.id == Enrollment.period_id)
        .outerjoin(paid, paid.c.enrollment_id == Enrollment.id)
        .outerjoin(HealthForm, and_(HealthForm.person_id == Person.id, HealthForm.season_id == _current_season()))
        .where(
            Enrollment.status == "activa",
            Person.record_status == ("baja" if filters.situacion == "baja" else "activo"),
        )
        .order_by(
            Person.sort_name,
            Person.id,
            case((Enrollment.period_id.is_(None), 0), else_=1),
            Period.sort_order,
            Enrollment.id,
        )
    )
    if filters.situacion == "incompleto":
        statement = statement.where(or_(Person.dni.is_(None), Person.dni == ""))
    statement = _where_query(statement, filters.q, filters.buscar)
    if filters.grupo:
        statement = statement.where(AgeGroup.code == filters.grupo)
    if filters.turno:
        statement = statement.where(Enrollment.shift == filters.turno)
    if filters.periodo:
        statement = statement.where(
            or_(
                Period.code == filters.periodo,
                and_(Enrollment.modality == "temporada", Enrollment.period_id.is_(None)),
            )
        )

    from akua.services.interpretation import uncertain_accounts
    uncertain = uncertain_accounts(session)
    from akua.services.historical import code as historical_code, states, events
    administrative = states(events(session))
    buckets: dict[int, dict] = {}
    for row in session.execute(statement).mappings():
        person_id = int(row["person_id"])
        bucket = buckets.get(person_id)
        if bucket is None:
            bucket = {"head": row, "items": []}
            buckets[person_id] = bucket
        status = payment_status(
            agreed_cents=row["agreed_total_cents"],
            paid_cents=int(row["paid"] or 0),
            sena_count=int(row["sena_n"] or 0),
            other_count=int(row["other_n"] or 0),
        )
        status = historical_code(administrative.get(row["account_id"]), status, row["account_id"] in uncertain,
                                 only_deposit=row["agreed_total_cents"] is None and row["sena_n"] and not row["other_n"])
        if filters.estado and status != filters.estado:
            continue
        bucket["items"].append((row, status))

    rows: list[KidRow] = []
    for bucket in buckets.values():
        if not bucket["items"]:
            continue
        head = bucket["head"]
        if not _ficha_ok(head.get("form_delivery"), head.get("content_state"), filters.ficha):
            continue
        rows.append(_row(head, bucket["items"]))
    if not any((filters.grupo, filters.periodo, filters.turno, filters.estado)):
        seen = {row.id for row in rows}
        for extra in _without_active_enrollment(session, filters):
            if extra.id not in seen:
                rows.append(extra)
    _assign_ranks(session, rows, filters)
    return rows


def _row(head, items: list[tuple]) -> KidRow:
    groups: list[str] = []
    lines: list[str] = []
    badges: list[Badge] = []
    seen_status: list[str] = []
    for row, status in items:
        if row["group_label"] not in groups:
            groups.append(row["group_label"])
        lines.append(schedule_line(row["modality"], row["period_code"], row["shift"]))
        if status not in seen_status:
            seen_status.append(status)
            badges.append(Badge(status, STATUS_LABELS[status]))
    if len(lines) > 2:
        extra = len(lines) - 2
        lines = lines[:2] + [f"+ {extra} más"]
    medical = head.get("form_delivery") or "sin_informar"
    return KidRow(
        id=int(head["person_id"]),
        display_name=person_label(head["last_name"], head["first_name"]),
        dni_label=format_dni(head["dni"]),
        initials=initials(head["first_name"], head["last_name"]),
        has_photo=head["photo_kind"] in {"ejemplo", "cargada"},
        photo_alt=_photo_alt(head["photo_kind"]),
        avatar_file=_avatar(head["photo_kind"], head.get("avatar_choice") or "", head["first_name"]),
        sort_name=head["sort_name"],
        groups=groups,
        lines=lines,
        payment_badges=badges,
        medical_badge=Badge(medical, MEDICAL_LABELS.get(medical, medical)),
        record_status=head["record_status"],
    )


def _without_active_enrollment(session, filters: Filters) -> list[KidRow]:
    wanted = "baja" if filters.situacion == "baja" else "activo"
    active_ids = select(Enrollment.person_id).where(Enrollment.status == "activa")
    statement = (
        select(Person, HealthForm.delivery_status, HealthForm.content_state)
        .outerjoin(HealthForm, and_(HealthForm.person_id == Person.id, HealthForm.season_id == _current_season()))
        .where(Person.record_status == wanted, ~Person.id.in_(active_ids))
        .order_by(Person.sort_name, Person.id)
    )
    if wanted == "activo":
        statement = statement.where(~Person.id.in_(select(Enrollment.person_id)))
    statement = _where_query(statement, filters.q, filters.buscar)
    if filters.situacion == "incompleto":
        statement = statement.where(or_(Person.dni.is_(None), Person.dni == ""))
    rows: list[KidRow] = []
    for person, form_delivery, content_state in session.execute(statement):
        if not _ficha_ok(form_delivery, content_state, filters.ficha):
            continue
        code = form_delivery or "sin_informar"
        pending = _pending_import_lines(session, person.id)
        rows.append(
            KidRow(
                id=person.id,
                display_name=person_label(person.last_name, person.first_name),
                dni_label=format_dni(person.dni),
                initials=initials(person.first_name, person.last_name),
                has_photo=person.photo_kind in {"ejemplo", "cargada"},
                photo_alt=_photo_alt(person.photo_kind),
                avatar_file=_avatar(person.photo_kind, person.avatar_choice or "", person.first_name),
                sort_name=person.sort_name,
                groups=pending["groups"] if pending else ["Sin grupo"],
                lines=pending["lines"] if pending else ["Sin inscripción"],
                payment_badges=(
                    [Badge("baja", "De baja")]
                    if wanted == "baja"
                    else [Badge("pendiente_revision", "Inscripción pendiente")]
                    if pending
                    else [Badge("sin_inscripcion", STATUS_LABELS["sin_inscripcion"])]
                ),
                medical_badge=Badge(code, MEDICAL_LABELS.get(code, code)),
                record_status=wanted,
            )
        )
    return rows


def _pending_import_lines(session, person_id: int) -> dict | None:
    from akua.services.intake import GROUP_LABELS, PERIOD_LABELS

    rows = list(
        session.scalars(
            select(ImportRow).where(
                ImportRow.person_id == person_id,
                ImportRow.enrollment_id.is_(None),
                ImportRow.inscription_state == "pendiente",
                ImportRow.decision == "pendiente",
            )
        )
    )
    if not rows:
        return None
    groups: list[str] = []
    lines = ["Inscripción pendiente de completar"]
    for row in rows:
        proposed = json.loads(row.proposed_json or "{}")
        group = GROUP_LABELS.get(row.group_code, "")
        period = PERIOD_LABELS.get(row.period_code, "")
        shift = SHIFT_LABELS.get(proposed.get("shift") or "", "Turno a revisar")
        if group and group not in groups:
            groups.append(group)
        bits = " · ".join(part for part in (group, period, shift) if part)
        if bits:
            lines.append(bits)
    return {"groups": groups or ["Sin grupo"], "lines": lines}


def hint_for_person(session, person_id: int, raw: str) -> str:
    probe = KidRow(
        id=person_id,
        display_name="",
        dni_label="",
        initials="",
        has_photo=False,
        photo_alt="",
        sort_name="",
        groups=[],
        lines=[],
        payment_badges=[],
        medical_badge=Badge("sin_informar", "Sin informar"),
    )
    _apply_hints(session, [probe], raw)
    return probe.match_hint


def _where_query(statement, raw: str, mode: str = "chicos"):
    blob = query_search_text(raw)
    number = legajo_number(raw)
    if not blob and number is None:
        return statement
    clauses = []
    if mode != "tutores":
        if blob:
            clauses.append(Person.search_text.contains(blob, autoescape=True))
        if number is not None:
            clauses.append(Person.id == number)
    if mode != "chicos" and blob:
        guardian_ids = (
            select(PersonGuardian.person_id)
            .join(Guardian, Guardian.id == PersonGuardian.guardian_id)
            .where(Guardian.search_text.contains(blob, autoescape=True))
        )
        clauses.append(Person.id.in_(guardian_ids))
    if not clauses:
        return statement.where(Person.id == -1)
    return statement.where(or_(*clauses))


def _assign_ranks(session, rows: list[KidRow], filters: Filters) -> None:
    raw = filters.q or ""
    blob = query_search_text(raw)
    if blob and rows:
        digits = "".join(ch for ch in raw if ch.isdigit())
        ids = [row.id for row in rows]
        own = {
            int(person_id): (text or "", dni or "")
            for person_id, text, dni in session.execute(
                select(Person.id, Person.search_text, Person.dni).where(Person.id.in_(ids))
            )
        }
        exact_tutors: set[int] = set()
        if filters.buscar != "chicos":
            found = session.execute(
                select(
                    PersonGuardian.person_id,
                    Guardian.search_text,
                    Guardian.dni,
                    Guardian.phone_1,
                    Guardian.phone_2,
                    Guardian.email,
                )
                .join(Guardian, Guardian.id == PersonGuardian.guardian_id)
                .where(PersonGuardian.person_id.in_(ids))
            )
            for person_id, text, dni, phone_1, phone_2, email in found:
                if _tutor_exact(text or "", dni or "", phone_1 or "", phone_2 or "", email or "", blob, digits, raw):
                    exact_tutors.add(int(person_id))
        legajo = legajo_number(raw)
        for row in rows:
            search_text, dni = own.get(row.id, ("", ""))
            dni_digits = "".join(ch for ch in dni if ch.isdigit())
            direct = bool(blob and blob in search_text) or (legajo is not None and legajo == row.id)
            exact_kid = bool(
                blob == search_text
                or (legajo is not None and legajo == row.id)
                or (len(digits) >= 7 and digits == dni_digits)
            )
            if filters.buscar == "tutores":
                row.match_rank = 0 if row.id in exact_tutors else 1
            elif direct:
                row.match_rank = 0 if exact_kid else 1
            else:
                row.match_rank = 2 if row.id in exact_tutors else 3
    rows.sort(key=lambda item: (item.match_rank, item.sort_name, item.id))


def _tutor_exact(text: str, dni: str, phone_1: str, phone_2: str, email: str, blob: str, digits: str, raw: str) -> bool:
    if text == blob:
        return True
    numbers = {
        "".join(ch for ch in value if ch.isdigit())
        for value in (dni, phone_1, phone_2)
        if value
    }
    if len(digits) >= 6 and digits in numbers:
        return True
    return bool(email and query_search_text(email) == blob and "@" in raw)


def _apply_hints(session, rows: list[KidRow], raw: str) -> None:
    blob = query_search_text(raw)
    if not blob or not rows:
        return
    ids = [row.id for row in rows]
    own = dict(
        session.execute(select(Person.id, Person.search_text).where(Person.id.in_(ids))).all()
    )
    found = session.execute(
        select(PersonGuardian.person_id, Guardian.full_name)
        .join(Guardian, Guardian.id == PersonGuardian.guardian_id)
        .where(
            PersonGuardian.person_id.in_(ids),
            Guardian.search_text.contains(blob, autoescape=True),
        )
        .order_by(Guardian.full_name, Guardian.id)
    ).all()
    names: dict[int, list[str]] = {}
    for person_id, full_name in found:
        bucket = names.setdefault(int(person_id), [])
        if full_name not in bucket:
            bucket.append(full_name)
    legajo = legajo_number(raw)
    for row in rows:
        if blob in (own.get(row.id) or ""):
            continue
        if legajo is not None and legajo == row.id:
            continue
        matched = names.get(row.id) or []
        if not matched:
            continue
        shown = " · ".join(matched[:2])
        extra = len(matched) - 2
        if extra > 0:
            shown = f"{shown} +{extra}"
        row.match_hint = f"Tutor: {shown}"


def _current_season():
    return select(Season.id).where(Season.is_current.is_(True)).limit(1).scalar_subquery()


def _ficha_ok(delivery, content, wanted: str) -> bool:
    if not wanted:
        return True
    delivery = delivery or "sin_informar"
    content = content or "sin_cargar"
    if wanted in {"sin_informar", "no_entregada", "recibida"}:
        return delivery == wanted
    if wanted in {"parcial", "cargada"}:
        return content == wanted
    return True


def _avatar(kind: str, choice: str, first_name: str) -> str:
    from akua.services.faces import illustration_file

    return illustration_file(kind, choice, first_name)


def _photo_alt(kind: str) -> str:
    if kind == "ejemplo":
        return "Ilustración de ejemplo"
    if kind == "cargada":
        return "Fotografía"
    return "Sin foto"
