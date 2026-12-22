"""Texto de búsqueda de los tutores. No borra adultos ni vínculos."""

from __future__ import annotations

from sqlalchemy import text
from sqlalchemy.engine import Connection

from akua.text_norm import guardian_search_text


def upgrade(connection: Connection) -> None:
    connection.execute(text("ALTER TABLE guardians ADD COLUMN search_text TEXT NOT NULL DEFAULT ''"))
    rows = connection.execute(
        text("SELECT id, full_name, dni, phone_1, phone_2, email FROM guardians")
    ).fetchall()
    for row in rows:
        connection.execute(
            text("UPDATE guardians SET search_text = :search_text WHERE id = :id"),
            {
                "id": row[0],
                "search_text": guardian_search_text(row[1], row[2], row[3], row[4], row[5]),
            },
        )
    connection.execute(text("CREATE INDEX IF NOT EXISTS ix_guardians_search ON guardians (search_text)"))
