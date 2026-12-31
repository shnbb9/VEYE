"""Optional real-PostgreSQL fixture for pgvector tests.

Uses the local Docker database (the documented local-only credentials) and a
separate `veye_test` database so the development data is never touched.
Skips cleanly when PostgreSQL is not reachable."""

from __future__ import annotations

import os

import pytest
from sqlalchemy import create_engine, make_url, text
from sqlalchemy.orm import sessionmaker

from app.db.base import Base

PG_ADMIN_URL = os.environ.get("VEYE_TEST_PG_ADMIN_URL", "postgresql+psycopg://veye_local:veye_local_dev_only@127.0.0.1:5432/veye")
# On the same server, whatever VEYE_TEST_DATABASE_URL says: that is the suite's
# own database, a SQLite file for each part of a split run, and read here it
# made every one of these tests skip there (found 31 Dec 2026).
TEST_DATABASE = "veye_test" + os.environ.get("VEYE_TEST_PART", "").replace("-", "_")
PG_TEST_URL = make_url(PG_ADMIN_URL).set(database=TEST_DATABASE)
SOON = {"connect_timeout": 3}     # a server that is off is a skip, not minutes of waiting


def _ensure_test_database() -> None:
    admin = create_engine(PG_ADMIN_URL, isolation_level="AUTOCOMMIT", pool_pre_ping=True, connect_args=SOON)
    try:
        with admin.connect() as conn:
            exists = conn.execute(text("SELECT 1 FROM pg_database WHERE datname = :name"), {"name": TEST_DATABASE}).scalar()
            if not exists:
                conn.execute(text(f'CREATE DATABASE "{TEST_DATABASE}"'))
    finally:
        admin.dispose()


@pytest.fixture
def pg_sessionmaker():
    try:
        _ensure_test_database()
        engine = create_engine(PG_TEST_URL, pool_pre_ping=True, connect_args=SOON)
        with engine.connect() as conn:
            conn.execute(text("CREATE EXTENSION IF NOT EXISTS vector"))
            conn.commit()
    except Exception as exc:  # pragma: no cover - environment dependent
        pytest.skip(f"PostgreSQL with pgvector is not reachable for tests: {exc}")
    Base.metadata.drop_all(bind=engine)
    Base.metadata.create_all(bind=engine)
    try:
        yield sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    finally:
        Base.metadata.drop_all(bind=engine)
        engine.dispose()
