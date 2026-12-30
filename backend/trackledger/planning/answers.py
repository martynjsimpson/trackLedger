"""Proposals from the owner's answers about one file, and the tidying that follows them.

Both are pure. Their identity comes from the file, the field, its present value and the answer,
never from what is known about other copies (ADR-0060).
"""

from __future__ import annotations

import re
from collections.abc import Callable, Collection, Mapping, Sequence
from dataclasses import dataclass, replace
from dataclasses import field as dataclass_field
from itertools import pairwise
from typing import TYPE_CHECKING, Any
from uuid import UUID, uuid5

from trackledger.catalogue.text import column_limit
from trackledger.enrichment.albums import REASON_WORDS, agrees, unchanged
from trackledger.enrichment.pictures import FRONT, front_of
from trackledger.persistence.catalogue import FileTags
from trackledger.persistence.planning import ActionBasis, ActionType, EvidenceClass
from trackledger.planning import portable
from trackledger.planning.artists import EMPTY, Book, Credited, Named, NameUse, apply_names
from trackledger.planning.canonical import digest
from trackledger.planning.credits import (
    ENGINE,
    Rewrite,
    by_role,
    guests_in,
    key,
    rewrite,
    words,
)
from trackledger.planning.proposal import ACTION_NAMESPACE, EVALUATOR_VERSION, ProposedAction

__all__ = [
    "Answers",
    "Cover",
    "Match",
    "MatchField",
    "Release",
    "TidyError",
    "Tidying",
    "answer_proposals",
    "tidy",
]

if TYPE_CHECKING:
    from trackledger.enrichment.pictures import Picture

_TIDIED = ("artist", "title")
_NAMED = ("artist", "title", "album_artist")
#: A change from copies, rather than from an answer about this file.
_ANSWERED = (EvidenceClass.METADATA_MATCH.value, EvidenceClass.OWNER_TYPED.value)


@dataclass(frozen=True, slots=True)
class MatchField:
    field: str
    value: str
    #: Whether the owner chose to replace a value that is already there.
    replace: bool


@dataclass(frozen=True, slots=True)
class Match:
    provider: str
    recording_id: str
    title: str
    credit: str
    url: str
    fields: tuple[MatchField, ...]
    #: The credit's names, each with the words that join it to the next.
    names: tuple[tuple[str, str], ...] = ()
    version: str | None = None
    #: The credit's artists, as ``names`` has them.
    artists: tuple[Credited, ...] = ()


@dataclass(frozen=True, slots=True)
class Release:
    """A chosen release, with the recording it was chosen for (ADR-0068)."""

    provider: str
    recording_id: str
    release_id: str
    title: str
    credit: str
    url: str
    recording_title: str
    recording_credit: str
    recording_url: str
    #: The policy's reason, when the owner took its suggestion.
    reason: str | None
    fields: tuple[MatchField, ...]


@dataclass(frozen=True, slots=True)
class Cover:
    """The owner's answer about a file's cover (ADR-0100)."""

    #: ``use``, ``keep`` or ``remove``.
    choice: str
    asset_sha256: str | None = None
    release_id: str | None = None
    recording_id: str | None = None
    #: The pictures the file has now, and whether all of them could be read.
    pictures: tuple[Picture, ...] = ()
    readable: bool = True


@dataclass(frozen=True, slots=True)
class Answers:
    """What counts now of the owner's answers about one file."""

    file_id: UUID
    revision_id: UUID
    relative_path: str
    #: The current revision's observed tags.
    tags: Mapping[str, str | None]
    typed: Mapping[str, str]
    locked: frozenset[str]
    match: Match | None
    release: Release | None = None
    #: The fields of ``locked`` that are so because a rule keeps them.
    kept: frozenset[str] = frozenset()
    #: The ID3 versions of its tags, for what they can hold.
    versions: tuple[str, ...] = ()
    cover: Cover | None = None

    @property
    def covering(self) -> Cover | None:
        """The cover answer while it counts: a found cover only for the chosen release."""
        cover, release = self.cover, self.release
        if cover is None or cover.choice != "use":
            return cover
        if release is None:
            return None
        same = (release.release_id, release.recording_id) == (
            cover.release_id,
            cover.recording_id,
        )
        return cover if same else None


