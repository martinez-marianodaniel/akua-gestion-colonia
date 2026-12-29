"""Arma el legajo que ven el panel y la ficha."""

from __future__ import annotations

import json

from sqlalchemy import select
from sqlalchemy.orm import selectinload

from akua.models import Enrollment, HealthForm, ImportRow, Payment, Person, PersonGuardian, Season
from akua.services.invitations import direct_channels
from akua.services.format import age_label, format_ars, format_date, format_dni
from akua.services.labels import (
    CONCEPT_LABELS,
    MEDICAL_HELP,
    MEDICAL_LABELS,
    METHOD_LABELS,
    MODALITY_LABELS,
    PAYMENT_STATE_LABELS,
    RECORD_LABELS,
    RELATIONSHIP_LABELS,
    SHIFT_LABELS,
    SOURCE_LABELS,
    STATUS_LABELS,
    period_full,
)
from akua.services.health import CONTENT_LABELS
from akua.services.inscriptions import date_inconsistency
from akua.services.payments import payment_status
from akua.services.tutors import other_kid_names
from akua.services.viewmodels import EnrollmentView, GuardianView, KidDetail, MovementView
from akua.text_norm import initials, person_label


def load_kid(session, person_id: int) -> KidDetail | None:
    person = session.scalar(
        select(Person)
        .where(Person.id == person_id)
        .options(
            selectinload(Person.guardian_links).selectinload(PersonGuardian.guardian),
            selectinload(Person.medical),
            selectinload(Person.enrollments).selectinload(Enrollment.group),
            selectinload(Person.enrollments).selectinload(Enrollment.period),
            selectinload(Person.enrollments).selectinload(Enrollment.payments).selectinload(Payment.receipt),
        )
    )
    if person is None:
        return None
    active = [item for item in person.enrollments if item.status == "activa"]
    if person.record_status != "baja" and person.enrollments and not active:
        return None
    active.sort(key=_enrollment_order)
    from akua.services.interpretation import uncertain_accounts
    uncertain = uncertain_accounts(session, person.id)
    from akua.services.historical import states, events
    administrative = states(events(session,person.id))
    views = [_enrollment_view(item, item.id in uncertain, administrative.get(item.id)) for item in active]
    guardians = sorted(person.guardian_links, key=lambda item: (not item.is_primary, item.id))
    health = _current_health(session, person.id)
    medical_code = health.delivery_status if health is not None else "sin_informar"
    content_code = ""
    content_label = ""
    if health is not None and health.content_state in {"parcial", "cargada"}:
        content_code = health.content_state
        content_label = CONTENT_LABELS.get(health.content_state, "")
    groups: list[str] = []
    for item in views:
        if item.group_label not in groups:
            groups.append(item.group_label)
    kid = KidDetail(
        id=person.id,
        display_name=person_label(person.last_name, person.first_name),
        initials=initials(person.first_name, person.last_name),
        has_photo=person.photo_kind in {"ejemplo", "cargada"},
        photo_kind=person.photo_kind,
        photo_alt=_photo_alt(person.photo_kind, f"{person.last_name}, {person.first_name}"),
        photo_caption=_photo_caption(person.photo_kind, person.avatar_choice or "", person.first_name),
        avatar_file=_avatar("ninguna" if person.photo_kind == "ejemplo" else person.photo_kind, person.avatar_choice or "", person.first_name),
        avatar_choice=person.avatar_choice or "",
        dni_label=format_dni(person.dni),
        birth_label=format_date(person.birth_date) or "Sin fecha de nacimiento",
        age_label=age_label(person.birth_date),
        address_label=person.address or "Sin informar",
        notes=person.notes or "",
        record_status=person.record_status,
        record_label=RECORD_LABELS.get(person.record_status, person.record_status),
        origin=person.origin,
        guardians=[
            GuardianView(
                id=item.guardian_id,
                full_name=item.guardian.full_name,
                kinship=item.kinship,
                relationship_label=RELATIONSHIP_LABELS.get(item.kinship, item.kinship),
                phone_1=item.guardian.phone_1 or "Sin informar",
                phone_2=item.guardian.phone_2,
                channels=direct_channels(item.guardian),
                occupation=item.guardian.occupation or "",
                email=item.guardian.email or "",
                dni_label=format_dni(item.guardian.dni) if item.guardian.dni else "",
                is_primary=bool(item.is_primary),
                shared_with=other_kid_names(session, item.guardian_id, person.id),
            )
            for item in guardians
        ],
        medical_code=medical_code,
        medical_label=MEDICAL_LABELS.get(medical_code, medical_code),
        medical_help=MEDICAL_HELP.get(medical_code, ""),
        medical_meta=_medical_meta(health),
        enrollments=views,
        groups_label=" · ".join(groups) if groups else "Sin grupo",
        contact_warning=_contact_warning(person),
        dni_incomplete=not "".join(ch for ch in (person.dni or "") if ch.isdigit()),
        medical_content_code=content_code,
        medical_content_label=content_label,
        pending_imports=_pending_imports(session, person.id),
        name_needs_review=(person.first_name == "Sin nombre" or
            (" " in (person.first_name or "") and person.first_name.strip().casefold()==person.last_name.strip().casefold())),
    )
    if kid.pending_imports and not groups:
        kid.groups_label = "Inscripción pendiente de completar"
    return kid


