"""Identifying a track by how it sounds: the AcoustID step of a lookup (ADR-0087).

A failure here is recorded against the track and never ends the lookup.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Final

from sqlalchemy import select

from trackledger.analysis.fingerprint import compress, decode_fingerprint
from trackledger.persistence.analysis import EvidenceMechanism, EvidenceStatus, FileEvidence
from trackledger.providers.contract import Outcome
from trackledger.providers.gate import (
    ProviderDisabled,
    ProviderRefused,
    ProviderUnavailable,
    is_enabled,
)

if TYPE_CHECKING:
    from uuid import UUID

    from sqlalchemy import Select
    from sqlalchemy.orm import Session, sessionmaker

    from trackledger.providers.contract import Reply, SoundProvider
    from trackledger.providers.gate import Gate

__all__ = ["Listener", "stored_fingerprints"]

#: Fingerprints refused in a row before the run stops asking.
_MAX_UNUSABLE_IN_A_ROW: Final = 5
#: AcoustID's codes for a request it read and could not use, which it only does
#: once it has accepted the keys.
_KEYS_ACCEPTED: Final = ("error 3", "error 8")


def stored_fingerprints() -> Select[UUID, str | None]:
    """``(revision_id, value)`` for every fingerprint an analysis obtained."""
    return select(FileEvidence.revision_id, FileEvidence.value).where(
        FileEvidence.mechanism == EvidenceMechanism.FINGERPRINT.value,
        FileEvidence.status == EvidenceStatus.OK.value,
    )


def _fingerprint(session: Session, revision_id: UUID) -> tuple[int, ...]:
    query = stored_fingerprints().where(FileEvidence.revision_id == revision_id)
    row = session.execute(query).first()
    if row is None or not row.value:
        return ()
    try:
        return decode_fingerprint(row.value)
    except ValueError:
        return ()


class Listener:
    """What one run asks AcoustID, and whether it is still asking.

    An answer is ``heard``, ``nothing``, ``no_fingerprint``, ``refused``,
    ``unavailable``, ``unusable``, or None where it was not asked.
    """

    def __init__(self, factory: sessionmaker[Session], provider: SoundProvider, gate: Gate) -> None:
        self._factory = factory
        self._provider = provider
        self._gate = gate
        #: Why the rest of the run is not asked about.
        self._paused: str | None = None
        self._unusable = 0

    def listen(self, revision_id: UUID, seconds: float | None) -> tuple[str | None, list[str]]:
        """What a lookup learns of one track: the answer and the recordings named."""
        return self._ask(revision_id, seconds, paused=self._paused)

    def asked(self, revision_id: UUID, seconds: float | None) -> tuple[str | None, list[str]]:
        """As :meth:`listen`, for the owner's own request, which ignores a pause."""
        return self._ask(revision_id, seconds, paused=None)

    def _ask(
        self, revision_id: UUID, seconds: float | None, *, paused: str | None
    ) -> tuple[str | None, list[str]]:
        # Checked here because the gate answers from its cache without looking.
        with self._factory() as session:
            if not is_enabled(session, self._provider.key):
                return None, []
            values = _fingerprint(session, revision_id)
        if not values or not seconds:
            return "no_fingerprint", []
        request = self._provider.fingerprint_request(compress(values), seconds)
        if paused is not None:
            held = self._gate.held(request)
            return (paused, []) if held is None else _named(held)
        try:
            reply = self._gate.ask(request)
        except ProviderRefused:
            self._paused = "refused"
            return "refused", []
        except ProviderUnavailable:
            self._paused = "unavailable"
            return "unavailable", []
        except ProviderDisabled:
            return None, []
        if reply.outcome is Outcome.PERMANENT:
            self._unusable += 1
            if self._unusable >= _MAX_UNUSABLE_IN_A_ROW:
                self._paused = "unavailable"
            if reply.detail in _KEYS_ACCEPTED:
                self._gate.clear_refusal()
            return "unusable", []
        self._unusable = 0
        return _named(reply)


def _named(reply: Reply) -> tuple[str, list[str]]:
    ids = [recording.recording_id for recording in reply.recordings]
    return ("heard" if ids else "nothing"), ids