def answer_proposals(
    answers: Answers,
    *,
    library_id: UUID,
    policy_id: UUID,
    already: Collection[tuple[str, str]] = (),
    release_already: Collection[frozenset[tuple[str, str]]] = (),
    being_removed: bool = False,
) -> tuple[list[ProposedAction], list[str]]:
    """``(proposals, held reason codes)`` for one file.

    ``already`` holds ``(field, value)`` for changes to this file proposed from
    copies, and ``release_already`` the whole of each of their release changes;
    the same change is not made twice.
    """
    proposals = [
        _proposal(answers, name, value, library_id, policy_id)
        for name, value in sorted(answers.typed.items())
        if present_value(answers, name) != value and (name, value) not in already
    ]
    held: list[str] = []
    matched = []
    match = answers.match
    if match is not None:
        for chosen in match.fields:
            name, present = chosen.field, present_value(answers, chosen.field)
            if name in answers.typed or present == chosen.value:
                continue
            if name in answers.locked:
                if name in answers.kept and chosen.replace and "kept_by_rule" not in held:
                    held.append("kept_by_rule")
                continue
            if (present is None or chosen.replace) and (name, chosen.value) not in already:
                matched.append(
                    _proposal(answers, name, chosen.value, library_id, policy_id, (match, chosen))
                )
    if matched and being_removed:
        held.append("match_on_copy_to_remove")
        matched = []
    if answers.release is not None:
        proposal, codes = _release_proposal(
            answers, answers.release, library_id, policy_id, release_already
        )
        if proposal is not None and being_removed:
            proposal, codes = None, ["match_on_copy_to_remove"]
        matched += [] if proposal is None else [proposal]
        held += [code for code in codes if code not in held]
    every = proposals + matched
    fitting = [
        p
        for p in every
        if all(
            portable.fits(answers.relative_path, c["field"], c["after"], answers.versions)
            for c in p.changes
        )
    ]
    if len(fitting) < len(every):
        held.append("does_not_fit_format")
    # After the check above: a picture is not a tag value.
    cover = _cover_proposal(answers, library_id, policy_id, already)
    if cover is not None and being_removed:
        if "match_on_copy_to_remove" not in held:
            held.append("match_on_copy_to_remove")
    elif cover is not None:
        fitting.append(cover)
    return fitting, held


def _cover_proposal(
    answers: Answers,
    library_id: UUID,
    policy_id: UUID,
    already: Collection[tuple[str, str]],
) -> ProposedAction | None:
    """Add, replace or remove the front cover. Other pictures stay."""
    cover = answers.covering
    if cover is None or cover.choice == "keep":
        return None
    front, picture = front_of(cover.pictures, readable=cover.readable)
    if front == "unclear" or (cover.choice == "remove" and picture is None):
        return None
    after = cover.asset_sha256 if cover.choice == "use" else None
    if after is not None and (
        ("artwork", after) in already or any(p.asset_sha256 == after for p in cover.pictures)
    ):
        return None

    before = None if picture is None else picture.asset_sha256
    others = len(cover.pictures) - (picture is not None)
    replaces = (
        None
        if picture is None
        else {
            "asset_sha256": picture.asset_sha256,
            "position": picture.position,
            "picture_type": picture.picture_type,
        }
    )
    parameters: dict[str, Any] = {
        "asset_sha256": after,
        "picture_type": FRONT,
        "replaces": replaces,
    }
    described = describe_file(answers)
    evidence: dict[str, Any] = {"target": described, "counterpart": described}
    answer: dict[str, Any] = {"kind": "cover", "choice": cover.choice}
    release = answers.release
    if after is None:
        evidence_class = EvidenceClass.OWNER_CONFIRMED
        reasons = [{"code": "removes_cover", "message": "You asked to remove the front cover."}]
    else:
        assert release is not None  # noqa: S101
        evidence_class = EvidenceClass.METADATA_MATCH
        which = {
            "provider": release.provider,
            "recording_id": release.recording_id,
            "release_id": release.release_id,
        }
        parameters |= which | {"cover_provider": "coverartarchive"}
        answer |= which | {"asset_sha256": after}
        evidence["match"] = _release_evidence(release)
        reasons = [
            {
                "code": "chosen_release_cover",
                "message": "The front cover the Cover Art Archive has for your chosen "
                f"release: {release.title} by {release.credit}.",
            },
            {"code": "adds_cover", "message": "The file has no front cover."}
            if before is None
            else {"code": "replaces_cover", "message": "Replaces the front cover in the file."},
        ]
    if others:
        reasons.append(
            {"code": "other_pictures_stay", "message": "Other pictures in the file stay."}
        )
    fingerprint = digest(
        {
            "revision_id": answers.revision_id,
            "field": "artwork",
            "before": before,
            "answer": answer,
        }
    )
    return action_for(
        answers,
        library_id,
        policy_id,
        facet="artwork",
        parameters=parameters,
        changes=[{"field": "artwork", "before": before, "after": after, "others": others}],
        evidence_class=evidence_class,
        fingerprint=fingerprint,
        evidence=evidence,
        reasons=reasons,
        action_type=ActionType.SET_ARTWORK,
    )


