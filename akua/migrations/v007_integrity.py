"""Instantánea del pago y recepción de la ficha. No inventa saldos ni borra historial."""

from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy.engine import Connection


def upgrade(connection: Connection) -> None:
    payment_columns = {row[1] for row in connection.exec_driver_sql("PRAGMA table_info(payments)").fetchall()}
    if "account_snapshot" not in payment_columns:
        connection.exec_driver_sql("ALTER TABLE payments ADD COLUMN account_snapshot TEXT")
    health_columns = {row[1] for row in connection.exec_driver_sql("PRAGMA table_info(health_forms)").fetchall()}
    if "reception_kind" not in health_columns:
        connection.exec_driver_sql(
            "ALTER TABLE health_forms ADD COLUMN reception_kind TEXT NOT NULL DEFAULT ''"
        )
    if "support_document_id" not in health_columns:
        connection.exec_driver_sql(
            "ALTER TABLE health_forms ADD COLUMN support_document_id INTEGER REFERENCES documents(id)"
        )
    _attach_orphan_sheets(connection)


def _attach_orphan_sheets(connection: Connection) -> None:
    """Si hay una sola temporada, el estado viejo sin ficha pertenece a esa temporada.

    Con más de una temporada no se adivina cuál corresponde y el registro queda para revisión.
    """

    seasons = connection.exec_driver_sql("SELECT id FROM seasons").fetchall()
    if len(seasons) != 1:
        return
    stamp = datetime.now(timezone.utc).isoformat(timespec="seconds")
    connection.exec_driver_sql(
        """
        INSERT INTO health_forms (
            person_id, season_id, delivery_status, recorded_on, source, content_state,
            created_at, updated_at
        )
        SELECT
            medical_sheets.person_id,
            ?,
            medical_sheets.delivery_status,
            medical_sheets.recorded_on,
            CASE
                WHEN medical_sheets.source IN ('sintetico', 'papel', 'carga_manual') THEN medical_sheets.source
                ELSE 'carga_manual'
            END,
            'sin_cargar',
            ?,
            ?
        FROM medical_sheets
        WHERE NOT EXISTS (
            SELECT 1 FROM health_forms WHERE health_forms.person_id = medical_sheets.person_id
        )
        """,
        (seasons[0][0], stamp, stamp),
    )
