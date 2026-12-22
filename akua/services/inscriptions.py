"""Nuevas inscripciones. Advierte superposiciones y no aplica descuentos."""

from __future__ import annotations

from datetime import date, datetime, timezone

from sqlalchemy import select

from akua.models import AgeGroup, Enrollment, Period, Season
from akua.services.format import format_date
from akua.services.labels import MODALITY_LABELS, SHIFT_LABELS


def load_catalog(session) -> dict:
    return {
        "seasons": list(session.scalars(select(Season).order_by(Season.starts_on))),
        "groups": list(session.scalars(select(AgeGroup).order_by(AgeGroup.sort_order))),
        "periods": list(session.scalars(select(Period).order_by(Period.sort_order))),
    }


def suggest_group(born: date | None, on: date, groups: list) -> tuple[str, str] | None:
    """Sugiere un grupo por la edad. None si la edad queda fuera de los grupos."""

    if born is None:
        return None
    years = on.year - born.year - ((on.month, on.day) < (born.month, born.day))
    code = None
    for start, end, candidate in ((4, 5, "g45"), (6, 7, "g67"), (8, 9, "g89"), (10, 12, "g1012")):
        if start <= years <= end:
            code = candidate
            break
    if code is None:
        return None
    for group in groups:
        if group.code == code:
            return str(group.id), group.label
    return None


def blank_enrollment_values(catalog: dict) -> dict[str, str]:
    current = next((row for row in catalog["seasons"] if row.is_current), None)
    return {
        "season_id": str(current.id) if current else "",
        "group_id": "",
        "period_id": "",
        "shift": "",
        "modality": "",
        "agreed_total": "",
        "starts_on": "",
        "ends_on": "",
        "notes": "",
    }


def posted_enrollment_values(form) -> dict[str, str]:
    values = blank_enrollment_values({"seasons": []})
    for key in values:
        values[key] = form.get(key) or ""
    return values


def enrollment_values(enrollment: Enrollment) -> dict[str, str]:
    starts = enrollment.starts_on.isoformat() if enrollment.starts_on else ""
    ends = ""
    if enrollment.modality != "dia" and enrollment.ends_on:
        ends = enrollment.ends_on.isoformat()
    total = ""
    if enrollment.agreed_total_cents is not None:
        pesos, cents = divmod(enrollment.agreed_total_cents, 100)
        total = f"{pesos:,}".replace(",", ".")
        if cents:
            total = f"{total},{cents:02d}"
    return {
        "season_id": str(enrollment.season_id),
        "group_id": str(enrollment.group_id),
        "period_id": str(enrollment.period_id or ""),
        "shift": enrollment.shift,
        "modality": enrollment.modality,
        "agreed_total": total,
        "starts_on": starts,
        "ends_on": ends,
        "notes": enrollment.notes or "",
    }


def confirmed_paid_cents(enrollment: Enrollment) -> int:
    return sum(payment.amount_cents for payment in enrollment.payments if payment.status == "confirmado")


def date_inconsistency(enrollment) -> str:
    """Marca combinaciones viejas. No las corrige."""

    if enrollment.modality == "temporada" and (enrollment.starts_on or enrollment.ends_on):
        return (
            "Las fechas cargadas no coinciden con la temporada completa. "
            "Quedaron sin cambios para revisarlas a mano."
        )
    if enrollment.modality == "mes" and (enrollment.starts_on or enrollment.ends_on):
        return (
            "Hay fechas particulares en una inscripción por mes. "
            "Quedaron sin cambios para revisarlas a mano."
        )
    if (
        enrollment.modality in {"semana", "quincena"}
        and enrollment.starts_on
        and enrollment.ends_on
        and enrollment.ends_on < enrollment.starts_on
    ):
        return "La fecha de fin es anterior a la de inicio. No se modificó sola."
    if (
        enrollment.modality == "dia"
        and enrollment.starts_on
        and enrollment.ends_on
        and enrollment.starts_on != enrollment.ends_on
    ):
        return "La modalidad día tiene más de una fecha. No se modificó sola."
    return ""