def _release_evidence(release: Release) -> dict[str, Any]:
    return {
        "provider": release.provider,
        "recording_id": release.recording_id,
        "title": release.recording_title,
        "credit": release.recording_credit,
        "url": release.recording_url,
        "release": {
            "release_id": release.release_id,
            "title": release.title,
            "url": release.url,
        },
    }


def _release_proposal(
    answers: Answers,
    release: Release,
    library_id: UUID,
    policy_id: UUID,
    already: Collection[frozenset[tuple[str, str]]],
) -> tuple[ProposedAction | None, list[str]]:
    """One change for every value a chosen release would alter: whole or not at all."""
    changes: list[dict[str, Any]] = []
    codes = []
    for chosen in release.fields:
        name, present = chosen.field, present_value(answers, chosen.field)
        if name in answers.typed:
            # What was typed has its own proposal, if it agrees.
            if not agrees(name, answers.typed[name], chosen.value):
                codes.append("typed_value_disagrees")
            continue
        # A number the format writes without its zeros loses nothing (ADR-0084).
        value = portable.plain(answers.relative_path, name, chosen.value, answers.versions)
        value = chosen.value if value is None else value
        if unchanged(name, present, value) or not (present is None or chosen.replace):
            continue
        if name in answers.locked:
            codes.append("kept_by_rule" if name in answers.kept else "field_locked")
        changes.append({"field": name, "before": _before(answers, name), "after": value})
    if codes:
        return None, sorted(set(codes))
    if not changes or frozenset((c["field"], c["after"]) for c in changes) in already:
        return None, []

    values = {c["field"]: c["after"] for c in changes}
    before = {c["field"]: c["before"] for c in changes}
    which = {
        "provider": release.provider,
        "recording_id": release.recording_id,
        "release_id": release.release_id,
    }
    answer: dict[str, Any] = {"kind": "album", **which, "values": values}
    described = describe_file(answers)
    reasons = [
        {
            "code": "chosen_release",
            "message": f"Chosen release: {release.title} by {release.credit}.",
        }
    ]
    if release.reason is not None:
        reasons.append({"code": release.reason, "message": REASON_WORDS[release.reason]})
    reasons.append(
        {"code": "fills_blank", "message": "The file has no value here."}
        if all(value is None for value in before.values())
        else {
            "code": "replaces_by_choice",
            "message": "Replaces values in the file.",
        }
    )
    evidence = {
        "target": described,
        "counterpart": described,
        "match": _release_evidence(release),
    }
    fingerprint = digest({"revision_id": answers.revision_id, "before": before, "answer": answer})
    return (
        action_for(
            answers,
            library_id,
            policy_id,
            facet="release",
            parameters={"fields": values, **which},
            changes=changes,
            evidence_class=EvidenceClass.METADATA_MATCH,
            fingerprint=fingerprint,
            evidence=evidence,
            reasons=reasons,
        ),
        [],
    )


def present_value(answers: Answers, name: str) -> str | None:
    return (answers.tags.get(name) or "").strip() or None


def _before(answers: Answers, name: str) -> str | None:
    """The value as the file has it, or None for a blank one."""
    return None if present_value(answers, name) is None else answers.tags[name]


