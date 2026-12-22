"""Pagos con más conceptos, acuerdo en cero y recibos. Conserva las filas anteriores."""

from __future__ import annotations


def upgrade(connection) -> None:
    connection.exec_driver_sql(
        """
        CREATE TABLE enrollments_v4 (
            id INTEGER PRIMARY KEY,
            person_id INTEGER NOT NULL REFERENCES persons(id) ON DELETE RESTRICT,
            season_id INTEGER NOT NULL REFERENCES seasons(id),
            group_id INTEGER NOT NULL REFERENCES age_groups(id),
            period_id INTEGER REFERENCES periods(id),
            modality TEXT NOT NULL CHECK (modality IN ('dia', 'semana', 'quincena', 'mes', 'temporada')),
            shift TEXT NOT NULL CHECK (shift IN ('manana', 'tarde', 'jornada')),
            agreed_total_cents INTEGER CHECK (agreed_total_cents IS NULL OR agreed_total_cents >= 0),
            notes TEXT NOT NULL DEFAULT '',
            starts_on TEXT,
            ends_on TEXT,
            status TEXT NOT NULL CHECK (status IN ('activa', 'baja')),
            created_at TEXT NOT NULL,
            CHECK (
                (modality = 'temporada' AND period_id IS NULL)
                OR (modality <> 'temporada' AND period_id IS NOT NULL)
            )
        )
        """
    )
    connection.exec_driver_sql(
        """
        INSERT INTO enrollments_v4 (
            id, person_id, season_id, group_id, period_id, modality, shift,
            agreed_total_cents, notes, starts_on, ends_on, status, created_at
        )
        SELECT
            id, person_id, season_id, group_id, period_id, modality, shift,
            agreed_total_cents, notes, starts_on, ends_on, status, created_at
        FROM enrollments
        """
    )
    connection.exec_driver_sql(
        """
        CREATE TABLE payments_v4 (
            id INTEGER PRIMARY KEY,
            enrollment_id INTEGER NOT NULL REFERENCES enrollments_v4(id) ON DELETE RESTRICT,
            amount_cents INTEGER NOT NULL CHECK (amount_cents > 0),
            paid_on TEXT NOT NULL,
            concept TEXT NOT NULL CHECK (concept IN ('inscripcion', 'sena', 'parcial', 'cuota', 'saldo', 'otro')),
            concept_detail TEXT NOT NULL DEFAULT '',
            method TEXT NOT NULL CHECK (method IN ('efectivo', 'mercado_pago')),
            notes TEXT NOT NULL DEFAULT '',
            status TEXT NOT NULL CHECK (status IN ('confirmado', 'anulado')),
            void_reason TEXT,
            voided_at TEXT,
            client_key TEXT UNIQUE,
            created_at TEXT NOT NULL,
            CHECK (
                (status = 'confirmado' AND void_reason IS NULL)
                OR (status = 'anulado' AND void_reason IS NOT NULL AND length(trim(void_reason)) > 0)
            )
        )
        """
    )
    connection.exec_driver_sql(
        """
        INSERT INTO payments_v4 (
            id, enrollment_id, amount_cents, paid_on, concept, concept_detail, method,
            notes, status, void_reason, voided_at, client_key, created_at
        )
        SELECT
            id, enrollment_id, amount_cents, paid_on, concept, '', method,
            notes, status, void_reason,
            CASE WHEN status = 'anulado' THEN created_at ELSE NULL END,
            NULL, created_at
        FROM payments
        """
    )
    connection.exec_driver_sql("DROP INDEX IF EXISTS ix_pay_enroll")
    connection.exec_driver_sql("DROP TABLE payments")
    connection.exec_driver_sql("DROP INDEX IF EXISTS ix_enroll_person")
    connection.exec_driver_sql("DROP INDEX IF EXISTS ix_enroll_group")
    connection.exec_driver_sql("DROP INDEX IF EXISTS ix_enroll_period")
    connection.exec_driver_sql("DROP INDEX IF EXISTS ix_enroll_shift")
    connection.exec_driver_sql("DROP TABLE enrollments")
    connection.exec_driver_sql("ALTER TABLE enrollments_v4 RENAME TO enrollments")
    connection.exec_driver_sql("ALTER TABLE payments_v4 RENAME TO payments")
    connection.exec_driver_sql("CREATE INDEX ix_enroll_person ON enrollments (person_id)")
    connection.exec_driver_sql("CREATE INDEX ix_enroll_group ON enrollments (group_id)")
    connection.exec_driver_sql("CREATE INDEX ix_enroll_period ON enrollments (period_id)")
    connection.exec_driver_sql("CREATE INDEX ix_enroll_shift ON enrollments (shift)")
    connection.exec_driver_sql("CREATE INDEX ix_pay_enroll ON payments (enrollment_id)")
    connection.exec_driver_sql(
        """
        CREATE TABLE receipts (
            id INTEGER PRIMARY KEY,
            payment_id INTEGER NOT NULL UNIQUE REFERENCES payments(id) ON DELETE RESTRICT,
            number INTEGER NOT NULL UNIQUE,
            issued_at TEXT NOT NULL,
            snapshot TEXT NOT NULL
        )
        """
    )
    connection.exec_driver_sql(
        """
        CREATE TABLE receipt_counters (
            id INTEGER PRIMARY KEY CHECK (id = 1),
            next_number INTEGER NOT NULL
        )
        """
    )
    connection.exec_driver_sql(
        "INSERT INTO receipt_counters (id, next_number) VALUES (1, 1)"
    )
