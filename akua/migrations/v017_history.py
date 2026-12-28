"""Constancias históricas sin asiento de caja y conciliación explícita posterior."""
from akua.migrations.v014_period_payments import rebuild


def upgrade(connection):
    sql = connection.exec_driver_sql
    # Partir del esquema efectivamente migrado para conservar todas las restricciones de v016.
    schema = sql("SELECT sql FROM sqlite_master WHERE type='table' AND name='payments'").scalar_one()
    fields = [row[1] for row in sql("PRAGMA table_info(payments)")]
    anchor = "OR (concept='parcial'"
    if anchor not in schema:
        raise RuntimeError("Esquema de pagos incompatible con v017.")
    if "historico-%" not in schema:
        schema = schema.replace(anchor, """OR (concept IN ('sena','saldo') AND paid_on IS NULL
               AND method IS NULL AND client_key IS NOT NULL AND operation_key IS NOT NULL
               AND operation_key LIKE 'historico-%')
               OR (concept='parcial'""")
        rebuild(connection, fields, schema)
    sql("""CREATE TABLE IF NOT EXISTS historical_events (
        id INTEGER PRIMARY KEY,
        enrollment_id INTEGER NOT NULL REFERENCES enrollments(id),
        prior_id INTEGER UNIQUE REFERENCES historical_events(id),
        action TEXT NOT NULL CHECK(action IN ('confirmar','revertir','conciliar')),
        kind TEXT NOT NULL CHECK(kind IN ('completo','sena')),
        sources TEXT NOT NULL,
        reason TEXT NOT NULL,
        payment_id INTEGER REFERENCES payments(id),
        created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
        CHECK(action!='revertir' OR length(trim(reason))>0),
        CHECK((action='conciliar')=(payment_id IS NOT NULL))
    )""")
    sql("CREATE INDEX IF NOT EXISTS ix_historical_enrollment ON historical_events(enrollment_id,id)")
