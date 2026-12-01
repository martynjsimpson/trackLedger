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

if TYPE_CHECKING:
    from collections.abc import Iterator

__all__ = ["OwnerDep", "SessionDep", "get_session", "require_owner"]


def get_session(request: Request) -> Iterator[Session]:
    """Yield a database session for the duration of one request."""
    factory = request.app.state.session_factory
    session: Session = factory()
    try:
        yield session
    finally:
        session.close()


SessionDep = Annotated[Session, Depends(get_session)]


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
