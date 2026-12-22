"""Identidad persistente de los datos financieros importados."""

from __future__ import annotations

from sqlalchemy.engine import Connection


def upgrade(connection: Connection) -> None:
    connection.exec_driver_sql(
        """
        CREATE TABLE IF NOT EXISTS import_facts (
            id INTEGER PRIMARY KEY,
            origin_key TEXT NOT NULL UNIQUE,
            person_id INTEGER REFERENCES persons(id),
            period_code TEXT NOT NULL DEFAULT '',
            group_code TEXT NOT NULL DEFAULT '',
            field_code TEXT NOT NULL,
            column_letter TEXT NOT NULL,
            raw_text TEXT NOT NULL DEFAULT '',
            numeric_cents INTEGER,
            kind TEXT NOT NULL,
            status TEXT NOT NULL,
            payment_id INTEGER REFERENCES payments(id),
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        )
        """
    )
    connection.exec_driver_sql(
        """
        CREATE TABLE IF NOT EXISTS import_applies (
            id INTEGER PRIMARY KEY,
            batch_id INTEGER NOT NULL REFERENCES import_batches(id),
            applied_at TEXT NOT NULL,
            backup_name TEXT NOT NULL,
            result_json TEXT NOT NULL
        )
        """
    )
    columns = {row[1] for row in connection.exec_driver_sql("PRAGMA table_info(import_cells)").fetchall()}
    if "origin_key" not in columns:
        connection.exec_driver_sql(
            "ALTER TABLE import_cells ADD COLUMN origin_key TEXT NOT NULL DEFAULT ''"
        )
    if "fact_id" not in columns:
        connection.exec_driver_sql("ALTER TABLE import_cells ADD COLUMN fact_id INTEGER")
    connection.exec_driver_sql(
        "CREATE INDEX IF NOT EXISTS ix_import_facts_person ON import_facts (person_id, period_code, field_code)"
    )
    connection.exec_driver_sql(
        "CREATE INDEX IF NOT EXISTS ix_import_cells_fact ON import_cells (fact_id)"
    )
    connection.exec_driver_sql(
        "CREATE INDEX IF NOT EXISTS ix_import_applies_batch ON import_applies (batch_id)"
    )