def describe_file(answers: Answers) -> dict[str, str]:
    return {
        "file_id": str(answers.file_id),
        "revision_id": str(answers.revision_id),
        "path": answers.relative_path,
    }


def _proposal(
    answers: Answers,
    name: str,
    value: str,
    library_id: UUID,
    policy_id: UUID,
    accepted: tuple[Match, MatchField] | None = None,
) -> ProposedAction:
    """A typed value's proposal, or with ``accepted`` a match's."""
    before = _before(answers, name)
    parameters: dict[str, Any] = {"fields": {name: value}}
    described = describe_file(answers)
    evidence: dict[str, Any] = {"target": described, "counterpart": described}
    if accepted is None:
        evidence_class = EvidenceClass.OWNER_TYPED
        answer: dict[str, Any] = {"kind": "value", "value": value}
        reasons = [{"code": "owner_typed", "message": "You typed this value."}]
    else:
        match, chosen = accepted
        evidence_class = EvidenceClass.METADATA_MATCH
        which = {"provider": match.provider, "recording_id": match.recording_id}
        answer = {"kind": "match", **which, "value": value, "replace": chosen.replace}
        parameters |= which
        evidence["match"] = _match_evidence(match)
        reasons = [
            {
                "code": "accepted_match",
                "message": f"Accepted MusicBrainz recording: {match.title} by {match.credit}.",
            },
            {"code": "fills_blank", "message": "The file has no value here."}
            if before is None
            else {
                "code": "replaces_by_choice",
                "message": "Replaces the value in the file.",
            },
        ]
    fingerprint = digest(
        {"revision_id": answers.revision_id, "field": name, "before": before, "answer": answer}
    )
    return action_for(
        answers,
        library_id,
        policy_id,
        facet=name,
        parameters=parameters,
        changes=[{"field": name, "before": before, "after": value}],
        evidence_class=evidence_class,
        fingerprint=fingerprint,
        evidence=evidence,
        reasons=reasons,
    )


def _match_evidence(match: Match) -> dict[str, str]:
    return {
        "provider": match.provider,
        "recording_id": match.recording_id,
        "title": match.title,
        "credit": match.credit,
        "url": match.url,
    }


def action_for(
    answers: Answers,
    library_id: UUID,
    policy_id: UUID | None,
    *,
    facet: str,
    parameters: dict[str, Any],
    changes: list[dict[str, Any]],
    evidence_class: EvidenceClass,
    fingerprint: str,
    evidence: dict[str, Any],
    reasons: list[dict[str, str]],
    basis: ActionBasis = ActionBasis.OWNER,
    action_type: ActionType = ActionType.SET_TAG_FIELDS,
) -> ProposedAction:
    policy_ids = () if policy_id is None else (policy_id,)
    action_key = digest(
        {
            "identity": 1,
            "evaluator_version": EVALUATOR_VERSION,
            "library_id": library_id,
            "type": action_type.value,
            "facet": facet,
            "target_file_id": answers.file_id,
            "target_revision_id": answers.revision_id,
            "parameters": parameters,
            "policies": [str(one) for one in policy_ids],
            "evidence_fingerprint": fingerprint,
        }
    )
    return ProposedAction(
        id=uuid5(ACTION_NAMESPACE, action_key),
        action_key=action_key,
        type=action_type.value,
        facet=facet,
        target_file_id=answers.file_id,
        target_revision_id=answers.revision_id,
        counterpart_file_id=answers.file_id,
        counterpart_revision_id=answers.revision_id,
        parameters=parameters,
        changes=changes,
        basis=basis.value,
        evidence_class=evidence_class.value,
        evidence_fingerprint=fingerprint,
        evidence=evidence,
        reasons=reasons,
        policy_ids=policy_ids,
    )


class TidyError(RuntimeError):
    """A run produced two proposals for one field of one file."""


@dataclass(frozen=True, slots=True)
class Tidying:
    """What tidying and chosen names made of one file's proposals."""

    proposals: list[ProposedAction]
    held: str | None = None
    #: Why the credit needs the owner to look, if it does.
    review: str | None = None
    #: Ids of the match's proposals this replaced, with the tidying one's.
    replaced: dict[UUID, UUID] = dataclass_field(default_factory=dict)
    #: Why a chosen name was not written.
    names_held: tuple[str, ...] = ()