def _pending_imports(session, person_id: int) -> list[dict]:
    from akua.services.intake import GROUP_LABELS, PERIOD_LABELS

    rows = session.scalars(
        select(ImportRow).where(
            ImportRow.person_id == person_id,
            ImportRow.enrollment_id.is_(None),
            ImportRow.inscription_state == "pendiente",
            ImportRow.decision == "pendiente",
        )
    )
    found = []
    for row in rows:
        proposed = json.loads(row.proposed_json or "{}")
        shift = proposed.get("shift") or ""
        found.append(
            {
                "batch_id": row.batch_id,
                "group": GROUP_LABELS.get(row.group_code, "Sin grupo"),
                "period": PERIOD_LABELS.get(row.period_code, "Sin período"),
                "shift": SHIFT_LABELS.get(shift, "Turno a revisar"),
            }
        )
    return found


def _contact_warning(person) -> str:
    links = list(person.guardian_links or [])
    if not links:
        return "No hay un adulto responsable cargado. Podés continuar: AKUA todavía no exige este dato para inscribir."
    if not any((value or "").strip() for link in links for value in (link.guardian.phone_1, link.guardian.phone_2)):
        return "Ningún adulto tiene un teléfono de contacto. Podés continuar: AKUA todavía no exige este dato para inscribir."
    return ""


def _enrollment_order(item: Enrollment) -> tuple[int, int, int]:
    if item.modality == "temporada" or item.period is None:
        return (0, 0, item.id)
    return (1, item.period.sort_order, item.id)


