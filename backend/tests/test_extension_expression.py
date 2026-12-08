"""The catalogue's EXTENSION expression, pinned against PostgreSQL.

``EXTENSION`` is a regular expression inside ``substring()``, which is
PostgreSQL's own dialect. It was verified by hand once; these make an edit to it
fail rather than quietly change which files a format filter finds.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest
from sqlalchemy import String, literal, select
from sqlalchemy.sql.visitors import replacement_traverse

from trackledger.api.catalogue_routes import EXTENSION
from trackledger.persistence.catalogue import File

if TYPE_CHECKING:
    from sqlalchemy.engine import Engine
    from sqlalchemy.sql.elements import ClauseElement, ColumnElement

pytestmark = pytest.mark.integration


def _extension_of(engine: Engine, path: str) -> str | None:
    """Evaluate the production expression with a literal in place of the column."""

    def swap(element: ClauseElement) -> ClauseElement | None:
        if element is File.relative_path.__clause_element__():
            return literal(path, type_=String)
        return None

    expression: ColumnElement[str] = replacement_traverse(EXTENSION, {}, swap)  # type: ignore[call-overload]
    with engine.connect() as connection:
        result = connection.execute(select(expression)).scalar_one()
    return None if result is None else str(result)


@pytest.mark.parametrize(
    ("path", "expected"),
    [
        ("Artist/Album/01 Track.mp3", "mp3"),
        ("Artist/Album/01 Track.FLAC", "flac"),
        ("Artist/Album/01 Track.M4A", "m4a"),
        ("a/b/archive.tar.gz", "gz"),
        ("Mixes.2019/track", None),
        ("Mixes.2019/track.mp3", "mp3"),
        ("no-extension", None),
        (".hidden", "hidden"),
        ("trailing.", None),
    ],
)
def test_extension(migrated_engine: Engine, path: str, expected: str | None) -> None:
    assert _extension_of(migrated_engine, path) == expected