def tidy(
    answers: Answers,
    proposals: list[ProposedAction],
    *,
    library_id: UUID,
    policy_id: UUID | None,
    approved: Collection[UUID] = (),
    rejected: Collection[UUID] = (),
    known: Callable[[str], bool] = lambda _key: False,
    book: Book = EMPTY,
) -> Tidying:
    """Chosen names, then featured artists and versions in one form (ADR-0074, ADR-0078).

    ``proposals`` are everything else this run proposes for the file; ``approved``
    and ``rejected`` the match proposals the owner has decided. ``policy_id`` is
    None when tidying is off.
    """
    if any(p.type == ActionType.QUARANTINE_FILE.value for p in proposals):
        return Tidying(proposals)
    own = {name: present_value(answers, name) for name in _TIDIED}
    mine = [p for p in proposals if p.type == ActionType.SET_TAG_FIELDS.value]
    from_copies = any(
        change["field"] in _TIDIED
        for p in mine
        if p.evidence_class not in _ANSWERED
        for change in p.changes
    )
    turned_down = {p.facet for p in mine if p.id in rejected}

    match = answers.match
    matched: dict[str, str] = {}
    for chosen in match.fields if match else ():
        name = chosen.field
        if (
            name not in answers.typed
            and name not in answers.locked
            and name not in turned_down
            and (own[name] is None or chosen.replace)
            and own[name] != chosen.value
        ):
            matched[name] = chosen.value
    typed = {name: answers.typed[name] for name in _TIDIED if name in answers.typed}
    of_match = [
        p
        for p in mine
        if p.evidence_class == EvidenceClass.METADATA_MATCH.value and p.facet in _TIDIED
    ]

    def rewritten(values: Mapping[str, str | None], used: Match | None) -> Rewrite:
        if policy_id is None:
            return Rewrite("nothing")
        return rewrite(
            values["artist"],
            values["title"],
            used.names if used else (),
            used.version if used else None,
            known,
            _limit("title"),
        )

    def changed(result: Rewrite) -> dict[str, str]:
        return {
            name: value
            for name in _TIDIED
            if (value := getattr(result, name)) is not None and value != own[name]
        }

    values: dict[str, str | None] = {**own, **matched, **typed}
    # With tidying off no guest is moved or added: the match's change stands as it is.
    lost = _lost_guests(own, values, match, book) if matched and policy_id is not None else []
    if lost and "title" not in typed:
        values["title"] = " ".join([values["title"] or "", *(f"(feat. {g})" for g in lost)])

    # An album artist that something else sets, or that the owner settled, is left.
    others = {change["field"] for p in mine for change in p.changes}
    album_artist = present_value(answers, "album_artist")
    settled = "album_artist" in {*answers.typed, *answers.locked, *others}
    named = _named(values | {"album_artist": None if settled else album_artist}, match, book)
    notes = ["artist_name_shared"] if named.shared else []
    released = any(
        p.facet == "release" and any(c["field"] == "album_artist" for c in p.changes) for p in mine
    )
    if released:
        would = _named(values | {"album_artist": album_artist}, match, book)
        if any(use.field == "album_artist" for use in would.used):
            notes.append("artist_name_waits_for_release")
    used = named.used
    # With tidying off and no name to write, nothing here has a say.
    if policy_id is None and not used:
        return Tidying(proposals, names_held=tuple(notes))

    def left(proposed: list[ProposedAction], **why: Any) -> Tidying:
        return Tidying(proposed, names_held=tuple(notes), **why)

    # Without tidying's own proposal these would take a featured artist away.
    unsafe = [p for p in of_match if lost != [] and p.id not in {*approved, *rejected}]
    safe = [p for p in proposals if p not in unsafe]
    if lost is None:
        return left(safe, review="credit_unclear")
    as_named = {name: named.values[name] for name in _TIDIED}
    # Tidying reads the credit under the names the values now have, on this run and the next.
    credit = None if match is None else _renamed(match, as_named, book)
    if used:
        match = credit
    result = rewritten(as_named, credit)
    carried = bool(lost) and result.status == "nothing"
    tidied = carried or result.status == "rewrite"
    if result.status == "nothing" and not tidied and not used:
        return left(safe)
    if from_copies:
        return left(safe, held="credit_waits_for_copy")
    review = None
    if result.status == "review":
        # A name can be written on its own, as long as no guest rides on the rewrite.
        if not used or lost:
            return left(safe, review=result.reason)
        review, result = result.reason, Rewrite("nothing")
    if result.status == "nothing":
        result = Rewrite(
            "rewrite",
            as_named["artist"],
            as_named["title"],
            guests=" & ".join(lost) if carried else None,
        )
    if any(
        len(value) > _limit(use.field)
        or len(answers.tags.get(use.field) or "") >= _limit(use.field)
        for use in used
        if (value := named.values[use.field]) is not None
    ):
        return left(safe, review="too_long")
    after = changed(result)
    if not tidied:
        # Only what a name changed; the rest stays with its own proposal.
        after = {name: value for name, value in after.items() if name in {u.field for u in used}}
    if carried or not tidied:
        # The owner's own proposal writes what was typed.
        after = {name: value for name, value in after.items() if value != typed.get(name)}
    if any(use.field == "album_artist" for use in used):
        after["album_artist"] = named.values["album_artist"] or ""
    if match is not None and not lost and not used:
        # A match that changes nothing here must not change the proposal's identity.
        plain = rewritten(own | typed, None)
        if plain.status == "rewrite" and changed(plain) == after:
            match, matched, result, values = None, {}, plain, {**own, **typed}
    # What an approval already writes is left to it.
    for p in of_match:
        if p.id in approved and after.get(p.facet) == p.changes[0]["after"]:
            del after[p.facet]
    if after.keys() & typed.keys():
        return left(safe, held="credit_typed_value_kept")
    if after.keys() & answers.locked:
        return left(safe, held="kept_by_rule" if after.keys() & answers.kept else "field_locked")
    # A match proposal that says otherwise than the result would undo it.
    dropped = [
        p
        for p in of_match
        if p.facet in after
        or (
            p.id not in rejected
            and p.changes[0]["after"] != (getattr(result, p.facet) or own[p.facet])
        )
    ]
    if any(p.id in approved for p in dropped):
        return left(safe, held="credit_approved_change_kept") if after else left(safe)
    if not after:
        return left([p for p in proposals if p not in dropped], review=review)

    action = _credit_proposal(
        answers,
        result,
        after,
        values,
        match,
        used,
        carries_match=bool(after.keys() & matched.keys()),
        library_id=library_id,
        # A proposal rests on the credit rule set only if tidying changed something.
        policy_id=policy_id if tidied else None,
    )
    kept = [p for p in proposals if p not in dropped]
    # Conflicts are found by facet, so this pair would not be seen as one.
    if any(
        change["field"] in after
        for p in kept
        if p.type == ActionType.SET_TAG_FIELDS.value
        for change in p.changes
    ):
        raise TidyError(f"Two proposals for one field of file {answers.file_id}.")
    return left([*kept, action], replaced={p.id: action.id for p in dropped}, review=review)