def _enrollment_view(item: Enrollment, uncertain=False, event=None) -> EnrollmentView:
    confirmed = [payment for payment in item.payments if payment.status == "confirmado"]
    paid = sum(payment.amount_cents for payment in confirmed)
    status = payment_status(
        agreed_cents=item.agreed_total_cents,
        paid_cents=paid,
        sena_count=sum(1 for payment in confirmed if payment.concept == "sena"),
        other_count=sum(1 for payment in confirmed if payment.concept != "sena"),
    )
    agreed_label, balance_label, balance_note = _money(item.agreed_total_cents, paid)
    if uncertain:
        status, balance_label, balance_note = "pendiente_revision", "Por determinar", "Verificá el pago indicado en el Excel."
    from akua.services.historical import code
    status = code(event,status,uncertain,only_deposit=item.agreed_total_cents is None
                  and confirmed and all(p.concept=="sena" for p in confirmed))
    if status=="pagado_historico":
        balance_label, balance_note = "Sin deuda", "Pago confirmado. Solo se suma a la recaudación el monto conocido."
    elif status=="senado_historico":
        balance_label, balance_note = "Por determinar", "Seña confirmada con monto desconocido."
    elif status=="pagado" and item.agreed_total_cents is None:
        balance_label, balance_note = "Sin deuda", "El monto del pago anterior ya está registrado."
    owing = None if item.agreed_total_cents is None else item.agreed_total_cents - paid
    movements = [
        MovementView(
            id=payment.id,
            date_label=format_date(payment.paid_on) or "Sin informar",
            concept_label=_concept_label(payment),
            method_label=METHOD_LABELS.get(payment.method, "Sin informar"),
            amount_label=format_ars(payment.amount_cents),
            notes=payment.notes or "",
            voided=payment.status == "anulado",
            void_reason=payment.void_reason,
            voided_label=format_date(payment.voided_at.date()) if payment.voided_at else "",
            status_label=PAYMENT_STATE_LABELS.get(payment.status, payment.status),
            receipt_number=f"{payment.receipt.number:06d}" if payment.receipt else "",
            amount_cents=payment.amount_cents,
            void_balance_label="Sin calcular" if owing is None else format_ars(owing + payment.amount_cents),
        )
        for payment in sorted(item.payments, key=lambda payment: (payment.paid_on is None, payment.paid_on, payment.id))
    ]
    note = date_inconsistency(item)
    dates = ""
    if note:
        if item.modality == "dia" and item.starts_on:
            dates = format_date(item.starts_on) or ""
        elif item.starts_on and item.ends_on:
            dates = f"{format_date(item.starts_on)} – {format_date(item.ends_on)}"
        elif item.starts_on:
            dates = format_date(item.starts_on) or ""
    elif item.modality == "temporada" and item.season is not None:
        dates = f"{format_date(item.season.starts_on)} – {format_date(item.season.ends_on)}"
    elif item.modality == "mes" and item.period is not None:
        dates = f"{format_date(item.period.starts_on)} – {format_date(item.period.ends_on)}"
    elif item.modality == "dia" and item.starts_on:
        dates = format_date(item.starts_on) or ""
    elif item.starts_on and item.ends_on:
        dates = f"{format_date(item.starts_on)} – {format_date(item.ends_on)}"
    return EnrollmentView(
        id=item.id,
        period_label=period_full(item.modality, item.period.label if item.period else None),
        group_label=item.group.label,
        group_code=item.group.code,
        modality_label=MODALITY_LABELS.get(item.modality, item.modality),
        modality=item.modality,
        shift_label=SHIFT_LABELS.get(item.shift, item.shift),
        shift_code=item.shift,
        period_code=item.period.code if item.period else None,
        dates_label=dates,
        notes=item.notes or "",
        status_code=status,
        status_label=STATUS_LABELS.get(status, status),
        agreed_label=agreed_label,
        paid_label="Monto desconocido" if not paid and status.endswith("_historico") else format_ars(paid),
        balance_label=balance_label,
        balance_cents=owing,
        balance_note=balance_note,
        movements=movements,
        date_note=note,
    )


def _concept_label(payment) -> str:
    label = CONCEPT_LABELS.get(payment.concept, payment.concept)
    detail = (payment.concept_detail or "").strip()
    if payment.concept == "otro" and detail:
        return f"{label}: {detail}"
    return label


def _money(agreed: int | None, paid: int) -> tuple[str, str, str | None]:
    if agreed is None:
        return (
            "Sin definir",
            "Sin calcular",
            "Falta definir el precio para calcular el saldo.",
        )
    if agreed == 0 and paid == 0:
        return (
            format_ars(0),
            format_ars(0),
            "Precio acordado en cero pesos. No queda saldo pendiente.",
        )
    balance = agreed - paid
    if balance < 0:
        return (
            format_ars(agreed),
            f"A favor {format_ars(-balance)}",
            "Lo abonado supera el precio acordado.",
        )
    return (format_ars(agreed), format_ars(balance), None)


def _photo_alt(kind: str, name: str) -> str:
    if kind == "ejemplo":
        return "Ilustración de ejemplo"
    if kind == "cargada":
        return f"Fotografía de {name}"
    return "Sin foto"


def _avatar(kind: str, choice: str, first_name: str) -> str:
    from akua.services.faces import illustration_file

    return illustration_file(kind, choice, first_name)


def _photo_caption(kind: str, choice: str = "", first_name: str = "") -> str:
    if kind == "ejemplo":
        return "Ilustración de ejemplo"
    if kind == "cargada":
        return "Fotografía del legajo"
    if _avatar(kind, choice, first_name):
        return "Ilustración predeterminada"
    return ""


def _current_health(session, person_id: int) -> HealthForm | None:
    season_id = session.scalar(select(Season.id).where(Season.is_current.is_(True)))
    if season_id is None:
        return None
    return session.scalar(
        select(HealthForm).where(
            HealthForm.person_id == person_id,
            HealthForm.season_id == season_id,
        )
    )


def _medical_meta(health) -> str:
    if health is None:
        return ""
    parts: list[str] = []
    if health.delivery_status == "recibida":
        recorded = format_date(health.recorded_on)
        if recorded:
            parts.append(recorded)
    parts.append(SOURCE_LABELS.get(health.source, health.source))
    return " · ".join(parts)
