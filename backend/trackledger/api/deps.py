"""Request-scoped dependencies.

**These must live at module level.** This package uses
``from __future__ import annotations``, so annotations are strings and FastAPI
resolves them against the *module* namespace. A dependency alias defined inside
a factory function is invisible at that point, and FastAPI silently falls back
to treating the parameter as a query parameter — which is exactly the bug a
smoke test caught here: ``POST /system/jobs/synthetic`` rejected every request
with "query.session: Field required".

The session factory is read from ``app.state`` rather than captured in a
closure, which is what keeps these module-level and still per-application.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Annotated

from fastapi import Depends, Request
from sqlalchemy.orm import Session

from trackledger.api.auth import Session as Session_
from trackledger.api.auth import SessionManager
from trackledger.config import Settings

if TYPE_CHECKING:
    from collections.abc import Iterator

__all__ = ["OwnerDep", "SessionDep", "SettingsDep", "get_session", "get_settings", "require_owner"]


def get_session(request: Request) -> Iterator[Session]:
    """Yield a database session for the duration of one request."""
    factory = request.app.state.session_factory
    session: Session = factory()
    try:
        yield session
    finally:
        session.close()


SessionDep = Annotated[Session, Depends(get_session)]


def get_settings(request: Request) -> Settings:
    """The settings this application was created with.

    From ``app.state`` rather than the process-wide cache, and the difference
    matters. The cached loader reads the environment, which is correct for a
    worker or the CLI and wrong for a request handler: the application already
    holds validated settings, and a route that reloads them answers a different
    question — "what does the environment say now?" — which under test is
    "nothing", and in production could differ from what the app was built with.
    """
    settings: Settings = request.app.state.settings
    return settings


SettingsDep = Annotated["Settings", Depends(get_settings)]


def require_owner(request: Request) -> Session_:
    """Require an authenticated owner session.

    ``PRD.md`` §8.2 requires protecting catalogue, artwork, settings and job
    data as well as state-changing endpoints — so this guards reads too, not
    only mutations.
    """
    from fastapi import HTTPException, status

    from trackledger.api.auth import SESSION_COOKIE

    manager: SessionManager = request.app.state.sessions
    session: Session_ | None = manager.validate(request.cookies.get(SESSION_COOKIE))
    if session is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication required.",
            headers={"WWW-Authenticate": "Cookie"},
        )
    return session


OwnerDep = Annotated["Session_", Depends(require_owner)]