def _limit(name: str) -> int:
    """The longest value of ``name`` that is certainly whole."""
    limit = column_limit(FileTags, name)
    assert limit is not None  # noqa: S101
    return limit - 1


def _named(values: Mapping[str, str | None], match: Match | None, book: Book) -> Named:
    if match is None:
        return apply_names(values, None, "", book)
    return apply_names(values, match.artists, match.provider, book)


def _renamed(match: Match, values: Mapping[str, str | None], book: Book) -> Match:
    """The match with each chosen name the values hold in its credit."""
    text = f"{values['artist'] or ''} {values['title'] or ''}"
    names = list(match.names)
    for number, artist in enumerate(match.artists):
        chosen = book.mappings.get((match.provider, artist.artist_id or ""))
        if chosen is not None and chosen.name in text:
            names[number] = (chosen.name, names[number][1])
    return replace(match, names=tuple(names))


def _one_name_each(match: Match | None, book: Book) -> Callable[[str], list[str]]:
    """The words of a value, with every name of a mapped artist as one word."""
    tokens: dict[str, str] = {}
    for number, artist in enumerate(match.artists if match else ()):
        identity = (match.provider if match else "", artist.artist_id or "")
        chosen = book.mappings.get(identity)
        if chosen is None:
            continue
        for name in (artist.name, artist.provider_name, chosen.name, *chosen.change, *chosen.keep):
            if said := " ".join(words(name)):
                tokens[said] = f"\x00{number}"
    if not tokens:
        return words
    longest = "|".join(map(re.escape, sorted(tokens, key=len, reverse=True)))
    pattern = re.compile(rf"(?<!\S)(?:{longest})(?!\S)")
    return lambda value: pattern.sub(lambda m: tokens[m[0]], " ".join(words(value))).split()


