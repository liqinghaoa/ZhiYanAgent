"""Single declarative base for future ORM models."""

from sqlalchemy.orm import DeclarativeBase


class Base(DeclarativeBase):
    """All future ProjectMemory ORM models must inherit from this base."""

