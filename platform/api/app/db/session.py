from collections.abc import Generator

from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import settings


def engine_options(url: str, config=settings) -> dict:
    """Pool and timeout settings for the URL's dialect.

    SQLite (the test suite) keeps SQLAlchemy's own pool. PostgreSQL gets an
    explicit pool, a bounded wait for a free connection, recycled connections
    (Cloud SQL closes idle ones), and server-side statement, lock and
    idle-in-transaction ceilings so no request can hold a connection forever.
    """
    if url.startswith("sqlite"):
        return {"pool_pre_ping": True, "connect_args": {"check_same_thread": False}}
    options = {
        "pool_pre_ping": True,
        "pool_size": max(1, config.db_pool_size),
        "max_overflow": max(0, config.db_max_overflow),
        "pool_timeout": max(1, config.db_pool_timeout_seconds),
        "pool_recycle": 1800,
    }
    if url.startswith("postgresql"):
        server = (f"-c statement_timeout={int(config.db_statement_timeout_ms)} "
                  f"-c lock_timeout={int(config.db_lock_timeout_ms)} "
                  "-c idle_in_transaction_session_timeout=60000")
        options["connect_args"] = {"connect_timeout": 5, "options": server}
    return options


engine = create_engine(settings.database_url, **engine_options(settings.database_url))
SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


def get_db() -> Generator[Session, None, None]:
    with SessionLocal() as session:
        yield session
