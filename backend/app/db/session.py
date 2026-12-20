"""Database engine and session lifecycle helpers."""

from __future__ import annotations

from collections.abc import Generator
from pathlib import Path

from sqlalchemy import create_engine, event, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker

from backend.app.db.base import Base


def create_db_engine(database_url: str, *, statement_timeout_ms: int | None = None) -> Engine:
    """Create a SQLAlchemy engine configured for SQLite or PostgreSQL."""
    connect_args: dict[str, object] = {}
    if database_url.startswith("sqlite"):
        connect_args["check_same_thread"] = False
        # Ensure parent directory exists for file-backed SQLite DBs
        if database_url.startswith("sqlite:///") and not database_url.endswith(":memory:"):
            raw_path = database_url.removeprefix("sqlite:///")
            Path(raw_path).parent.mkdir(parents=True, exist_ok=True)

    engine = create_engine(
        database_url,
        connect_args=connect_args,
        pool_pre_ping=True,
    )

    if database_url.startswith("sqlite"):

        @event.listens_for(engine, "connect")
        def _enable_sqlite_fks(dbapi_conn, _connection_record) -> None:
            cursor = dbapi_conn.cursor()
            cursor.execute("PRAGMA foreign_keys=ON")
            cursor.close()

    elif statement_timeout_ms is not None:
        timeout_ms = int(statement_timeout_ms)

        @event.listens_for(engine, "connect")
        def _set_postgres_statement_timeout(dbapi_conn, _connection_record) -> None:
            cursor = dbapi_conn.cursor()
            cursor.execute(f"SET statement_timeout = {timeout_ms}")
            cursor.close()

    return engine


def create_session_factory(engine: Engine) -> sessionmaker[Session]:
    """Create a configured SQLAlchemy session factory."""
    return sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)


def install_audit_immutability_triggers(engine: Engine) -> None:
    """Install database triggers blocking UPDATE and DELETE on audit_events."""
    dialect = engine.dialect.name
    with engine.begin() as conn:
        if dialect == "sqlite":
            conn.execute(
                text(
                    """
                    CREATE TRIGGER IF NOT EXISTS trg_audit_events_prevent_update
                    BEFORE UPDATE ON audit_events
                    BEGIN
                        SELECT RAISE(ABORT, 'audit_events is append-only; updates are forbidden');
                    END;
                    """
                )
            )
            conn.execute(
                text(
                    """
                    CREATE TRIGGER IF NOT EXISTS trg_audit_events_prevent_delete
                    BEFORE DELETE ON audit_events
                    BEGIN
                        SELECT RAISE(ABORT, 'audit_events is append-only; deletes are forbidden');
                    END;
                    """
                )
            )
        elif dialect == "postgresql":
            conn.execute(
                text(
                    """
                    CREATE OR REPLACE FUNCTION prevent_audit_events_mutation()
                    RETURNS trigger AS $$
                    BEGIN
                        RAISE EXCEPTION 'audit_events is append-only; % operations are forbidden', TG_OP;
                    END;
                    $$ LANGUAGE plpgsql;
                    """
                )
            )
            conn.execute(
                text(
                    """
                    DO $$
                    BEGIN
                        IF NOT EXISTS (
                            SELECT 1 FROM pg_trigger
                            WHERE tgname = 'trg_audit_events_immutable'
                              AND tgrelid = 'audit_events'::regclass
                        ) THEN
                            CREATE TRIGGER trg_audit_events_immutable
                            BEFORE UPDATE OR DELETE ON audit_events
                            FOR EACH ROW EXECUTE FUNCTION prevent_audit_events_mutation();
                        END IF;
                    END;
                    $$;
                    """
                )
            )


def init_db(engine: Engine) -> None:
    """Create all ORM tables if they do not exist, enforce audit triggers, and seed default org."""
    import backend.app.db.models  # noqa: F401
    from backend.app.config_engine.defaults import ensure_default_organization

    Base.metadata.create_all(bind=engine)
    install_audit_immutability_triggers(engine)
    with Session(bind=engine) as db:
        ensure_default_organization(db)
        db.commit()


def yield_db_session(session_factory: sessionmaker[Session]) -> Generator[Session, None, None]:
    """Yield a transactional database session and ensure closure."""
    session = session_factory()
    try:
        yield session
    finally:
        session.close()
