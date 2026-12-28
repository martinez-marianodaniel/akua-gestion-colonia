"""Señas históricas sin fecha/medio y período de imputación independiente de la cuenta."""

from contextlib import closing
from pathlib import Path
import sqlite3
import uuid


def preserve_database(connection, revision=14):
    """Antes de actualizar una instalación, conservar también el esquema anterior."""
    path = connection.engine.url.database
    if not path or path == ":memory:":
        return
    folder = Path(path).parent / "respaldos"
    folder.mkdir(exist_ok=True)
    target = folder / f"antes-v{revision:03}-{uuid.uuid4().hex}.sqlite3"
    with closing(sqlite3.connect(path)) as source, closing(sqlite3.connect(target)) as copy:
        source.backup(copy)
        if copy.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
            raise RuntimeError("No se pudo verificar el respaldo previo a v014.")


def upgrade(connection):
    sql = connection.exec_driver_sql
    columns = [r[1] for r in sql("PRAGMA table_info(payments)")]
    if "period_id" in columns and "operation_key" in columns:
        return
    fields = ("id enrollment_id amount_cents paid_on concept concept_detail method notes "
              "status void_reason voided_at client_key created_at account_snapshot").split()
    if columns != fields:
        raise RuntimeError("Esquema de pagos inesperado. Se conserva la versión anterior.")
    rebuild(connection, fields, SCHEMA)


SCHEMA = """CREATE TABLE payments (
        id INTEGER PRIMARY KEY,
        enrollment_id INTEGER NOT NULL REFERENCES enrollments(id) ON DELETE RESTRICT,
        amount_cents INTEGER NOT NULL CHECK (amount_cents > 0),
        paid_on TEXT,
        concept TEXT NOT NULL CHECK (concept IN ('inscripcion','sena','parcial','cuota','saldo','otro')),
        concept_detail TEXT NOT NULL DEFAULT '',
        method TEXT CHECK (method IN ('efectivo','mercado_pago')),
        notes TEXT NOT NULL DEFAULT '',
        status TEXT NOT NULL CHECK (status IN ('confirmado','anulado')),
        void_reason TEXT, voided_at TEXT, client_key TEXT UNIQUE, created_at TEXT NOT NULL,
        account_snapshot TEXT,
        period_id INTEGER REFERENCES periods(id), operation_key TEXT,
        CHECK ((paid_on IS NOT NULL AND method IS NOT NULL)
               OR (concept='sena' AND period_id IS NOT NULL AND client_key IS NOT NULL)),
        CHECK ((status='confirmado' AND void_reason IS NULL)
               OR (status='anulado' AND void_reason IS NOT NULL AND length(trim(void_reason))>0))
    )"""


def rebuild(connection, fields, schema):
    sql = connection.exec_driver_sql
    # SQLite requiere reconstruir la tabla para admitir NULL. La copia y el
    # reemplazo se hacen en una sola transacción. Nunca se cambia un recibo.
    if not connection.connection.driver_connection.in_transaction:
        sql("BEGIN IMMEDIATE")
    sql("PRAGMA defer_foreign_keys=ON")
    sql("CREATE TEMP TABLE pagos_anteriores AS SELECT * FROM payments")
    sql("DROP TABLE payments")
    sql(schema)
    names = ",".join(fields)
    sql(f"INSERT INTO payments ({names}) SELECT * FROM pagos_anteriores")
    if (sql(f"SELECT * FROM pagos_anteriores EXCEPT SELECT {names} FROM payments").first()
            or sql("PRAGMA foreign_key_check").first()):
        raise RuntimeError("No se pudo verificar la migración de pagos.")
    sql("DROP TABLE pagos_anteriores")
    sql("CREATE INDEX ix_pay_enroll ON payments(enrollment_id)")
    sql("CREATE INDEX ix_pay_operation ON payments(operation_key)")
