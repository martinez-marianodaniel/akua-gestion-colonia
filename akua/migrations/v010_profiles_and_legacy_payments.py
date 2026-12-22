"""Perfil de pruebas, pendientes únicos y pagos de la versión 0.3."""

from __future__ import annotations

import hashlib
from datetime import datetime, timezone

from sqlalchemy.engine import Connection


def upgrade(connection: Connection) -> None:
    connection.exec_driver_sql("PRAGMA foreign_keys=OFF")
    connection.exec_driver_sql(
        """
        CREATE TABLE installations_v010 (
            id INTEGER PRIMARY KEY CHECK (id = 1),
            profile TEXT NOT NULL CHECK (profile IN ('demostracion', 'produccion', 'pruebas')),
            created_at TEXT NOT NULL
        )
        """
    )
    connection.exec_driver_sql(
        """
        INSERT INTO installations_v010 (id, profile, created_at)
        SELECT id, profile, created_at FROM installations
        """
    )
    connection.exec_driver_sql("DROP TABLE installations")
    connection.exec_driver_sql("ALTER TABLE installations_v010 RENAME TO installations")
    connection.exec_driver_sql("PRAGMA foreign_keys=ON")
    columns = {row[1] for row in connection.exec_driver_sql("PRAGMA table_info(import_rows)").fetchall()}
    if "issue_key" not in columns:
        connection.exec_driver_sql(
            "ALTER TABLE import_rows ADD COLUMN issue_key TEXT NOT NULL DEFAULT ''"
        )
    connection.exec_driver_sql(
        "CREATE INDEX IF NOT EXISTS ix_import_rows_issue ON import_rows (issue_key, decision)"
    )
    _link_legacy_payments(connection)


def _link_legacy_payments(connection: Connection) -> None:
    payments = connection.exec_driver_sql(
        """
        SELECT id, client_key, amount_cents
        FROM payments
        WHERE client_key LIKE 'importacion-%' AND voided_at IS NULL
        """
    ).fetchall()
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    for payment_id, client_key, amount_cents in payments:
        suffix = str(client_key or "")[len("importacion-") :]
        if not suffix.isdigit():
            continue
        cell = connection.exec_driver_sql(
            """
            SELECT id, row_id, person_id, field_code, column_letter, raw_text, numeric_cents, kind, fact_id
            FROM import_cells WHERE id = ?
            """,
            (int(suffix),),
        ).first()
        if cell is None or cell[8]:
            continue
        row = connection.exec_driver_sql(
            "SELECT person_id, period_code, group_code FROM import_rows WHERE id = ?",
            (cell[1],),
        ).first()
        person_id = cell[2] or (row[0] if row else None)
        period = row[1] if row else ""
        group = row[2] if row else ""
        column = cell[4] or ""
        field_code = cell[3] or ""
        safe = bool(person_id and period and group and field_code and column and column != "?")
        if not safe:
            connection.exec_driver_sql(
                "UPDATE import_cells SET status = 'conflicto' WHERE id = ?",
                (cell[0],),
            )
            continue
        material = f"p|{person_id}|{period}|{group}|{field_code}|{column}"
        key = hashlib.sha256(material.encode()).hexdigest()
        existing = connection.exec_driver_sql(
            "SELECT id, payment_id FROM import_facts WHERE origin_key = ?",
            (key,),
        ).first()
        if existing is not None and existing[1] and existing[1] != payment_id:
            connection.exec_driver_sql(
                "UPDATE import_cells SET status = 'conflicto', origin_key = ?, fact_id = ? WHERE id = ?",
                (key, existing[0], cell[0]),
            )
            continue
        if existing is None:
            connection.exec_driver_sql(
                """
                INSERT INTO import_facts (
                    origin_key, person_id, period_code, group_code, field_code, column_letter,
                    raw_text, numeric_cents, kind, status, payment_id, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'reconciliado', ?, ?, ?)
                """,
                (
                    key,
                    person_id,
                    period,
                    group,
                    field_code,
                    column,
                    cell[5] or "",
                    cell[6] if cell[6] is not None else amount_cents,
                    cell[7] or "texto",
                    payment_id,
                    now,
                    now,
                ),
            )
            fact_id = connection.exec_driver_sql("SELECT last_insert_rowid()").scalar()
        else:
            fact_id = existing[0]
            connection.exec_driver_sql(
                """
                UPDATE import_facts
                SET status = 'reconciliado', payment_id = ?, person_id = ?, updated_at = ?
                WHERE id = ?
                """,
                (payment_id, person_id, now, fact_id),
            )
        connection.exec_driver_sql(
            """
            UPDATE import_cells
            SET status = 'reconciliado', origin_key = ?, fact_id = ?, payment_id = ?, person_id = ?
            WHERE id = ?
            """,
            (key, fact_id, payment_id, person_id, cell[0]),
        )
