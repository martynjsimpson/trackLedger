"""A catalogue seeded row by row, for tests of what happens around the rules."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from sqlalchemy import select, update

from trackledger.catalogue.traversal import normalise_path
from trackledger.persistence.analysis import DuplicateGroup, DuplicateGroupMember
from trackledger.persistence.catalogue import File, FileRevision, FileTags
from trackledger.persistence.planning import Action
from trackledger.planning import simulate

if TYPE_CHECKING:
    from sqlalchemy.engine import Engine
    from sqlalchemy.orm import sessionmaker

    from trackledger.config import Settings

PASSWORD = "planning-password"


@dataclass
class Catalogue:
    engine: Engine
    settings: Settings
    factory: sessionmaker[Any]
    library_id: uuid.UUID

    def file(self, path: str, **tags: str | None) -> tuple[uuid.UUID, uuid.UUID]:
        with self.factory.begin() as session:
            record = File(
                library_id=self.library_id,
                relative_path=path,
                normalised_path=normalise_path(path),
                state="present",
                kind="audio_supported",
            )
            session.add(record)
            session.flush()
            revision = FileRevision(
                file_id=record.id,
                size_bytes=1000,
                mtime_ns=1,
                sha256=uuid.uuid4().hex * 2,
                parse_status="ok",
                container="mp3",
                audio_codec="mp3",
                bitrate_bps=320_000,
                bitrate_source="frame_header",
                observer_version="test",
            )
            session.add(revision)
            session.flush()
            record.current_revision_id = revision.id
            session.add(FileTags(revision_id=revision.id, has_tags=True, **tags))
            return record.id, revision.id

    def group(self, *members: tuple[uuid.UUID, uuid.UUID]) -> str:
        key = f"payload:{uuid.uuid4().hex}"
        with self.factory.begin() as session:
            row = DuplicateGroup(
                library_id=self.library_id,
                group_key=key,
                relation="payload",
                relation_version="v1",
                comparison_domain="test",
                shared_value=uuid.uuid4().hex,
                member_count=len(members),
                total_bytes=1,
            )
            session.add(row)
            session.flush()
            for file_id, revision_id in members:
                session.add(
                    DuplicateGroupMember(group_id=row.id, file_id=file_id, revision_id=revision_id)
                )
        return key

    def retag(self, revision_id: uuid.UUID, **tags: str | None) -> None:
        with self.factory.begin() as session:
            session.execute(
                update(FileTags).where(FileTags.revision_id == revision_id).values(**tags)
            )

    def run(self, **kwargs: Any) -> simulate.SimulationResult:
        settings = kwargs.pop("settings", self.settings)
        return simulate.run_simulation(self.factory, settings, self.library_id, **kwargs)

    def published(self) -> dict[uuid.UUID, tuple[str, str | None, str]]:
        """``{id: (status, stale reason, facet)}`` for everything ever published."""
        with self.factory() as session:
            return {
                a.id: (a.status, a.stale_reason, a.facet)
                for a in session.scalars(select(Action).where(Action.status != "draft"))
            }

    def current(self) -> dict[str, uuid.UUID]:
        """``{facet: id}`` of the current proposals."""
        return {
            facet: ident
            for ident, (status, _reason, facet) in self.published().items()
            if status == "proposed"
        }


def pair_of_copies(catalogue: Catalogue, folder: str = "a") -> tuple[uuid.UUID, uuid.UUID]:
    """A better-tagged keeper and a bare copy. Returns their revision ids."""
    keeper = catalogue.file(f"{folder}/keeper.mp3", artist="A", title="T", album="L")
    copy = catalogue.file(f"{folder}/copy.mp3", artist="A", title="T")
    catalogue.group(keeper, copy)
    return keeper[1], copy[1]
