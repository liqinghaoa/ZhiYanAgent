"""Explicit, synchronous SQLite engine and session construction."""

from __future__ import annotations

from collections.abc import Generator
from functools import lru_cache

from sqlalchemy import Engine, create_engine, event
from sqlalchemy.engine import URL, make_url
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import Settings, get_settings


def create_database_engine(database_url: str) -> Engine:
    """Create a SQLite engine without connecting or creating tables at import time."""
    url: URL = make_url(database_url)
    if url.get_backend_name() != "sqlite":
        raise ValueError("Only SQLite is supported by the current persistence baseline.")

    engine = create_engine(database_url, connect_args={"check_same_thread": False, "timeout": 5})

    @event.listens_for(engine, "connect")
    def configure_sqlite_connection(dbapi_connection: object, _connection_record: object) -> None:
        """SQLite 连接级配置：外键、WAL 日志、写冲突等待——多用户并发基线。"""
        cursor = dbapi_connection.cursor()  # type: ignore[union-attr]
        try:
            cursor.execute("PRAGMA foreign_keys=ON")
            # 多用户并发基线：WAL 允许"读不阻塞写、写不阻塞读"；busy_timeout 让写锁
            # 冲突等待 5 秒而非直接报 database is locked；synchronous=NORMAL 在 WAL
            # 下兼顾性能与崩溃安全。journal_mode=WAL 为数据库级持久设置，重复执行幂等。
            cursor.execute("PRAGMA journal_mode=WAL")
            cursor.execute("PRAGMA busy_timeout=5000")
            cursor.execute("PRAGMA synchronous=NORMAL")
        finally:
            cursor.close()

    return engine


def create_engine_from_settings(settings: Settings) -> Engine:
    """Create an engine from the already-loaded safe Settings object."""
    return create_database_engine(settings.database_url)


def create_session_factory(engine: Engine) -> sessionmaker[Session]:
    """Build a reusable synchronous Session factory for one engine."""
    return sessionmaker(bind=engine, class_=Session, expire_on_commit=False)


@lru_cache(maxsize=1)
def get_engine() -> Engine:
    """Lazily create the process-local engine when persistence is first requested."""
    return create_engine_from_settings(get_settings())


@lru_cache(maxsize=1)
def get_session_factory() -> sessionmaker[Session]:
    """Lazily create the process-local Session factory."""
    return create_session_factory(get_engine())


def get_session() -> Generator[Session, None, None]:
    """Future FastAPI dependency yielding one synchronous session per request."""
    with get_session_factory()() as session:
        yield session
