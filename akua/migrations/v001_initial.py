"""Esquema inicial de la versión 0.1. No editar: los cambios van en una revisión nueva."""

from __future__ import annotations

STATEMENTS: tuple[str, ...] = (
    """
    CREATE TABLE seasons (
        id INTEGER PRIMARY KEY,
        name TEXT NOT NULL,
        starts_on TEXT NOT NULL,
        ends_on TEXT NOT NULL,
        is_current INTEGER NOT NULL DEFAULT 0
    )
    """,
    """
    CREATE TABLE age_groups (
        id INTEGER PRIMARY KEY,
        code TEXT NOT NULL UNIQUE,
        label TEXT NOT NULL,
        sort_order INTEGER NOT NULL
    )
    """,
    """
    CREATE TABLE periods (
        id INTEGER PRIMARY KEY,
        season_id INTEGER NOT NULL REFERENCES seasons(id),
        code TEXT NOT NULL,
        label TEXT NOT NULL,
        starts_on TEXT NOT NULL,
        ends_on TEXT NOT NULL,
        sort_order INTEGER NOT NULL,
        UNIQUE (season_id, code)
    )
    """,
    """
    CREATE TABLE persons (
        id INTEGER PRIMARY KEY,
        first_name TEXT NOT NULL CHECK (length(trim(first_name)) > 0),
        last_name TEXT NOT NULL CHECK (length(trim(last_name)) > 0),
        dni TEXT,
        birth_date TEXT,
        notes TEXT NOT NULL DEFAULT '',
        has_example_photo INTEGER NOT NULL DEFAULT 0 CHECK (has_example_photo IN (0, 1)),
        search_text TEXT NOT NULL,
        sort_name TEXT NOT NULL,
        origin TEXT NOT NULL CHECK (origin IN ('sintetico', 'manual', 'importacion')),
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL
    )
    """,
    "CREATE INDEX ix_persons_sort ON persons (sort_name)",
    "CREATE INDEX ix_persons_dni ON persons (dni)",
    """
    CREATE TABLE guardians (
        id INTEGER PRIMARY KEY,
        person_id INTEGER NOT NULL REFERENCES persons(id) ON DELETE CASCADE,
        full_name TEXT NOT NULL CHECK (length(trim(full_name)) > 0),
        relationship TEXT NOT NULL CHECK (relationship IN ('madre', 'padre', 'tutora', 'tutor', 'otro')),
        phone_1 TEXT,
        phone_2 TEXT,
        is_primary INTEGER NOT NULL DEFAULT 0 CHECK (is_primary IN (0, 1))
    )
    """,
    "CREATE INDEX ix_guardians_person ON guardians (person_id)",
    """
    CREATE TABLE medical_sheets (
        id INTEGER PRIMARY KEY,
        person_id INTEGER NOT NULL UNIQUE REFERENCES persons(id) ON DELETE CASCADE,
        delivery_status TEXT NOT NULL CHECK (delivery_status IN ('sin_informar', 'recibida', 'no_entregada')),
        recorded_on TEXT,
        source TEXT NOT NULL CHECK (source IN ('sintetico', 'papel', 'carga_manual'))
    )
    """,
    """
    CREATE TABLE enrollments (
        id INTEGER PRIMARY KEY,
        person_id INTEGER NOT NULL REFERENCES persons(id) ON DELETE RESTRICT,
        season_id INTEGER NOT NULL REFERENCES seasons(id),
        group_id INTEGER NOT NULL REFERENCES age_groups(id),
        period_id INTEGER REFERENCES periods(id),
        modality TEXT NOT NULL CHECK (modality IN ('dia', 'semana', 'quincena', 'mes', 'temporada')),
        shift TEXT NOT NULL CHECK (shift IN ('manana', 'tarde', 'jornada')),
        agreed_total_cents INTEGER CHECK (agreed_total_cents IS NULL OR agreed_total_cents > 0),
        status TEXT NOT NULL CHECK (status IN ('activa', 'baja')),
        created_at TEXT NOT NULL,
        CHECK (
            (modality = 'temporada' AND period_id IS NULL)
            OR (modality <> 'temporada' AND period_id IS NOT NULL)
        )
    )
    """,
    "CREATE INDEX ix_enroll_person ON enrollments (person_id)",
    "CREATE INDEX ix_enroll_group ON enrollments (group_id)",
    "CREATE INDEX ix_enroll_period ON enrollments (period_id)",
    "CREATE INDEX ix_enroll_shift ON enrollments (shift)",
    """
    CREATE TABLE payments (
        id INTEGER PRIMARY KEY,
        enrollment_id INTEGER NOT NULL REFERENCES enrollments(id) ON DELETE RESTRICT,
        amount_cents INTEGER NOT NULL CHECK (amount_cents > 0),
        paid_on TEXT NOT NULL,
        concept TEXT NOT NULL CHECK (concept IN ('inscripcion', 'sena', 'otro')),
        method TEXT NOT NULL CHECK (method IN ('efectivo', 'mercado_pago')),
        notes TEXT NOT NULL DEFAULT '',
        status TEXT NOT NULL CHECK (status IN ('confirmado', 'anulado')),
        void_reason TEXT,
        created_at TEXT NOT NULL,
        CHECK (
            (status = 'confirmado' AND void_reason IS NULL)
            OR (status = 'anulado' AND void_reason IS NOT NULL AND length(trim(void_reason)) > 0)
        )
    )
    """,
    "CREATE INDEX ix_pay_enroll ON payments (enrollment_id)",
)


def upgrade(connection) -> None:
    for statement in STATEMENTS:
        connection.exec_driver_sql(statement)
