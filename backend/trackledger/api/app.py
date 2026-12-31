"""FastAPI application.

Release 0.1 exposes health, readiness, a genuine system-status report, and the
ability to run a synthetic background job. **No endpoint here mutates the
filesystem**, and none reads the music library's contents.

Endpoints are declared ``def`` rather than ``async def`` so they run in
Starlette's threadpool, which is what makes synchronous SQLAlchemy safe here —
see ``docs/adr/0006-synchronous-database-access.md``.

There is no authentication in release 0.1 (it arrives in 0.2). The deployment
guidance is therefore a trusted private network or an authenticating reverse
proxy, and every response is written on the assumption it may be read by anyone
who can reach the port: no credentials, no host paths, no environment dumps.
"""

from __future__ import annotations

import uuid
from typing import TYPE_CHECKING, Annotated, Any

from fastapi import FastAPI, HTTPException, Request, Response, status
from fastapi.responses import JSONResponse
from psycopg.errors import QueryCanceled
from pydantic import BaseModel, Field
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from trackledger.__about__ import __version__
from trackledger.api.admission import (
    LIBRARY_OPERATIONS,
    admission_lock,
    pending_job,
    refuse_if_busy,
)
from trackledger.api.analysis_routes import analysis_router
from trackledger.api.artist_routes import artist_router
from trackledger.api.audio_routes import ALREADY_MEASURING, audio_router
from trackledger.api.auth import (
    SESSION_COOKIE,
    AuthenticationError,
    SessionManager,
    owner_password_hash,
)
from trackledger.api.batch_routes import batch_router
from trackledger.api.catalogue_routes import catalogue_router
from trackledger.api.decision_routes import decision_router
from trackledger.api.deps import OwnerDep, SessionDep
from trackledger.api.duplicate_routes import duplicate_router
from trackledger.api.job_table import describe_failure, library_root
from trackledger.api.job_table import router as job_table_router
from trackledger.api.media_routes import media_router
from trackledger.api.metadata_routes import lookup_refusal, metadata_router
from trackledger.api.naming_routes import naming_router
from trackledger.api.planning_routes import planning_router
from trackledger.api.status import assemble_status
from trackledger.api.workspace_routes import workspace_router
from trackledger.enrichment.results import REPLACED, replaced
from trackledger.jobs import queue
from trackledger.logging import bind_context, clear_context, get_logger
from trackledger.persistence.engine import STATEMENT_TIMEOUT_MS, create_database_engine, ping
from trackledger.persistence.models import WORKER_POOLS, Job, JobEvent, JobKind
from trackledger.redaction import public_error

if TYPE_CHECKING:
    from collections.abc import Callable

    from sqlalchemy.engine import Engine

    from trackledger.config import Settings

__all__ = ["create_app"]

_logger = get_logger(__name__)

API_PREFIX = "/api/v1"


# ---------------------------------------------------------------------------
# Request and response models
# ---------------------------------------------------------------------------


class LoginRequest(BaseModel):
    """Owner credentials. There is one owner and no account setup UI."""

    username: Annotated[str, Field(min_length=1, max_length=128)]
    password: Annotated[str, Field(min_length=1, max_length=512)]


class SyntheticJobRequest(BaseModel):
    """Parameters for the synthetic job.

    Bounded, because an unbounded step count would be a trivial way to occupy a
    worker indefinitely.
    """

    steps: Annotated[int, Field(ge=1, le=20)] = 5
    step_seconds: Annotated[float, Field(gt=0, le=2.0)] = 0.4
    pool: str = "analysis"


class ErrorBody(BaseModel):
    """Structured error, per ``TECHNICAL_ARCHITECTURE.md`` §10."""

    code: str
    message: str
    correlation_id: str | None = None
    details: dict[str, Any] | None = None


# ---------------------------------------------------------------------------
# Application
# ---------------------------------------------------------------------------


