"""Ampliar únicamente el CHECK del medio de pago de v018."""

from akua.migrations.v014_period_payments import rebuild


def upgrade(connection):
    sql = connection.exec_driver_sql
    schema = sql("SELECT sql FROM sqlite_master WHERE type='table' AND name='payments'").scalar_one()
    before = "method IN ('efectivo','mercado_pago')"
    after = "method IN ('efectivo','mercado_pago','debito','credito')"
    if schema.count(before) != 1:
        raise RuntimeError("No se reconoció la restricción de medios de pago de v018.")

    # El esquema efectivo conserva las excepciones históricas y los UNIQUE.
    # rebuild difiere las referencias entrantes, compara los datos y verifica las FK.
    fields = [row[1] for row in sql("PRAGMA table_info(payments)")]
    count = sql("SELECT count(*) FROM payments").scalar_one()
    objects = sql("""SELECT type, name, sql FROM sqlite_master WHERE tbl_name='payments'
                     AND type IN ('index','trigger') AND sql IS NOT NULL ORDER BY type, name""").all()
    rebuild(connection, fields, schema.replace(before, after))
    # v014 repone los dos índices estándar. Conservar también los demás objetos.
    for kind, name, definition in objects:
        current = sql("SELECT sql FROM sqlite_master WHERE type=? AND name=?", (kind, name)).scalar()
        if current is None:
            sql(definition)
        elif current != definition:
            raise RuntimeError("Cambió la definición de un índice de pagos.")
    if count != sql("SELECT count(*) FROM payments").scalar_one() or sql("PRAGMA integrity_check").all() != [("ok",)]:
        raise RuntimeError("No se pudo verificar la actualización de pagos a v019.")
