"""Bitácora de decisiones. Las respuestas anteriores permanecen intactas."""


def upgrade(connection):
    connection.exec_driver_sql("""CREATE TABLE IF NOT EXISTS response_reviews (
        id INTEGER PRIMARY KEY, response_id INTEGER NOT NULL REFERENCES responses(id),
        person_id INTEGER REFERENCES persons(id), action TEXT NOT NULL,
        old_values TEXT NOT NULL, new_values TEXT NOT NULL, decisions TEXT NOT NULL,
        reviewed_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP)""")
    connection.exec_driver_sql(
        """CREATE INDEX IF NOT EXISTS ix_review_answer ON response_reviews(response_id)"""
    )
    connection.exec_driver_sql("""CREATE TABLE IF NOT EXISTS group_ack (
        id INTEGER PRIMARY KEY, enrollment_id INTEGER NOT NULL REFERENCES enrollments(id),
        fingerprint TEXT NOT NULL, confirmed_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
        UNIQUE(enrollment_id, fingerprint))""")
