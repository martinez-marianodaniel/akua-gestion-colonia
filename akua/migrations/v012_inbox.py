"""Historial de invitaciones, revisiones y procedencia. Sin claves ni tokens."""


def upgrade(connection):
    run = connection.exec_driver_sql
    run("ALTER TABLE invitations ADD COLUMN prepared_at TEXT")
    run("ALTER TABLE invitations ADD COLUMN sent_at TEXT")
    run("ALTER TABLE invitations ADD COLUMN guardian_id INTEGER REFERENCES guardians(id)")
    run("ALTER TABLE responses ADD COLUMN previous_values TEXT")
    run("ALTER TABLE responses ADD COLUMN origin TEXT NOT NULL DEFAULT 'CSV'")
    run("ALTER TABLE responses ADD COLUMN content_hash TEXT")
    run("UPDATE responses SET content_hash=digest")
    run("CREATE INDEX response_content ON responses(season_id,content_hash)")
    run("""CREATE TABLE form_versions (
        season_id INTEGER NOT NULL REFERENCES seasons(id),
        form_id TEXT NOT NULL, remote_id TEXT NOT NULL,
        submitted TEXT NOT NULL, response_id INTEGER NOT NULL REFERENCES responses(id),
        PRIMARY KEY (season_id,form_id,remote_id,submitted))""")
    run("""CREATE TABLE form_checks (
        season_id INTEGER PRIMARY KEY REFERENCES seasons(id), form_id TEXT NOT NULL,
        checked_at TEXT NOT NULL)""")