def create_app(settings: Settings, *, engine: Engine | None = None) -> FastAPI:
    """Build the application.

    ``engine`` is injectable so a caller can supply its own; otherwise one is
    created and disposed with the app's lifespan.
    """
    from contextlib import asynccontextmanager

    owns_engine = engine is None
    resolved_engine = engine if engine is not None else create_database_engine(settings)
    factory = _session_factory(resolved_engine)

    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> Any:
        _logger.info(
            "api_starting",
            version=settings.version,
            build_sha=settings.build_sha,
            database_url=settings.safe_database_url,
        )
        yield
        if owns_engine:
            resolved_engine.dispose()
        _logger.info("api_stopped")

    app = FastAPI(
        title="TrackLedger",
        version=__version__,
        summary="Self-hosted music library reconciliation",
        description=(
            "Catalogues a music library, finds duplicate copies and proposes "
            "changes for you to review. No music file is changed."
        ),
        docs_url=f"{API_PREFIX}/docs",
        openapi_url=f"{API_PREFIX}/openapi.json",
        redoc_url=None,
        lifespan=lifespan,
    )

    app.state.settings = settings
    app.state.engine = resolved_engine
    app.state.session_factory = factory
    # Hashing the owner password is deliberately slow (Argon2id), so it happens
    # once here rather than on every login.
    app.state.sessions = SessionManager(settings, owner_password_hash(settings))

    _install_middleware(app)
    _install_csrf(app)
    _install_exception_handlers(app)
    _install_routes(app, settings, resolved_engine, factory)
    # Catalogue, analysis and duplicate-review routes live in their own
    # modules; every one of them carries the owner dependency, which the
    # route-enumeration test verifies.
    app.include_router(catalogue_router, prefix=API_PREFIX)
    app.include_router(analysis_router, prefix=API_PREFIX)
    app.include_router(duplicate_router, prefix=API_PREFIX)
    app.include_router(media_router, prefix=API_PREFIX)
    app.include_router(planning_router, prefix=API_PREFIX)
    app.include_router(naming_router, prefix=API_PREFIX)
    app.include_router(decision_router, prefix=API_PREFIX)
    app.include_router(batch_router, prefix=API_PREFIX)
    app.include_router(workspace_router, prefix=API_PREFIX)
    app.include_router(job_table_router, prefix=API_PREFIX)
    app.include_router(metadata_router, prefix=API_PREFIX)
    app.include_router(artist_router, prefix=API_PREFIX)
    app.include_router(audio_router, prefix=API_PREFIX)
    return app


def _session_factory(engine: Engine) -> Callable[[], Session]:
    from sqlalchemy.orm import sessionmaker

    maker = sessionmaker(bind=engine, expire_on_commit=False, autoflush=False)
    return maker


def _install_middleware(app: FastAPI) -> None:
    @app.middleware("http")
    async def correlation_id(request: Request, call_next: Any) -> Response:
        """Attach a correlation ID to every request and to its log lines.

        ``TECHNICAL_ARCHITECTURE.md`` §10 requires a ``correlation_id`` in
        structured errors; §11 requires it in logs. One value, both places, so a
        reported error can be found in the logs.
        """
        correlation = request.headers.get("x-correlation-id") or uuid.uuid4().hex[:16]
        request.state.correlation_id = correlation
        bind_context(correlation_id=correlation)
        try:
            response: Response = await call_next(request)
        finally:
            clear_context()
        response.headers["x-correlation-id"] = correlation
        return response


_SAFE_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})


def _install_csrf(app: FastAPI) -> None:
    @app.middleware("http")
    async def validate_origin(request: Request, call_next: Any) -> Response:
        """Reject cross-origin state changes.

        Cookies are SameSite=Lax, which stops the common cases, but
        TECHNICAL_ARCHITECTURE.md §10 asks for origin validation as well. A
        state-changing request must come from this host, or carry no Origin at
        all (a direct API client rather than a browser).
        """
        if request.method not in _SAFE_METHODS:
            origin = request.headers.get("origin")
            if origin is not None:
                host = request.headers.get("host", "")
                expected = {f"http://{host}", f"https://{host}"}
                if origin not in expected:
                    return JSONResponse(
                        status_code=status.HTTP_403_FORBIDDEN,
                        content=ErrorBody(
                            code="cross_origin_rejected",
                            message="Cross-origin state-changing requests are refused.",
                        ).model_dump(),
                    )
        response: Response = await call_next(request)
        return response


