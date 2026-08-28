"""Offline tests for the synchronous SQLite persistence infrastructure."""

from __future__ import annotations

from pathlib import Path

from alembic.config import Config
from sqlalchemy import text

from app.persistence.base import Base
from app.persistence.database import create_database_engine, create_session_factory


PROJECT_ROOT = Path(__file__).resolve().parents[2]


def temporary_sqlite_url(tmp_path: Path) -> str:
    return f"sqlite:///{(tmp_path / 'persistence_test.db').as_posix()}"


def test_sqlite_engine_executes_query_and_enforces_foreign_keys(tmp_path: Path) -> None:
    engine = create_database_engine(temporary_sqlite_url(tmp_path))
    try:
        with engine.connect() as connection:
            assert connection.execute(text("SELECT 1")).scalar_one() == 1
            assert connection.execute(text("PRAGMA foreign_keys")).scalar_one() == 1
    finally:
        engine.dispose()


def test_session_factory_creates_and_closes_a_session(tmp_path: Path) -> None:
    engine = create_database_engine(temporary_sqlite_url(tmp_path))
    try:
        session = create_session_factory(engine)()
        try:
            assert session.execute(text("SELECT 1")).scalar_one() == 1
        finally:
            session.close()
    finally:
        engine.dispose()


def test_base_metadata_contains_no_projectmemory_business_tables() -> None:
    assert Base.metadata.tables == {}


def test_alembic_config_loads_and_uses_the_single_base_metadata() -> None:
    config = Config(str(PROJECT_ROOT / "alembic.ini"))
    environment_source = (PROJECT_ROOT / "migrations" / "env.py").read_text(encoding="utf-8")

    assert config.get_main_option("script_location") == "migrations"
    assert "target_metadata = Base.metadata" in environment_source
    assert Base.metadata.tables == {}
