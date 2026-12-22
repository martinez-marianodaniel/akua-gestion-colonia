"""Importaciones, celdas financieras y la preferencia visual del avatar."""

from __future__ import annotations

from sqlalchemy.engine import Connection


def upgrade(connection: Connection) -> None:
    columns = {row[1] for row in connection.exec_driver_sql("PRAGMA table_info(persons)").fetchall()}
    if "avatar_choice" not in columns:
        connection.exec_driver_sql(
            "ALTER TABLE persons ADD COLUMN avatar_choice TEXT NOT NULL DEFAULT ''"
        )
    connection.exec_driver_sql(
        """
        CREATE TABLE IF NOT EXISTS import_batches (
            id INTEGER PRIMARY KEY,
            created_at TEXT NOT NULL,
            applied_at TEXT,
            filename TEXT NOT NULL,
            fingerprint TEXT NOT NULL,
            byte_size INTEGER NOT NULL,
            status TEXT NOT NULL,
            backup_name TEXT NOT NULL DEFAULT '',
            summary_json TEXT NOT NULL DEFAULT '{}',
            result_json TEXT NOT NULL DEFAULT '{}'
        )
        """
    )
    connection.exec_driver_sql(
        """
        CREATE TABLE IF NOT EXISTS import_rows (
            id INTEGER PRIMARY KEY,
            batch_id INTEGER NOT NULL REFERENCES import_batches(id),
            sheet_name TEXT NOT NULL,
            excel_row INTEGER NOT NULL,
            group_code TEXT NOT NULL DEFAULT '',
            period_code TEXT NOT NULL DEFAULT '',
            category TEXT NOT NULL,
            decision TEXT NOT NULL DEFAULT 'pendiente',
            modality_choice TEXT NOT NULL DEFAULT '',
            cluster_key TEXT NOT NULL DEFAULT '',
            safe INTEGER NOT NULL DEFAULT 0,
            has_finance INTEGER NOT NULL DEFAULT 0,
            inscription_state TEXT NOT NULL DEFAULT '',
            chosen_person_id INTEGER REFERENCES persons(id),
            person_id INTEGER REFERENCES persons(id),
            enrollment_id INTEGER REFERENCES enrollments(id),
            proposed_json TEXT NOT NULL,
            baseline_json TEXT NOT NULL DEFAULT '{}',
            UNIQUE (batch_id, sheet_name, excel_row)
        )
        """
    )
    connection.exec_driver_sql(
        """
        CREATE TABLE IF NOT EXISTS import_links (
            id INTEGER PRIMARY KEY,
            source_key TEXT NOT NULL UNIQUE,
            person_id INTEGER NOT NULL REFERENCES persons(id),
            confirmed_at TEXT NOT NULL
        )
        """
    )
    connection.exec_driver_sql(
        """
        CREATE TABLE IF NOT EXISTS import_cells (
            id INTEGER PRIMARY KEY,
            batch_id INTEGER NOT NULL REFERENCES import_batches(id),
            row_id INTEGER NOT NULL REFERENCES import_rows(id),
            person_id INTEGER REFERENCES persons(id),
            enrollment_id INTEGER REFERENCES enrollments(id),
            field_code TEXT NOT NULL,
            sheet_name TEXT NOT NULL,
            excel_row INTEGER NOT NULL,
            column_letter TEXT NOT NULL,
            raw_text TEXT NOT NULL DEFAULT '',
            numeric_cents INTEGER,
            kind TEXT NOT NULL,
            status TEXT NOT NULL,
            payment_id INTEGER REFERENCES payments(id)
        )
        """
    )
    connection.exec_driver_sql(
        "CREATE INDEX IF NOT EXISTS ix_import_rows_batch ON import_rows (batch_id, category)"
    )
    connection.exec_driver_sql(
        "CREATE INDEX IF NOT EXISTS ix_import_cells_batch ON import_cells (batch_id, status)"
    )
