"""The application's operations, read from its OpenAPI schema.

Not from ``app.routes``. Under FastAPI 0.165 a router added with
``include_router`` appears there as an opaque ``_IncludedRouter`` with no
``path`` or ``methods``, so a loop over ``app.routes`` that skips what it cannot
read silently skips the catalogue, analysis, duplicate, media and job routes:
forty of the API's forty-six operations. That is how the route-guard test came
to pass without looking at most of the API. The schema is the public view of the
same set and does not change shape with the framework's internals.
"""

from __future__ import annotations

import re
import warnings
from typing import Any

__all__ = ["concrete", "declared_operations"]

_VERBS = {"GET", "POST", "PUT", "PATCH", "DELETE"}


def declared_operations(app: Any) -> list[tuple[str, str]]:
    """Every ``(METHOD, path)`` the application serves, with the API prefix."""
    with warnings.catch_warnings():
        # FastAPI warns that `stream_file` is registered for GET and HEAD under
        # the same generated operation id. It is a real, if cosmetic, defect in
        # the OpenAPI document (reported, not fixed here) and pytest treats
        # warnings as errors, so it is silenced for this read only.
        warnings.filterwarnings("ignore", message="Duplicate Operation ID", category=UserWarning)
        paths = app.openapi()["paths"]

    return [
        (method.upper(), path)
        for path, item in paths.items()
        for method in item
        if method.upper() in _VERBS
    ]


def concrete(path: str) -> str:
    """A requestable URL for a templated path; the id need not exist."""
    return re.sub(r"\{[^}]+\}", "00000000-0000-0000-0000-000000000000", path)
