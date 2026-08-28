"""Alembic environment using the application's single declarative base."""

from logging.config import fileConfig

from alembic import context
from sqlalchemy import pool

from app.core.config import Settings, get_settings
from app.persistence.base import Base
from app.persistence.database import create_engine_from_settings
from app.persistence import models  # noqa: F401


config = context.config

if config.config_file_name is not None:
    fileConfig(config.config_file_name)

target_metadata = Base.metadata


def runtime_settings() -> Settings:
    """Use an explicitly supplied Settings object for isolated migration tests."""
    configured_settings = config.attributes.get("settings")
    if isinstance(configured_settings, Settings):
        return configured_settings
    return get_settings()


def run_migrations_offline() -> None:
    """Run migrations without creating an Engine."""
    context.configure(
        url=runtime_settings().database_url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
    )

    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    """Run migrations through an explicit SQLite connection."""
    connectable = create_engine_from_settings(runtime_settings())
    try:
        with connectable.connect() as connection:
            context.configure(connection=connection, target_metadata=target_metadata)

            with context.begin_transaction():
                context.run_migrations()
    finally:
        connectable.dispose()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
