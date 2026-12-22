"""Altas y cambios de chicos. El origen manual no se mezcla con la demostración."""

from __future__ import annotations

from datetime import datetime, timezone

from akua.models import MedicalSheet, Person
from akua.text_norm import person_search_text, person_sort_name


def blank_person_values() -> dict[str, str]:
    return {
        "first_name": "",
        "last_name": "",
        "dni": "",
        "birth_date": "",
        "address": "",
        "notes": "",
        "avatar_choice": "",
        "tutor_name": "",
        "tutor_kinship": "",
        "tutor_occupation": "",
        "tutor_phone": "",
        "tutor_phone_2": "",
        "tutor_email": "",
    }


def person_form_values(person: Person) -> dict[str, str]:
    values = blank_person_values()
    values.update(
        {
            "first_name": person.first_name,
            "last_name": person.last_name,
            "dni": person.dni or "",
            "birth_date": person.birth_date.isoformat() if person.birth_date else "",
            "address": person.address or "",
            "notes": person.notes or "",
            "avatar_choice": person.avatar_choice or "",
        }
    )
    return values


def posted_person_values(form) -> dict[str, str]:
    values = blank_person_values()
    for key in values:
        values[key] = form.get(key) or ""
    return values


def create_person(session, cleaned: dict) -> Person:
    now = datetime.now(timezone.utc)
    person = Person(
        first_name=cleaned["first_name"],
        last_name=cleaned["last_name"],
        dni=cleaned["dni"],
        birth_date=cleaned["birth_date"],
        address=cleaned["address"],
        notes=cleaned["notes"],
        has_example_photo=False,
        photo_kind="ninguna",
        avatar_choice=cleaned.get("avatar_choice") or "",
        record_status="activo",
        search_text=person_search_text(cleaned["last_name"], cleaned["first_name"], cleaned["dni"]),
        sort_name=person_sort_name(cleaned["last_name"], cleaned["first_name"]),
        origin="manual",
        created_at=now,
        updated_at=now,
    )
    session.add(person)
    session.flush()
    session.add(
        MedicalSheet(
            person_id=person.id,
            delivery_status="sin_informar",
            recorded_on=None,
            source="carga_manual",
        )
    )
    return person


def update_person(person: Person, cleaned: dict) -> None:
    person.first_name = cleaned["first_name"]
    person.last_name = cleaned["last_name"]
    person.dni = cleaned["dni"]
    person.birth_date = cleaned["birth_date"]
    person.address = cleaned["address"]
    person.notes = cleaned["notes"]
    if "avatar_choice" in cleaned:
        person.avatar_choice = cleaned["avatar_choice"]
    person.search_text = person_search_text(cleaned["last_name"], cleaned["first_name"], cleaned["dni"])
    person.sort_name = person_sort_name(cleaned["last_name"], cleaned["first_name"])
    person.updated_at = datetime.now(timezone.utc)


def set_record_status(person: Person, status: str) -> None:
    if status not in {"activo", "baja"}:
        raise ValueError(status)
    person.record_status = status
    person.updated_at = datetime.now(timezone.utc)