def _install_exception_handlers(app: FastAPI) -> None:
    @app.exception_handler(HTTPException)
    async def http_error(request: Request, exc: HTTPException) -> JSONResponse:
        """Return a structured error, preserving a structured detail.

        A ``str`` detail becomes the message, which is what almost every route
        raises. A ``dict`` detail is one this application constructed
        deliberately and carries more than a sentence: release 0.3's refusals
        name the review groups a decision would empty, and the interface needs
        those to tell the owner which group to look at. Flattening it to
        "Request failed." — which this did until 0.3 — threw that away.

        Anything else is flattened, because a detail of an unexpected shape is
        not one this code wrote and its text could embed anything.
        """
        correlation = getattr(request.state, "correlation_id", None)
        # Read through an untyped name: Starlette annotates `detail` as `str`,
        # while FastAPI documents and accepts any JSON-serialisable value, so
        # the dict branch below is reachable in fact and unreachable in types.
        raw_detail: object = exc.detail
        message = "Request failed."
        details: dict[str, Any] | None = None
        if isinstance(raw_detail, str):
            message = raw_detail
        elif isinstance(raw_detail, dict):
            supplied = raw_detail.get("message")
            message = supplied if isinstance(supplied, str) else message
            details = {key: value for key, value in raw_detail.items() if key != "message"}
        return JSONResponse(
            status_code=exc.status_code,
            content=ErrorBody(
                code=f"http_{exc.status_code}",
                message=message,
                correlation_id=correlation,
                details=details,
            ).model_dump(),
        )

    @app.exception_handler(OperationalError)
    async def database_error(request: Request, exc: OperationalError) -> JSONResponse:
        """Explain a statement stopped by the timeout; leave the rest as unexpected.

        The request's session has already been closed, which rolled it back.
        """
        if not isinstance(exc.orig, QueryCanceled):
            raise exc
        correlation = getattr(request.state, "correlation_id", None)
        _logger.warning("api_statement_timeout", path=request.url.path)
        return JSONResponse(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            content=ErrorBody(
                code="database_timeout",
                message=(
                    f"The database took longer than {STATEMENT_TIMEOUT_MS // 1000} seconds, "
                    "so this request was stopped and its changes were discarded. A running "
                    "scan, check for duplicates or simulation can cause this: see the Jobs page, "
                    "then try again."
                ),
                correlation_id=correlation,
            ).model_dump(),
        )

    @app.exception_handler(Exception)
    async def unhandled_error(request: Request, exc: Exception) -> JSONResponse:  # noqa: ARG001
        """Return a generic message, and log the detail.

        The exception text could embed anything, including a DSN. Logs are
        redacted centrally; a response body is not, so it gets a correlation ID
        and nothing else.
        """
        correlation = getattr(request.state, "correlation_id", None)
        _logger.exception("api_unhandled_exception", path=request.url.path)  # noqa: LOG004
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content=ErrorBody(
                code="internal_error",
                message=(
                    "An unexpected error occurred. The detail has been logged "
                    "against this correlation ID."
                ),
                correlation_id=correlation,
            ).model_dump(),
        )


def _failure_of(job: Job, error: str | None, path: str | None) -> dict[str, Any] | None:
    if job.state != "failed":
        return None
    return describe_failure(
        job_id=job.id,
        kind=job.kind,
        error=error,
        failed_at=job.finished_at,
        stage=job.progress_stage,
        current=job.progress_current,
        total=job.progress_total,
        path=path,
        mode=job.payload.get("mode"),
        what=job.payload.get("what"),
    )