def overlap_messages(session, person_id: int, cleaned: dict, *, exclude_id: int | None = None) -> list[str]:
    if cleaned["season"] is None:
        return []
    rows = session.scalars(
        select(Enrollment).where(
            Enrollment.person_id == person_id,
            Enrollment.season_id == cleaned["season"].id,
            Enrollment.status == "activa",
        )
    ).all()
    messages: list[str] = []
    for item in rows:
        if exclude_id is not None and item.id == exclude_id:
            continue
        text = _overlap(item, cleaned)
        if text and text not in messages:
            messages.append(text)
    return messages


def create_enrollment(session, person_id: int, cleaned: dict) -> Enrollment:
    enrollment = Enrollment(
        person_id=person_id,
        season_id=cleaned["season"].id,
        group_id=cleaned["group"].id,
        period_id=None if cleaned["modality"] == "temporada" else cleaned["period"].id,
        modality=cleaned["modality"],
        shift=cleaned["shift"],
        agreed_total_cents=cleaned["agreed_total_cents"],
        notes=cleaned["notes"],
        starts_on=cleaned["starts_on"],
        ends_on=cleaned["ends_on"],
        status="activa",
        created_at=datetime.now(timezone.utc),
    )
    session.add(enrollment)
    session.flush()
    return enrollment


def update_enrollment(enrollment: Enrollment, cleaned: dict) -> None:
    from akua.services.payments import write_pause

    if write_pause is not None:
        write_pause()
    enrollment.season_id = cleaned["season"].id
    enrollment.group_id = cleaned["group"].id
    enrollment.period_id = None if cleaned["modality"] == "temporada" else cleaned["period"].id
    enrollment.modality = cleaned["modality"]
    enrollment.shift = cleaned["shift"]
    enrollment.agreed_total_cents = cleaned["agreed_total_cents"]
    enrollment.notes = cleaned["notes"]
    enrollment.starts_on = cleaned["starts_on"]
    enrollment.ends_on = cleaned["ends_on"]


def _overlap(item: Enrollment, cleaned: dict) -> str | None:
    new_period = None if cleaned["modality"] == "temporada" else cleaned["period"]
    same_slot = (
        item.group_id == cleaned["group"].id
        and item.shift == cleaned["shift"]
        and item.modality == cleaned["modality"]
        and item.period_id == (None if new_period is None else new_period.id)
    )
    if item.modality == "temporada" or cleaned["modality"] == "temporada":
        prefix = "Posible duplicado" if same_slot else "Se superpone"
        return (
            f"{prefix}: la temporada completa cubre los meses de las otras inscripciones "
            f"({_slot(item)})."
        )
    if new_period is not None and item.period_id == new_period.id:
        if _dates_miss(item, cleaned):
            return None
        prefix = "Posible duplicado" if same_slot else "Se superpone"
        return f"{prefix} con {_slot(item)}."
    if _ranges_cross(item, cleaned):
        return f"Las fechas se cruzan con {_slot(item)}."
    return None


def _dates_miss(item: Enrollment, cleaned: dict) -> bool:
    if not (item.starts_on and item.ends_on and cleaned["starts_on"] and cleaned["ends_on"]):
        return False
    return item.ends_on < cleaned["starts_on"] or cleaned["ends_on"] < item.starts_on


def _ranges_cross(item: Enrollment, cleaned: dict) -> bool:
    if not (item.starts_on and item.ends_on and cleaned["starts_on"] and cleaned["ends_on"]):
        return False
    return not (item.ends_on < cleaned["starts_on"] or cleaned["ends_on"] < item.starts_on)


def _slot(item: Enrollment) -> str:
    shift = SHIFT_LABELS.get(item.shift, item.shift)
    modality = MODALITY_LABELS.get(item.modality, item.modality)
    if item.modality == "temporada" or item.period is None:
        when = "temporada completa"
    else:
        when = item.period.label
    dates = ""
    if item.starts_on and item.ends_on:
        dates = f", {format_date(item.starts_on)}–{format_date(item.ends_on)}"
    return f"{when} · {modality} · {shift}{dates}"
