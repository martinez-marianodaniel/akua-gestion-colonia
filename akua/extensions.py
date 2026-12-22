"""Motor SQLAlchemy y sesión. SQLite con claves foráneas en cada conexión."""

from __future__ import annotations

from sqlalchemy import create_engine, event
from sqlalchemy.engine import Engine
from sqlalchemy.orm import DeclarativeBase, scoped_session, sessionmaker
from sqlalchemy.pool import NullPool

db_session = scoped_session(sessionmaker())
_engine: Engine | None = None


class Base(DeclarativeBase):
    pass


def init_engine(url: str) -> Engine:
    global _engine
    db_session.remove()
    if _engine is not None:
        _engine.dispose()
    engine = create_engine(
        url,
        connect_args={"check_same_thread": False},
        poolclass=NullPool,
        future=True,
        hide_parameters=True,
    )
    if url.startswith("sqlite"):
        event.listen(engine, "connect", _sqlite_pragmas)
        event.listen(engine, "begin", _sqlite_begin)
    db_session.configure(bind=engine)
    _engine = engine
    return engine


def get_engine() -> Engine:
    if _engine is None:
        raise RuntimeError("La base todavía no está inicializada.")
    return _engine


def dispose_engine() -> None:
    global _engine
    db_session.remove()
    if _engine is not None:
        _engine.dispose()
        _engine = None


def _sqlite_pragmas(dbapi_connection, _record) -> None:
    dbapi_connection.isolation_level = None
    cursor = dbapi_connection.cursor()
    cursor.execute("PRAGMA foreign_keys=ON")
    cursor.execute("PRAGMA busy_timeout=5000")
    cursor.close()


def _sqlite_begin(connection) -> None:
    connection.exec_driver_sql("BEGIN IMMEDIATE")
