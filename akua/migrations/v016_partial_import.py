"""Segundo pago mensual verificado junto con la seña y el saldo escrito."""
from akua.migrations.v014_period_payments import SCHEMA, rebuild


def upgrade(connection):
    columns = [row[1] for row in connection.exec_driver_sql("PRAGMA table_info(payments)")]
    fields = ("id enrollment_id amount_cents paid_on concept concept_detail method notes "
              "status void_reason voided_at client_key created_at account_snapshot period_id operation_key").split()
    if columns != fields:
        raise RuntimeError("La estructura de pagos cambió. Se conserva la base anterior.")
    schema = SCHEMA.replace("OR (concept='sena'", """OR (concept='parcial' AND period_id IS NOT NULL
                   AND client_key IS NOT NULL AND operation_key IS NOT NULL
                   AND operation_key LIKE 'excel-parcial-%')
               OR (concept='saldo' AND period_id IS NULL
                   AND client_key IS NOT NULL AND operation_key IS NOT NULL AND operation_key LIKE 'excel-temporada-%')
               OR (concept='sena'""")
    rebuild(connection, fields, schema)
    connection.exec_driver_sql("CREATE INDEX IF NOT EXISTS ix_import_cells_row ON import_cells(row_id)")
