"""Coincidencias posibles. Nunca fusiona sola."""

from __future__ import annotations

from sqlalchemy import select

from akua.models import Guardian, Person, PersonGuardian
from akua.text_norm import compact_alnum, person_label


def phone_key(value: str | None) -> str:
    digits = "".join(ch for ch in (value or "") if ch.isdigit())
    if len(digits) < 6:
        return ""
    return digits[-8:]


def name_key(first_name: str, last_name: str) -> tuple[str, str]:
    return tuple(sorted((compact_alnum(first_name), compact_alnum(last_name))))


def find_guardian_by_dni(session, digits: str | None, *, exclude_id: int | None = None) -> Guardian | None:
    if not digits:
        return None
    rows = session.scalars(select(Guardian).order_by(Guardian.id)).all()
    for guardian in rows:
        if exclude_id is not None and guardian.id == exclude_id:
            continue
        own = "".join(ch for ch in (guardian.dni or "") if ch.isdigit())
        if own and own == digits:
            return guardian
    return None


def find_dni_owner(session, digits: str | None, *, exclude_id: int | None = None) -> int | None:
    if not digits:
        return None
    people = session.execute(select(Person.id, Person.dni)).all()
    for row in people:
        if exclude_id is not None and row.id == exclude_id:
            continue
        own = "".join(ch for ch in (row.dni or "") if ch.isdigit())
        if own and own == digits:
            return row.id
    return None


def find_people(session, cleaned: dict, *, exclude_id: int | None = None, extra_phones: list[str | None] | None = None) -> list[dict]:
    target_name = name_key(cleaned["first_name"], cleaned["last_name"])
    target_dni = cleaned.get("dni") or ""
    phones = {phone_key(value) for value in (extra_phones or [])}
    phones.discard("")
    people = session.execute(
        select(
            Person.id,
            Person.first_name,
            Person.last_name,
            Person.dni,
            Person.phone,
            Person.phone_alt,
        )
    ).all()
    guardian_phones = _phones_by_person(session)
    found: list[dict] = []
    for row in people:
        if exclude_id is not None and row.id == exclude_id:
            continue
        reasons: list[str] = []
        if target_dni and row.dni and target_dni == "".join(ch for ch in row.dni if ch.isdigit()):
            reasons.append("mismo DNI")
        if target_name == name_key(row.first_name, row.last_name) and all(target_name):
            reasons.append("mismo nombre y apellido")
        own = {phone_key(row.phone), phone_key(row.phone_alt)}
        own.update(guardian_phones.get(row.id, set()))
        own.discard("")
        if phones and own and phones & own:
            reasons.append("teléfono parecido")
        if reasons:
            found.append(
                {
                    "id": row.id,
                    "display_name": person_label(row.last_name, row.first_name),
                    "reason": ", ".join(reasons),
                }
            )
    found.sort(key=lambda item: item["display_name"])
    return found


def find_guardians(session, full_name: str, phones: list[str | None], *, exclude_ids: set[int] | None = None) -> list[dict]:
    target = compact_alnum(full_name)
    wanted = {phone_key(phone) for phone in phones}
    wanted.discard("")
    rows = session.scalars(select(Guardian).order_by(Guardian.full_name, Guardian.id)).all()
    found: list[dict] = []
    blocked = exclude_ids or set()
    for guardian in rows:
        if guardian.id in blocked:
            continue
        reasons: list[str] = []
        if target and target == compact_alnum(guardian.full_name):
            reasons.append("mismo nombre")
        own = {phone_key(guardian.phone_1), phone_key(guardian.phone_2)}
        own.discard("")
        if wanted and own and wanted & own:
            reasons.append("teléfono parecido")
        if reasons:
            found.append(
                {
                    "id": guardian.id,
                    "full_name": guardian.full_name,
                    "phone": guardian.phone_1 or guardian.phone_2 or "Sin informar",
                    "reason": ", ".join(reasons),
                }
            )
    return found


def _phones_by_person(session) -> dict[int, set[str]]:
    rows = session.execute(
        select(PersonGuardian.person_id, Guardian.phone_1, Guardian.phone_2).join(
            Guardian, Guardian.id == PersonGuardian.guardian_id
        )
    ).all()
    grouped: dict[int, set[str]] = {}
    for person_id, phone_1, phone_2 in rows:
        bucket = grouped.setdefault(person_id, set())
        for phone in (phone_1, phone_2):
            key = phone_key(phone)
            if key:
                bucket.add(key)
    return grouped