def _lost_guests(
    own: Mapping[str, str | None],
    values: Mapping[str, str | None],
    match: Match | None,
    book: Book,
) -> list[str] | None:
    """Featured artists of the file or the match that ``values`` no longer name.

    None when the file's own cannot be read and the new values name none at all.
    """
    written = guests_in(own["artist"], own["title"])
    after = f"{values['artist'] or ''} {values['title'] or ''}"
    if written is None:
        return [] if guests_in(values["artist"], values["title"]) else None
    written += by_role(match.names)[1] if match else []
    read = _one_name_each(match, book)
    said = read(after)
    found = {*said, *(one + two for one, two in pairwise(said))}
    lost: list[str] = []
    for guest in written:
        if not (set(read(guest)) <= found or key(guest) in found) and all(
            read(guest) != read(other) and key(guest) != key(other) for other in lost
        ):
            lost.append(guest)
    return lost


def _credit_proposal(
    answers: Answers,
    result: Rewrite,
    after: Mapping[str, str],
    values: Mapping[str, str | None],
    match: Match | None,
    used: Sequence[NameUse],
    *,
    carries_match: bool,
    library_id: UUID,
    policy_id: UUID | None,
) -> ProposedAction:
    described = describe_file(answers)
    evidence: dict[str, Any] = {
        "target": described,
        "counterpart": described,
        "credit": {
            "guests": result.guests,
            "from": dict(values),
            "moved": result.moved,
            "version_changed": result.version_changed,
        },
    }
    identity: dict[str, Any] = {
        "revision_id": answers.revision_id,
        "before": {name: present_value(answers, name) for name in _TIDIED},
        "engine": ENGINE,
    }
    if match is not None:
        evidence["match"] = _match_evidence(match)
        identity["match"] = {
            "recording_id": match.recording_id,
            "credit": [[key(name), joinphrase] for name, joinphrase in match.names],
        }
    reasons: list[dict[str, str]] = []
    if used:
        named = [
            {
                "provider": use.identity[0],
                "artist_id": use.identity[1],
                "from": use.written,
                "to": use.name,
            }
            for use in used
        ]
        evidence["artists"] = sorted({":".join(use.identity) for use in used})
        evidence["names"] = named
        identity["names"] = [[n["provider"], n["artist_id"], n["from"], n["to"]] for n in named]
        reasons += [
            {"code": "chosen_name", "message": f"You chose {name} as this artist's name."}
            for name in dict.fromkeys(use.name for use in used)
        ]
    if result.moved:
        reasons.append(
            {
                "code": "credit_moved",
                "message": f"Moved {result.guests} from the artist to the title.",
            }
        )
    elif result.guests:
        reasons.append(
            {
                "code": "credit_form",
                "message": f"Wrote the featured artist as (feat. {result.guests}).",
            }
        )
    if result.version_changed:
        reasons.append(
            {"code": "version_in_parentheses", "message": "Put the version in parentheses."}
        )
    if carries_match:
        reasons.append(
            {
                "code": "match_spelling",
                "message": "This also uses the accepted MusicBrainz spelling.",
            }
        )
    return action_for(
        answers,
        library_id,
        policy_id,
        facet="credit",
        parameters={"fields": dict(after)},
        changes=[
            {"field": name, "before": _before(answers, name), "after": value}
            for name, value in after.items()
        ],
        evidence_class=EvidenceClass.ARTIST_MAPPING if used else EvidenceClass.CREDIT_FORMAT,
        fingerprint=digest(identity),
        evidence=evidence,
        reasons=reasons,
        basis=ActionBasis.OWNER if carries_match or used else ActionBasis.POLICY,
    )
