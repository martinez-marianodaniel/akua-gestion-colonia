"""Catálogo inicial de temporada, grupos y períodos; no contiene participantes."""

from __future__ import annotations

from datetime import date

GROUPS: tuple[tuple[str, str, int], ...] = (
    ("g45", "4–5", 1),
    ("g67", "6–7", 2),
    ("g89", "8–9", 3),
    ("g1012", "10–11–12", 4),
)

PERIODS: tuple[tuple[str, str, date, date, int], ...] = (
    ("2026-12", "Diciembre 2026", date(2026, 12, 1), date(2026, 12, 31), 1),
    ("2027-01", "Enero 2027", date(2027, 1, 1), date(2027, 1, 31), 2),
    ("2027-02", "Febrero 2027", date(2027, 2, 1), date(2027, 2, 28), 3),
)

# Fechas provisorias hasta que AKUA confirme el rango publicado.
# Sigue pendiente la diferencia entre el 15/12/2026 y el 14/12/2026–26/02/2027.
SEASON = {
    "name": "Temporada 2026–2027",
    "starts_on": date(2026, 12, 1),
    "ends_on": date(2027, 2, 28),
}

