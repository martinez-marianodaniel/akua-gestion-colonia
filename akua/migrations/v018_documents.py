"""Permitir originales físicos y mantener la identidad de documentos y respaldos médicos."""
from akua.migrations.v005_health import _DOCUMENTS


def upgrade(connection):
    sql = connection.exec_driver_sql
    columns = [r[1] for r in sql("PRAGMA table_info(documents)")]
    if "physical" in columns:
        return
    expected = ("id person_id season_id kind description notes label stored_name media_type byte_size "
                "status withdraw_reason replaced_by_id created_at updated_at").split()
    if columns != expected:
        raise RuntimeError("Esquema de documentos inesperado.")

    # La v005 exigía archivo y tamaño positivo. Conservar las claves y todas las columnas previas.
    schema = _DOCUMENTS.replace("CREATE TABLE documents", "CREATE TABLE documents_new").replace(
        "stored_name TEXT NOT NULL UNIQUE", "stored_name TEXT UNIQUE"
    ).replace("media_type TEXT NOT NULL", "media_type TEXT").replace(
        "byte_size INTEGER NOT NULL CHECK (byte_size > 0)", """byte_size INTEGER,
    physical INTEGER NOT NULL DEFAULT 0 CHECK(physical IN (0,1)),
    received_on DATE,
    signer TEXT NOT NULL DEFAULT '',
    signature TEXT NOT NULL DEFAULT 'sin_informar' CHECK(signature IN ('sin_informar','pendiente','verificada')),
    attached_at DATETIME"""
    ).rstrip()
    schema = schema[:-1].rstrip() + """,
    CHECK ((physical=1 AND received_on IS NOT NULL AND stored_name IS NULL AND media_type IS NULL AND byte_size IS NULL)
           OR (stored_name IS NOT NULL AND media_type IS NOT NULL AND byte_size IS NOT NULL AND byte_size>0))
)"""
    sql("CREATE TEMP TABLE doc_support AS SELECT id,support_document_id FROM health_forms "
        "WHERE support_document_id IS NOT NULL")
    sql(schema)
    fields = ",".join(expected)
    sql(f"INSERT INTO documents_new ({fields}) SELECT {fields} FROM documents")
    if sql(f"SELECT {fields} FROM documents EXCEPT SELECT {fields} FROM documents_new").first():
        raise RuntimeError("La copia de documentos no coincide.")
    sql("UPDATE health_forms SET support_document_id=NULL WHERE support_document_id IS NOT NULL")
    sql("DROP TABLE documents")
    sql("ALTER TABLE documents_new RENAME TO documents")
    sql("CREATE INDEX ix_documents_person ON documents(person_id,season_id)")
    sql("UPDATE health_forms SET support_document_id=(SELECT support_document_id FROM doc_support "
        "WHERE id=health_forms.id) WHERE id IN (SELECT id FROM doc_support)")
    if (sql("SELECT * FROM doc_support EXCEPT SELECT id,support_document_id FROM health_forms").first()
            or sql("PRAGMA foreign_key_check").first()):
        raise RuntimeError("No se conservaron las referencias de documentos.")
    sql("DROP TABLE doc_support")
