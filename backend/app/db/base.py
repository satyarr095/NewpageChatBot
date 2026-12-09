"""Declarative base with a deterministic constraint naming convention."""

from __future__ import annotations

from sqlalchemy import MetaData
from sqlalchemy.orm import DeclarativeBase

#: Without an explicit convention, Postgres auto-names constraints and Alembic
#: autogenerate emits ``op.drop_constraint(None, ...)``, which breaks the
#: downgrade path. This must be set before the first migration -- retrofitting
#: it means renaming every constraint in a follow-up migration.
NAMING_CONVENTION = {
    "ix": "ix_%(table_name)s_%(column_0_N_name)s",
    "uq": "uq_%(table_name)s_%(column_0_N_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}


class Base(DeclarativeBase):
    metadata = MetaData(naming_convention=NAMING_CONVENTION)
