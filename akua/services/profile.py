"""Separa la base de demostración de una instalación de producción."""

from __future__ import annotations

import os
from datetime import datetime, timezone

from sqlalchemy.orm import Session

from akua.models import Installation


def is_demonstration(session: Session) -> bool:
    row = session.get(Installation, 1)
    if row is None:
        return True
    return row.profile != "produccion"


def current_profile(session: Session) -> str:
    row = session.get(Installation, 1)
    if row is None:
        return "demostracion"
    return row.profile


def profile_from_environment() -> str:
    raw = os.environ.get("AKUA_PROFILE", "").strip()
    if raw in {"produccion", "pruebas"}:
        return raw
    return "demostracion"


def ensure_profile_row(connection) -> None:
    found = connection.exec_driver_sql("SELECT profile FROM installations WHERE id = 1").first()
    if found is not None:
        return
    connection.exec_driver_sql(
        "INSERT INTO installations (id, profile, created_at) VALUES (1, ?, ?)",
        (
            profile_from_environment(),
            datetime.now(timezone.utc).isoformat(timespec="seconds"),
        ),
    )


def allows_demo_seed(session: Session) -> bool:
    return current_profile(session) == "demostracion"


def installation_conflict(session: Session) -> str | None:
    """Impide abrir una carpeta con un perfil distinto del que ya tiene."""

    try:
        stored = current_profile(session)
    except Exception:
        return None
    requested = profile_from_environment()
    if stored == requested:
        return None
    labels = {
        "produccion": "producción",
        "pruebas": "pruebas",
        "demostracion": "demostración",
    }
    stored_label = labels.get(stored, stored)
    asked_label = labels.get(requested, requested)
    return (
        f"Esta carpeta es de {stored_label} y se pidió abrirla como {asked_label}. "
        "No se convierte una instalación en la otra. Elegí otra carpeta con AKUA_DATA_DIR."
    )


def reset_allowed(profile: str | None, origins: set[str]) -> bool:
    if profile in {"produccion", "pruebas"}:
        return False
    return origins <= {"sintetico"}


def load_profile_code(connection) -> str | None:
    try:
        row = connection.execute("SELECT profile FROM installations WHERE id = 1").fetchone()
    except Exception:
        return None
    if row is None:
        return None
    return row[0]

