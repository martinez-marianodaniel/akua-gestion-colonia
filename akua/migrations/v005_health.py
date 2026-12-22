"""Fichas por temporada, documentos e instalación. No borra legajos ni pagos."""

from __future__ import annotations

from sqlalchemy import text
from sqlalchemy.engine import Connection


def upgrade(connection: Connection) -> None:
    connection.execute(text(_HEALTH))
    connection.execute(text(_REVISIONS))
    connection.execute(text(_DOCUMENTS))
    connection.execute(text(_INSTALLATION))
    connection.execute(text(_COPY_SHEETS))


_HEALTH = """
CREATE TABLE health_forms (
    id INTEGER PRIMARY KEY,
    person_id INTEGER NOT NULL REFERENCES persons(id) ON DELETE RESTRICT,
    season_id INTEGER NOT NULL REFERENCES seasons(id),
    delivery_status TEXT NOT NULL CHECK (delivery_status IN ('sin_informar', 'recibida', 'no_entregada')),
    coverage_status TEXT NOT NULL DEFAULT 'sin_informar' CHECK (coverage_status IN ('sin_informar', 'no_tiene', 'informada')),
    coverage_name TEXT NOT NULL DEFAULT '',
    coverage_number TEXT NOT NULL DEFAULT '',
    coverage_phone TEXT NOT NULL DEFAULT '',
    coverage_address TEXT NOT NULL DEFAULT '',
    conditions_json TEXT NOT NULL DEFAULT '{}',
    conditions_notes TEXT NOT NULL DEFAULT '',
    surgeries TEXT NOT NULL DEFAULT '',
    traumas TEXT NOT NULL DEFAULT '',
    fractures TEXT NOT NULL DEFAULT '',
    relevant_history TEXT NOT NULL DEFAULT '',
    history_notes TEXT NOT NULL DEFAULT '',
    allergies TEXT NOT NULL DEFAULT 'sin_informar' CHECK (allergies IN ('sin_informar', 'no', 'si')),
    allergy_detail TEXT NOT NULL DEFAULT '',
    allergy_avoidance TEXT NOT NULL DEFAULT '',
    coagulation TEXT NOT NULL DEFAULT 'sin_informar' CHECK (coagulation IN ('sin_informar', 'no', 'si')),
    medication TEXT NOT NULL DEFAULT 'sin_informar' CHECK (medication IN ('sin_informar', 'no', 'si')),
    medication_detail TEXT NOT NULL DEFAULT '',
    treatment TEXT NOT NULL DEFAULT 'sin_informar' CHECK (treatment IN ('sin_informar', 'no', 'si')),
    treatment_detail TEXT NOT NULL DEFAULT '',
    blood_group TEXT NOT NULL DEFAULT '',
    blood_rh TEXT NOT NULL DEFAULT '',
    vaccines TEXT NOT NULL DEFAULT 'sin_informar' CHECK (vaccines IN ('sin_informar', 'no', 'si')),
    missing_vaccines TEXT NOT NULL DEFAULT '',
    vaccine_notes TEXT NOT NULL DEFAULT '',
    signer_guardian_id INTEGER REFERENCES guardians(id) ON DELETE SET NULL,
    recorded_on TEXT,
    source TEXT NOT NULL DEFAULT 'carga_manual' CHECK (source IN ('sintetico', 'papel', 'carga_manual')),
    content_state TEXT NOT NULL DEFAULT 'sin_cargar' CHECK (content_state IN ('sin_cargar', 'parcial', 'cargada')),
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    UNIQUE (person_id, season_id)
)
"""

_REVISIONS = """
CREATE TABLE health_revisions (
    id INTEGER PRIMARY KEY,
    health_form_id INTEGER NOT NULL REFERENCES health_forms(id) ON DELETE RESTRICT,
    saved_at TEXT NOT NULL,
    snapshot TEXT NOT NULL
)
"""

_DOCUMENTS = """
CREATE TABLE documents (
    id INTEGER PRIMARY KEY,
    person_id INTEGER NOT NULL REFERENCES persons(id) ON DELETE RESTRICT,
    season_id INTEGER NOT NULL REFERENCES seasons(id),
    kind TEXT NOT NULL CHECK (kind IN ('ficha_firmada', 'certificado', 'autorizacion', 'otro')),
    description TEXT NOT NULL DEFAULT '',
    notes TEXT NOT NULL DEFAULT '',
    label TEXT NOT NULL DEFAULT '',
    stored_name TEXT NOT NULL UNIQUE,
    media_type TEXT NOT NULL,
    byte_size INTEGER NOT NULL CHECK (byte_size > 0),
    status TEXT NOT NULL DEFAULT 'activo' CHECK (status IN ('activo', 'retirado', 'reemplazado')),
    withdraw_reason TEXT NOT NULL DEFAULT '',
    replaced_by_id INTEGER,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
)
"""

_INSTALLATION = """
CREATE TABLE installations (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    profile TEXT NOT NULL CHECK (profile IN ('demostracion', 'produccion')),
    created_at TEXT NOT NULL
)
"""

_COPY_SHEETS = """
INSERT INTO health_forms (
    person_id, season_id, delivery_status, recorded_on, source, content_state,
    coverage_status, coverage_name, coverage_number, coverage_phone, coverage_address,
    conditions_json, conditions_notes, surgeries, traumas, fractures, relevant_history, history_notes,
    allergies, allergy_detail, allergy_avoidance, coagulation, medication, medication_detail,
    treatment, treatment_detail, blood_group, blood_rh, vaccines, missing_vaccines, vaccine_notes,
    created_at, updated_at
)
SELECT
    medical_sheets.person_id,
    (SELECT id FROM seasons WHERE is_current = 1 ORDER BY id LIMIT 1),
    medical_sheets.delivery_status,
    medical_sheets.recorded_on,
    medical_sheets.source,
    'sin_cargar',
    'sin_informar', '', '', '', '',
    '{}', '', '', '', '', '', '',
    'sin_informar', '', '', 'sin_informar', 'sin_informar', '',
    'sin_informar', '', '', '', 'sin_informar', '', '',
    COALESCE(medical_sheets.recorded_on, '2026-12-01') || 'T00:00:00',
    COALESCE(medical_sheets.recorded_on, '2026-12-01') || 'T00:00:00'
FROM medical_sheets
WHERE EXISTS (SELECT 1 FROM seasons WHERE is_current = 1)
"""
