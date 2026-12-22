"""Importes en centavos y fechas como las escribe la operadora."""

from __future__ import annotations

from datetime import date


def format_ars(cents: int) -> str:
    sign = "-" if cents < 0 else ""
    value = abs(int(cents))
    pesos, centavos = divmod(value, 100)
    miles = f"{pesos:,}".replace(",", ".")
    return f"{sign}$ {miles},{centavos:02d}"


def format_date(value: date | None) -> str | None:
    if value is None:
        return None
    return value.strftime("%d/%m/%Y")


def age_label(born: date | None, today: date | None = None) -> str | None:
    if born is None:
        return None
    today = today or date.today()
    years = today.year - born.year - ((today.month, today.day) < (born.month, born.day))
    if years < 0:
        return None
    if years == 1:
        return "1 año"
    return f"{years} años"


def format_dni(dni: str | None) -> str:
    digits = "".join(ch for ch in (dni or "") if ch.isdigit())
    if not digits:
        return "Sin DNI"
    if len(digits) == 8:
        return f"{digits[0:2]}.{digits[2:5]}.{digits[5:8]}"
    if len(digits) == 7:
        return f"{digits[0]}.{digits[1:4]}.{digits[4:7]}"
    return digits
