"""Declarative base, shared column types and naming conventions.

Two conventions here matter more than they look:

**Explicit constraint naming.** Without a naming convention, PostgreSQL invents
names for indexes and constraints, Alembic's autogenerate produces different
names than the database already has, and ``alembic check`` reports drift that
is not real. Worse, a later migration cannot reliably drop a constraint it
cannot name. The convention below makes every name derivable from the model, so
migrations stay reproducible — which ``CONTRIBUTING.md`` lists in the definition
of done.

**Timezone-aware timestamps everywhere.** ``TECHNICAL_ARCHITECTURE.md`` §4
requires UTC timestamps. A naive ``TIMESTAMP`` column silently loses the offset,
and in a system whose job is to decide which of two files is newer, that is a
data-integrity bug rather than a formatting preference. Ruff's ``DTZ`` rules
enforce the Python half; :data:`UtcDateTime` enforces the column half.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from sqlalchemy import DateTime, MetaData, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, mapped_column
from sqlalchemy.types import TypeDecorator

__all__ = [
    "NAMING_CONVENTION",
    "Base",
    "JsonDict",
    "UtcDateTime",
    "utc_now",
    "utcnow_column",
]

#: Deterministic names for every generated constraint and index.
#: ``column_0_N_name`` includes every column, so multi-column indexes get stable
#: names rather than being named after their first column alone.
NAMING_CONVENTION: dict[str, str] = {
    "ix": "ix_%(table_name)s_%(column_0_N_name)s",
    "uq": "uq_%(table_name)s_%(column_0_N_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}


class UtcDateTime(TypeDecorator[datetime]):
    """A ``TIMESTAMP WITH TIME ZONE`` column that refuses naive datetimes.

    PostgreSQL stores ``timestamptz`` in UTC and converts on the way out, but it
    will happily accept a naive datetime and interpret it in the session's
    timezone — so the same value means different instants depending on who wrote
    it. This type rejects naive values outright and normalises everything to UTC,
    so a comparison between two rows is always meaningful.
    """

    impl = DateTime(timezone=True)
    cache_ok = True

    def process_bind_param(self, value: datetime | None, _dialect: Any) -> datetime | None:
        if value is None:
            return None
        if value.tzinfo is None:
            raise ValueError(
                "Refusing to store a naive datetime. Use trackledger.persistence.utc_now() "
                "or an explicitly timezone-aware value; see UtcDateTime."
            )
        return value.astimezone(UTC)

    def process_result_value(self, value: datetime | None, _dialect: Any) -> datetime | None:
        if value is None:
            return None
        # psycopg returns an aware datetime for timestamptz; normalise the zone
        # so callers always see UTC rather than the session's timezone.
        if value.tzinfo is None:  # pragma: no cover - defensive
            return value.replace(tzinfo=UTC)
        return value.astimezone(UTC)


#: Variable-shaped structured data: job payloads, probe results, event detail.
#: JSONB rather than JSON, per ``TECHNICAL_ARCHITECTURE.md`` §4, so it is
#: queryable and indexable when later releases need that.
JsonDict = JSONB


def utc_now() -> datetime:
    """Return the current time as a timezone-aware UTC datetime."""
    return datetime.now(UTC)


def utcnow_column() -> Any:
    """Return a server-side default of ``now()`` for a timestamp column.

    Server-side rather than Python-side so that rows written by different
    processes — API, workers, migrations — are stamped by one clock. Comparing
    heartbeat freshness across containers is meaningless otherwise.
    """
    return text("now()")


class Base(DeclarativeBase):
    """Declarative base for every TrackLedger model."""

    metadata = MetaData(naming_convention=NAMING_CONVENTION)

    type_annotation_map = {  # noqa: RUF012 - SQLAlchemy reads this as a class attribute
        datetime: UtcDateTime,
        dict[str, Any]: JsonDict,
    }

    def __repr__(self) -> str:
        """A repr that names the primary key without dumping every column.

        Row data can include paths and payloads; keeping the default repr out of
        logs avoids leaking them by accident.
        """
        mapper = self.__class__.__mapper__
        keys = [column.key for column in mapper.primary_key if column.key is not None]
        identity = ", ".join(f"{key}={getattr(self, key, None)!r}" for key in keys)
        return f"<{self.__class__.__name__} {identity}>"


def pk_uuid_column() -> Any:
    """Primary key column factory for UUID identities.

    UUIDs rather than sequences, per ``TECHNICAL_ARCHITECTURE.md`` §4: identities
    must be stable and generated without a round trip to the database.
    """
    from uuid import uuid4

    from sqlalchemy import Uuid

    return mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
