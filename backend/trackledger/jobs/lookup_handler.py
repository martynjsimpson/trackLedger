"""The metadata-lookup job: the queue's side of :mod:`trackledger.enrichment.lookup`."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, cast
from uuid import UUID

from trackledger.enrichment.cover_lookup import run_cover_lookup
from trackledger.enrichment.lookup import make_gates, run_lookup

if TYPE_CHECKING:
    from sqlalchemy.orm import Session, sessionmaker

    from trackledger.config import Settings
    from trackledger.jobs.handlers import JobContext
    from trackledger.providers.contract import Provider, SoundProvider
    from trackledger.providers.coverart import CoverArtArchive

__all__ = ["make_lookup_handler"]


def make_lookup_handler(
    settings: Settings,
    factory: sessionmaker[Session],
    provider: Provider,
    cover_provider: CoverArtArchive,
    sound_provider: SoundProvider | None = None,
) -> Any:
    def metadata_lookup(context: JobContext) -> dict[str, object]:
        payload = context.payload
        states = payload.get("states")
        if payload.get("question") == "cover":
            searching, listener = make_gates(
                factory,
                settings,
                provider,
                sound_provider,
                should_stop=context.should_stop,
                checkpoint=context.checkpoint,
            )
            return dict(
                run_cover_lookup(
                    factory,
                    settings,
                    cover_provider,
                    searching,
                    listener,
                    library_id=UUID(str(payload["library_id"])),
                    run_id=UUID(str(payload["run_id"])),
                    job_id=UUID(str(payload["job_id"])),
                    files=int(str(payload["files"])),
                    should_stop=context.should_stop,
                    checkpoint=context.checkpoint,
                )
            )
        return dict(
            run_lookup(
                factory,
                settings,
                provider,
                library_id=UUID(str(payload["library_id"])),
                run_id=UUID(str(payload["run_id"])),
                job_id=UUID(str(payload["job_id"])),
                files=int(str(payload["files"])),
                should_stop=context.should_stop,
                checkpoint=context.checkpoint,
                question=str(payload.get("question", "recording")),
                states=None
                if states is None
                else [str(state) for state in cast("list[object]", states)],
                sound_provider=sound_provider,
            )
        )

    return metadata_lookup
