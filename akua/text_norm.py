"""Búsqueda sin depender de las tildes. El orden de la ñ queda para más adelante."""

from __future__ import annotations

import unicodedata


def fold(value: str) -> str:
    decomposed = unicodedata.normalize("NFD", value)
    return "".join(ch for ch in decomposed if unicodedata.category(ch) != "Mn").lower()


def compact_alnum(value: str) -> str:
    return "".join(ch for ch in fold(value) if ch.isalnum())


def person_search_text(last_name: str, first_name: str, dni: str | None) -> str:
    last = compact_alnum(last_name)
    first = compact_alnum(first_name)
    digits = "".join(ch for ch in (dni or "") if ch.isdigit())
    return f"{last}{first}{digits}{first}{last}"


def person_sort_name(last_name: str, first_name: str) -> str:
    return f"{compact_alnum(last_name)} {compact_alnum(first_name)}"


def query_search_text(value: str) -> str:
    return compact_alnum(value)[:80]


def guardian_search_text(
    full_name: str | None,
    dni: str | None = None,
    phone_1: str | None = None,
    phone_2: str | None = None,
    email: str | None = None,
) -> str:
    name = compact_alnum(full_name or "")
    digits = "".join(ch for ch in f"{dni or ''}{phone_1 or ''}{phone_2 or ''}" if ch.isdigit())
    mail = compact_alnum(email or "")
    return f"{name}{digits}{mail}"[:240]


def legajo_number(value: str) -> int | None:
    folded = fold(value or "").strip()
    digits = "".join(ch for ch in folded if ch.isdigit())
    letters = "".join(ch for ch in folded if ch.isalpha())
    if not digits or letters not in {"", "legajo"}:
        return None
    try:
        number = int(digits)
    except ValueError:
        return None
    if number < 1 or number > 1_000_000:
        return None
    return number


def person_label(last_name: str, first_name: str) -> str:
    last = (last_name or "").strip()
    first = (first_name or "").strip()
    if last and first and " " in last and last.casefold() == first.casefold():
        return last
    if last and first and first != "Sin nombre" and last != "Sin apellido":
        return f"{last}, {first}"
    return last or first or "Sin nombre"


def initials(first_name: str, last_name: str) -> str:
    words = [
        part
        for value in (first_name, last_name)
        for part in (value or "").split()
        if compact_alnum(part)
    ]

    def one(word: str) -> str:
        compact = compact_alnum(word)
        return compact[:1].upper() if compact else "·"

    if not words:
        return "··"
    if len(words) == 1:
        return one(words[0]) + "·"
    return one(words[0]) + one(words[1])
