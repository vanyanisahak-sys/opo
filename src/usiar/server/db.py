"""Database lifecycle and transaction-scoped sessions."""
from __future__ import annotations

from collections.abc import Iterator

from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker

from .config import Settings


def build_engine(settings: Settings) -> Engine:
    return create_engine(
        settings.database_url,
        pool_pre_ping=True,
        pool_size=10,
        max_overflow=20,
        pool_recycle=1800,
        pool_timeout=15,
        connect_args={"options": "-c timezone=utc"} if settings.database_url.startswith("postgresql") else {},
    )


def build_session_factory(engine: Engine) -> sessionmaker[Session]:
    return sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


def set_tenant_context(session: Session, tenant_id) -> None:
    """Apply PostgreSQL RLS context for the remainder of the current transaction."""
    session.execute(text("SELECT set_config('usiar.tenant_id', :tenant_id, true)"), {"tenant_id": str(tenant_id)})


def check_database(engine: Engine) -> None:
    with engine.connect() as connection:
        connection.execute(text("SELECT 1"))


def get_session(factory: sessionmaker[Session]) -> Iterator[Session]:
    session = factory()
    try:
        yield session
    finally:
        session.close()
