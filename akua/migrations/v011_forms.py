def upgrade(connection):
    connection.exec_driver_sql("""
        CREATE TABLE invitations (
          code TEXT PRIMARY KEY, person_id INTEGER NOT NULL REFERENCES persons(id),
          season_id INTEGER NOT NULL REFERENCES seasons(id), UNIQUE(person_id, season_id)
        )""")
    connection.exec_driver_sql("""
        CREATE TABLE responses (
          id INTEGER PRIMARY KEY, season_id INTEGER NOT NULL REFERENCES seasons(id),
          digest TEXT NOT NULL, payload TEXT NOT NULL, state TEXT NOT NULL DEFAULT 'pendiente',
          person_id INTEGER REFERENCES persons(id), received_at TEXT DEFAULT CURRENT_TIMESTAMP,
          reviewed_at TEXT, selected TEXT, UNIQUE(season_id,digest)
        )""")