def _install_routes(
    app: FastAPI,
    settings: Settings,
    engine: Engine,
    factory: Callable[[], Session],
) -> None:
    # -- liveness and readiness ---------------------------------------------

    @app.get(f"{API_PREFIX}/health", tags=["health"])
    def health() -> dict[str, Any]:
        """Liveness. Deliberately touches no dependency.

        Used as the container health check, so it must answer while the database
        is down: a liveness probe that fails on a dependency outage turns a
        recoverable outage into a restart loop.
        """
        return {"status": "alive", "version": settings.version}

    @app.get(f"{API_PREFIX}/ready", tags=["health"])
    def ready(response: Response) -> dict[str, Any]:
        """Readiness: database reachable and schema at the expected revision.

        The schema-version gate from ``TECHNICAL_ARCHITECTURE.md`` §3. Returns
        503 when not ready, so an orchestrator holds traffic back rather than
        routing it to a container that cannot serve.
        """
        from trackledger.persistence.schema import migration_status

        if not ping(engine):
            response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
            return {"ready": False, "reason": "database_unreachable"}

        migrations = migration_status(engine)
        if not migrations.is_ready:
            response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
            return {
                "ready": False,
                "reason": "migrations_not_current",
                "migration_state": migrations.state.value,
                "current_revision": migrations.current,
                "expected_revision": migrations.expected,
            }
        return {"ready": True, "revision": migrations.current}

    # -- authentication ------------------------------------------------------

    @app.post(f"{API_PREFIX}/auth/login", tags=["auth"])
    def login(body: LoginRequest, request: Request, response: Response) -> dict[str, Any]:
        """Exchange owner credentials for a session cookie."""
        manager: SessionManager = request.app.state.sessions
        try:
            token = manager.authenticate(body.username, body.password)
        except AuthenticationError as exc:
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail=str(exc)) from exc

        response.set_cookie(
            SESSION_COOKIE,
            token,
            max_age=manager.lifetime_seconds,
            httponly=True,
            samesite="lax",
            # Secure unless the operator has explicitly allowed plain HTTP on a
            # trusted LAN. A Secure cookie over HTTP is silently dropped, which
            # presents as "login appears to work but nothing is logged in".
            secure=not settings.allow_insecure_cookies,
            path="/",
        )
        return {"authenticated": True, "username": body.username}

    @app.post(f"{API_PREFIX}/auth/logout", tags=["auth"])
    def logout(response: Response) -> dict[str, Any]:
        """Clear the session cookie."""
        response.delete_cookie(SESSION_COOKIE, path="/")
        return {"authenticated": False}

    @app.get(f"{API_PREFIX}/auth/session", tags=["auth"])
    def session_info(request: Request) -> dict[str, Any]:
        """Report whether this request carries a valid session.

        Unauthenticated on purpose: the frontend calls it before login to decide
        whether to show the login form, so a 401 here would be the normal case.
        """
        manager: SessionManager = request.app.state.sessions
        session = manager.validate(request.cookies.get(SESSION_COOKIE))
        if session is None:
            return {"authenticated": False}
        return {
            "authenticated": True,
            "username": session.username,
            "expires_in_seconds": session.expires_in_seconds,
        }

    # -- system status -------------------------------------------------------

    @app.get(f"{API_PREFIX}/system/status", tags=["system"])
    def system_status(_owner: OwnerDep) -> dict[str, Any]:
        """Genuine runtime connectivity report for the status page.

        Degrades rather than failing: when the database is unreachable the
        affected checks report that, and the response still describes the rest of
        the system. A 500 here would tell an operator nothing.
        """
        session: Session | None = None
        try:
            if ping(engine):
                session = factory()
            report = assemble_status(settings, engine, session)
        finally:
            if session is not None:
                session.close()
        return report.as_dict()

    # -- synthetic job -------------------------------------------------------

    @app.post(
        f"{API_PREFIX}/system/jobs/synthetic",
        tags=["system"],
        status_code=status.HTTP_202_ACCEPTED,
    )
    def enqueue_synthetic_job(
        body: SyntheticJobRequest, session: SessionDep, _owner: OwnerDep
    ) -> dict[str, Any]:
        """Enqueue the synthetic no-op job.

        The mechanism the assignment asks for: start a harmless background job
        and observe its lifecycle. It sleeps in checkpointed steps and touches no
        files.
        """
        if body.pool not in WORKER_POOLS:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail=f"Unknown pool '{body.pool}'. Expected one of: {', '.join(WORKER_POOLS)}.",
            )

        with session.begin():
            job = queue.enqueue(
                session,
                kind=JobKind.SYNTHETIC_NOOP.value,
                pool=body.pool,
                payload={"steps": body.steps, "step_seconds": body.step_seconds},
            )
            job_id = job.id

        return {"job_id": str(job_id), "state": "queued", "pool": body.pool}

    # -- job inspection ------------------------------------------------------

    @app.get(f"{API_PREFIX}/jobs/{{job_id}}", tags=["jobs"])
    def get_job(job_id: uuid.UUID, session: SessionDep, _owner: OwnerDep) -> dict[str, Any]:
        """A job's current state and its full lifecycle history."""
        from sqlalchemy import select

        job = session.execute(select(Job).where(Job.id == job_id)).scalar_one_or_none()
        if job is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="No such job.")

        events = (
            session.execute(select(JobEvent).where(JobEvent.job_id == job_id).order_by(JobEvent.id))
            .scalars()
            .all()
        )

        root = library_root(session)
        error = public_error(job.error, root) if job.error else None

        return {
            "job_id": str(job.id),
            "kind": job.kind,
            "pool": job.pool,
            "state": job.state,
            "attempts": job.attempts,
            "max_attempts": job.max_attempts,
            "progress": {
                "current": job.progress_current,
                "total": job.progress_total,
                "stage": job.progress_stage,
            },
            "error": error,
            "failure": _failure_of(job, error, job.payload.get("relative_path")),
            "created_at": job.created_at.isoformat(),
            "started_at": job.started_at.isoformat() if job.started_at else None,
            "finished_at": job.finished_at.isoformat() if job.finished_at else None,
            "events": [
                {
                    "event": event.event,
                    "at": event.created_at.isoformat(),
                    "detail": event.detail,
                }
                for event in events
            ],
        }

    @app.post(f"{API_PREFIX}/jobs/{{job_id}}/cancel", tags=["jobs"])
    def cancel_job(job_id: uuid.UUID, session: SessionDep, _owner: OwnerDep) -> dict[str, Any]:
        """Ask a queued or running job to stop.

        The queue has honoured cancellation at safe boundaries since 0.2, and
        the worker checks for it at every checkpoint — but nothing exposed it,
        so the owner's only way to stop a scan of 50,000 files was to restart
        the container, which is precisely the abrupt stop the design avoids.
        PRD §8.2 requires cancellation in this release; this is what makes it
        reachable.

        A queued job is cancelled outright. A running one moves to
        ``cancel_requested`` and stops at its next item boundary, so the work
        already done stays committed.
        """
        state = queue.cancel(session, job_id)
        if state is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="No such job.")
        session.commit()
        return {"job_id": str(job_id), "state": state}

    @app.post(f"{API_PREFIX}/jobs/{{job_id}}/retry", tags=["jobs"])
    def retry_job(job_id: uuid.UUID, session: SessionDep, _owner: OwnerDep) -> dict[str, Any]:
        """Run a finished job again (JOB-03, "explicit retry of failures").

        Enqueues a *new* job with the same kind, pool and payload rather than
        resetting the old one. The failed attempt and its error stay in the
        history, which is the point of recording them: a retry that erases what
        went wrong leaves nothing to learn from.
        """
        from sqlalchemy import select

        job = session.execute(select(Job).where(Job.id == job_id)).scalar_one_or_none()
        if job is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="No such job.")
        if job.state not in {"failed", "cancelled"}:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=(f"This job is {job.state}. Only a failed or cancelled job can be retried."),
            )

        if job.kind == JobKind.PEAK_ENVELOPE:
            from trackledger.media.peaks import request_peaks
            from trackledger.media.resolution import MediaUnavailable, resolve_library_file

            try:
                source = resolve_library_file(
                    session, file_id=uuid.UUID(job.payload["file_id"]), settings=settings
                )
            except MediaUnavailable as exc:
                raise HTTPException(409, "Audio unavailable.") from exc
            if str(source.revision_id) != job.payload["revision_id"]:
                raise HTTPException(409, "File revision changed.")
            result = request_peaks(session, settings, source, retry_job=job_id)
            if result["status"] != "pending":
                raise HTTPException(409, "Waveform job superseded.")
            session.commit()
            return {"job_id": result["job_id"], "retry_of": str(job_id), "state": "queued"}

        # The same rule as Start. It also serialises two Retries of one job: the
        # second waits for the first to commit, then sees its queued replacement.
        if job.kind in LIBRARY_OPERATIONS:
            refuse_if_busy(session, uuid.UUID(job.payload["library_id"]), job.kind)

        # Measuring reserves nothing, so it is not a library operation above.
        if job.kind == JobKind.AUDIO_MEASUREMENT:
            library_id = uuid.UUID(job.payload["library_id"])
            admission_lock(session, library_id)
            if pending_job(session, library_id, job.kind):
                raise HTTPException(status.HTTP_409_CONFLICT, detail=ALREADY_MEASURING)

        if job.kind == JobKind.METADATA_LOOKUP:
            library_id = uuid.UUID(job.payload["library_id"])
            refusal = lookup_refusal(session, library_id, job.payload.get("question", "recording"))
            if replaced(session, library_id, job.id):
                refusal = ("lookup_replaced", REPLACED)
            if refusal is not None:
                raise HTTPException(status.HTTP_409_CONFLICT, detail=refusal[1])

        batch = None
        if job.kind == "accept_keepers":
            from trackledger.persistence.analysis import KeeperBatch

            batch = session.get_one(
                KeeperBatch, uuid.UUID(job.payload["batch_id"]), with_for_update=True
            )
            if batch.job_id != job.id:
                raise HTTPException(409, "This batch already has a newer job.")
        replacement = queue.enqueue(
            session,
            kind=job.kind,
            pool=job.pool,
            payload=dict(job.payload),
            max_attempts=job.max_attempts,
        )
        if batch is not None:
            batch.job_id = replacement.id
        new_id = replacement.id
        session.commit()
        _logger.info("job_retried", original_job_id=str(job_id), job_id=str(new_id), kind=job.kind)
        return {"job_id": str(new_id), "retry_of": str(job_id), "state": "queued"}

    @app.get(f"{API_PREFIX}/jobs", tags=["jobs"])
    def list_recent_jobs(session: SessionDep, _owner: OwnerDep, limit: int = 20) -> dict[str, Any]:
        """The most recent jobs, newest first."""
        from sqlalchemy import select

        bounded = max(1, min(limit, 100))
        jobs = (
            session.execute(select(Job).order_by(Job.created_at.desc()).limit(bounded))
            .scalars()
            .all()
        )
        from trackledger.persistence.catalogue import File

        legacy_ids = [
            uuid.UUID(job.payload["file_id"])
            for job in jobs
            if job.kind == JobKind.PEAK_ENVELOPE
            and job.payload.get("file_id")
            and not job.payload.get("relative_path")
        ]
        paths = (
            {
                str(file_id): path
                for file_id, path in session.execute(
                    select(File.id, File.relative_path).where(File.id.in_(legacy_ids))
                )
            }
            if legacy_ids
            else {}
        )
        root = library_root(session)
        errors = {job.id: public_error(job.error, root) for job in jobs if job.error}
        return {
            "jobs": [
                {
                    "job_id": str(job.id),
                    "kind": job.kind,
                    "subject": {
                        "file_id": job.payload.get("file_id"),
                        "revision_id": job.payload.get("revision_id"),
                        "path": job.payload.get("relative_path")
                        or paths.get(job.payload.get("file_id", "")),
                        "current_path": not bool(job.payload.get("relative_path")),
                    }
                    if job.kind == JobKind.PEAK_ENVELOPE
                    else None,
                    "pool": job.pool,
                    "state": job.state,
                    "attempts": job.attempts,
                    "progress": {
                        "current": job.progress_current,
                        "total": job.progress_total,
                        "stage": job.progress_stage,
                    },
                    # The reason a job failed. Stored since 0.2 and returned
                    # since 0.2.3: without it a red FAILED badge sent the owner
                    # to the container logs to find out what happened, which is
                    # not a reasonable thing to ask of an operator.
                    "error": errors.get(job.id),
                    "failure": _failure_of(
                        job,
                        errors.get(job.id),
                        job.payload.get("relative_path")
                        or paths.get(job.payload.get("file_id", "")),
                    ),
                    "created_at": job.created_at.isoformat(),
                    # JOB-01 requires elapsed time. It is derived in the client
                    # from these two, because a server-computed "elapsed" is
                    # stale the moment it is serialised.
                    "started_at": job.started_at.isoformat() if job.started_at else None,
                    "finished_at": job.finished_at.isoformat() if job.finished_at else None,
                }
                for job in jobs
            ]
        }

    # -- version -------------------------------------------------------------

    @app.get(f"{API_PREFIX}/version", tags=["system"])
    def version() -> dict[str, Any]:
        """Version of the backend image.

        The frontend compares this with the web image's own version and warns on
        a mismatch: ``TECHNICAL_ARCHITECTURE.md`` §3.1 requires both images to be
        the same release.
        """
        return {
            "version": settings.version,
            "build_sha": settings.build_sha,
            "component": "backend",
        }
