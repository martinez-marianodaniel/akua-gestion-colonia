"""Tutores compartidos entre hermanos. Desvincular no borra al adulto."""

from __future__ import annotations

from sqlalchemy import select

from akua.models import Guardian, Person, PersonGuardian
from akua.text_norm import guardian_search_text


def linked_ids(person: Person) -> set[int]:
    return {link.guardian_id for link in person.guardian_links}


def other_kid_names(session, guardian_id: int, person_id: int) -> list[str]:
    rows = session.execute(
        select(Person.last_name, Person.first_name)
        .join(PersonGuardian, PersonGuardian.person_id == Person.id)
        .where(PersonGuardian.guardian_id == guardian_id, Person.id != person_id)
        .order_by(Person.sort_name, Person.id)
    ).all()
    return [f"{last}, {first}" for last, first in rows]


def search_unlinked(session, person: Person, query: str) -> list[Guardian]:
    folded = guardian_search_text(query)
    if len(folded) < 2:
        return []
    blocked = linked_ids(person)
    rows = session.scalars(
        select(Guardian)
        .where(Guardian.search_text.contains(folded, autoescape=True))
        .order_by(Guardian.full_name, Guardian.id)
        .limit(12)
    ).all()
    return [row for row in rows if row.id not in blocked]


def add_link(session, person: Person, cleaned: dict, *, guardian: Guardian | None = None) -> PersonGuardian:
    if guardian is None:
        guardian = Guardian(
            full_name=cleaned["full_name"],
            dni=cleaned.get("dni"),
            phone_1=cleaned["phone_1"],
            phone_2=cleaned["phone_2"],
            occupation=cleaned["occupation"],
            email=cleaned["email"],
            search_text=_search(cleaned),
        )
        session.add(guardian)
        session.flush()
    elif guardian.id in linked_ids(person):
        raise ValueError("ya vinculado")
    if cleaned.get("is_primary"):
        _clear_primary(person)
    link = PersonGuardian(
        person_id=person.id,
        guardian_id=guardian.id,
        kinship=cleaned["kinship"],
        is_primary=bool(cleaned.get("is_primary")),
    )
    session.add(link)
    session.flush()
    return link


def complete_missing_phone(guardian: Guardian, number: str) -> None:
    """Actualizar el dato compartido solo al vincular, tras confirmar el alcance."""
    if (guardian.phone_1 or "").strip() or (guardian.phone_2 or "").strip():
        raise ValueError("El tutor ya tiene teléfono.")
    guardian.phone_1 = number
    guardian.search_text = guardian_search_text(
        guardian.full_name, guardian.dni, number, guardian.phone_2, guardian.email
    )


def update_link(person: Person, guardian: Guardian, cleaned: dict) -> None:
    link = _link(person, guardian.id)
    guardian.full_name = cleaned["full_name"]
    guardian.dni = cleaned.get("dni")
    guardian.phone_1 = cleaned["phone_1"]
    guardian.phone_2 = cleaned["phone_2"]
    guardian.occupation = cleaned["occupation"]
    guardian.email = cleaned["email"]
    guardian.search_text = _search(cleaned)
    link.kinship = cleaned["kinship"]
    if cleaned.get("is_primary"):
        _clear_primary(person)
        link.is_primary = True
    else:
        link.is_primary = False


def unlink(session, person: Person, guardian_id: int) -> None:
    link = _link(person, guardian_id)
    session.delete(link)
    session.flush()


def _link(person: Person, guardian_id: int) -> PersonGuardian:
    for link in person.guardian_links:
        if link.guardian_id == guardian_id:
            return link
    raise LookupError(guardian_id)


def _search(cleaned: dict) -> str:
    return guardian_search_text(
        cleaned.get("full_name"),
        cleaned.get("dni"),
        cleaned.get("phone_1"),
        cleaned.get("phone_2"),
        cleaned.get("email"),
    )


def _clear_primary(person: Person) -> None:
    for link in person.guardian_links:
        link.is_primary = False
