"""The proposal rules (ADR-0029, ADR-0031) as the pure function they are."""

from __future__ import annotations

import uuid
from typing import TYPE_CHECKING, Any

import pytest

from trackledger.analysis.keeper import KeeperCandidate
from trackledger.persistence.planning import PolicyKind
from trackledger.planning.answers import Answers, Cover, Match, MatchField
from trackledger.planning.evaluate import (
    Artwork,
    Decision,
    EqualityGroup,
    EquivalentPair,
    Member,
    Rules,
    Suggestion,
    Unit,
    UnitResult,
    evaluate_unit,
)
from trackledger.planning.rules import default_rules

if TYPE_CHECKING:
    from collections.abc import Callable

    from trackledger.config import Settings

QUARANTINE = "quarantine_file"
TAGS = "set_tag_fields"


@pytest.fixture
def rules(make_settings: Callable[..., Settings]) -> Rules:
    settings = make_settings()
    eligibility, ranking, metadata = (
        default_rules(kind, settings)
        for kind in (
            PolicyKind.DUPLICATE_ELIGIBILITY,
            PolicyKind.KEEPER_RANKING,
            PolicyKind.METADATA_PREFERENCE,
        )
    )
    return Rules(
        library_id=uuid.UUID(int=1),
        policy_ids=(uuid.UUID(int=2), uuid.UUID(int=3), uuid.UUID(int=4)),
        eligibility=eligibility,
        ranking=ranking,
        metadata=metadata,
    )


def member(
    path: str,
    *,
    art: tuple[Artwork, ...] = (),
    codec: str = "mp3",
    bitrate: int = 320_000,
    bitrate_source: str = "frame_header",
    state: str = "present",
    parse_status: str = "ok",
    **tags: str,
) -> Member:
    file_id = uuid.uuid5(uuid.NAMESPACE_URL, path)
    revision_id = uuid.uuid5(file_id, "revision")
    return Member(
        candidate=KeeperCandidate(
            file_id=file_id,
            revision_id=revision_id,
            relative_path=path,
            size_bytes=1000,
            sha256="0" * 64,
            parse_status=parse_status,
            container="mp3",
            audio_codec=codec,
            lossless=False,
            bit_depth=None,
            bitrate_bps=bitrate,
            bitrate_source=bitrate_source,
            sample_rate_hz=44_100,
            channels=2,
            duration_seconds=200.0,
            tags=dict(tags),
            artwork_count=len(art),
        ),
        state=state,
        kind="audio_supported",
        current_revision_id=revision_id,
        artwork=art,
    )


def fid(m: Member) -> uuid.UUID:
    return m.candidate.file_id


def ids(*members: Member) -> tuple[tuple[uuid.UUID, uuid.UUID], ...]:
    return tuple((m.candidate.file_id, m.candidate.revision_id) for m in members)


def group(*members: Member, relation: str = "bytes", key: str = "g") -> EqualityGroup:
    return EqualityGroup(key, relation, ids(*members))


def pair(a: Member, b: Member, *, automatic: bool = False, key: str = "pair") -> EquivalentPair:
    first, second = ids(a, b)
    return EquivalentPair(key, automatic, (first, second))


def decided(m: Member, disposition: str, key: str = "g") -> Decision:
    return Decision(key, fid(m), m.candidate.revision_id, disposition, "owner")


def answered(
    target: Member, source: Member, name: str, value: str, intent: str = "accepted"
) -> Suggestion:
    return Suggestion(
        fid(target),
        target.candidate.revision_id,
        fid(source),
        source.candidate.revision_id,
        name,
        value,
        None,
        intent,
    )


def unit(*members: Member, **kwargs: Any) -> Unit:
    kwargs.setdefault("groups", (group(*members),) if not kwargs.get("pairs") else ())
    return Unit(members={m.candidate.revision_id: m for m in members}, **kwargs)


def quarantined(result: UnitResult) -> dict[uuid.UUID, uuid.UUID]:
    """``{target file: retained file}``."""
    return {a.target_file_id: a.counterpart_file_id for a in result.actions if a.type == QUARANTINE}


def changes(result: UnitResult, facet: str) -> list[dict[str, Any]]:
    return sorted(
        (c for a in result.actions if a.facet == facet for c in a.changes),
        key=lambda c: (c["field"], str(c["after"])),
    )


def held(result: UnitResult) -> set[str]:
    return {code for code, _key in result.held}


# Two copies where the first is better tagged, so the ranking keeps it.
def best(**tags: str) -> Member:
    defaults = {"artist": "A", "title": "T", "album": "L", "comment": "c", "bpm": "1"}
    merged: dict[str, Any] = defaults | tags
    return member("a.mp3", **merged)


class TestHolds:
    @pytest.mark.parametrize(
        ("other", "extra", "reason"),
        [
            ({"state": "missing"}, {}, "evidence_out_of_date"),
            ({}, {"stale": True}, "stale_decision"),
            ({}, {"distinct": True}, "marked_distinct"),
        ],
    )
    def test_a_doubtful_set_proposes_nothing_at_all(
        self, rules: Rules, other: dict[str, Any], extra: dict[str, bool], reason: str
    ) -> None:
        keeper = best()
        # A blank the metadata rules would otherwise fill, and an owner removal.
        copy = member("b.mp3", genre="House", **other)
        decisions: list[Decision] = [decided(copy, "unwanted")]
        if extra.get("stale"):
            decisions.append(Decision("g", fid(keeper), uuid.uuid4(), "keeper", "owner"))
        distinct = (
            ((keeper.candidate.revision_id, copy.candidate.revision_id),)
            if extra.get("distinct")
            else ()
        )

        result = evaluate_unit(
            unit(keeper, copy, decisions=tuple(decisions), distinct=distinct), rules
        )

        assert result.actions == []
        assert held(result) == {reason}
        assert result.sets_held == 1

    def test_copies_that_cannot_be_compared_are_held_not_guessed(self, rules: Rules) -> None:
        low = member("a.m4a", codec="aac", bitrate=128_000, bitrate_source="container", title="T")
        high = member("b.m4a", codec="aac", bitrate=256_000, bitrate_source="container")

        result = evaluate_unit(unit(low, high, pairs=(pair(low, high),)), rules)

        assert result.actions == []
        assert held(result) == {"quality_incomparable"}


class TestOwnerDecisions:
    @pytest.mark.parametrize("disposition", ["keeper", "retain"])
    def test_a_protected_copy_is_never_a_quarantine_target(
        self, rules: Rules, disposition: str
    ) -> None:
        ranked_first, chosen = best(), member("b.mp3")
        # Recorded in another group: protection follows the file.
        result = evaluate_unit(
            unit(ranked_first, chosen, decisions=(decided(chosen, disposition, key="elsewhere"),)),
            rules,
        )

        assert fid(chosen) not in quarantined(result)

    def test_the_owners_keeper_overrides_the_ranking(self, rules: Rules) -> None:
        ranked_first, chosen = best(), member("b.mp3")

        result = evaluate_unit(
            unit(ranked_first, chosen, decisions=(decided(chosen, "keeper"),)), rules
        )

        assert quarantined(result) == {fid(ranked_first): fid(chosen)}

    def test_protected_and_unwanted_at_once_is_held(self, rules: Rules) -> None:
        keeper, torn = best(), member("b.mp3")
        decisions = (decided(torn, "retain"), decided(torn, "unwanted", key="elsewhere"))

        result = evaluate_unit(unit(keeper, torn, decisions=decisions), rules)

        assert quarantined(result) == {}
        assert "contradictory_decisions" in held(result)

    def test_every_copy_unwanted_removes_none_of_them(self, rules: Rules) -> None:
        a, b = best(), member("b.mp3")
        decisions = (decided(a, "unwanted"), decided(b, "unwanted"))

        assert evaluate_unit(unit(a, b, decisions=decisions), rules).actions == []

    def test_an_unwanted_copy_with_no_recommendation_names_only_a_survivor(
        self, rules: Rules
    ) -> None:
        # The owner's keeper cannot play, so no copy is recommended.
        broken = member("a.mp3", parse_status="error")
        good, unwanted = member("b.mp3"), member("c.mp3")
        decisions = (decided(broken, "keeper"), decided(unwanted, "unwanted"))

        result = evaluate_unit(unit(broken, good, unwanted, decisions=decisions), rules)

        (action,) = result.actions
        assert (action.target_file_id, action.counterpart_file_id) == (fid(unwanted), fid(good))
        assert action.basis == "owner"
        messages = {r["code"]: r["message"] for r in action.reasons}
        assert "a.mp3, is not playable" in messages["surviving_copy_keeper_not_playable"]
        assert "keeper_not_playable" in held(result)

    def test_a_survivor_kept_in_another_group_is_named_as_that(self, rules: Rules) -> None:
        kept, other = member("a.mp3"), member("b.mp3")
        # The keeper choice was made in a group this set is not.
        decisions = (
            decided(kept, "unwanted"),
            decided(other, "unwanted"),
            decided(kept, "keeper", "elsewhere"),
        )

        result = evaluate_unit(unit(kept, other, decisions=decisions), rules)

        removal = next(a for a in result.actions if a.target_file_id == fid(other))
        assert "surviving_copy_kept_elsewhere" in {r["code"] for r in removal.reasons}

    def test_an_unplayable_file_is_never_what_survives(self, rules: Rules) -> None:
        broken = member("a.mp3", parse_status="error")
        only_good = member("b.mp3")

        result = evaluate_unit(
            unit(broken, only_good, decisions=(decided(only_good, "unwanted"),)), rules
        )

        assert quarantined(result) == {}


class TestEvidence:
    def test_a_pair_never_extends_an_equality_group(self, rules: Rules) -> None:
        a, b, c = best(), member("b.mp3"), member("c.mp3")

        result = evaluate_unit(unit(a, b, c, groups=(group(a, b),), pairs=(pair(b, c),)), rules)

        assert all({x.target_file_id, x.counterpart_file_id} != {fid(a), fid(c)}
                   for x in result.actions)  # fmt: skip
        assert quarantined(result)[fid(b)] == fid(a)

    def test_a_rule_accepted_pair_is_not_removed_without_review(self, rules: Rules) -> None:
        a, b = best(), member("b.mp3", bitrate=128_000)

        result = evaluate_unit(unit(a, b, pairs=(pair(a, b, automatic=True),)), rules)

        assert quarantined(result) == {}
        assert held(result) == {"rule_accepted_pair_needs_review"}

    def test_a_confirmed_pair_is_removed_and_labelled_as_such(self, rules: Rules) -> None:
        a, b = best(), member("b.mp3", bitrate=128_000)

        (action,) = evaluate_unit(unit(a, b, pairs=(pair(a, b),)), rules).actions

        assert (action.target_file_id, action.evidence_class) == (fid(b), "owner_confirmed")


class TestMetadata:
    def test_only_blanks_are_filled_and_spelling_is_never_chosen(self, rules: Rules) -> None:
        keeper = best(genre="house")
        donor = member("b.mp3", genre="House", musical_key="8A", title="  T  ")

        result = evaluate_unit(unit(keeper, donor), rules)

        assert changes(result, "genre") == []
        assert changes(result, "title") == []
        assert changes(result, "musical_key") == [
            {"field": "musical_key", "before": None, "after": "8A"}
        ]

    def test_each_competing_value_is_its_own_proposal_up_to_the_limit(self, rules: Rules) -> None:
        def donors(count: int) -> list[Member]:
            return [member(f"d{n}.mp3", genre=f"G{n}") for n in range(count)]

        five = evaluate_unit(unit(best(), *donors(5)), rules)
        six = evaluate_unit(unit(best(), *donors(6)), rules)

        assert [c["after"] for c in changes(five, "genre")] == ["G0", "G1", "G2", "G3", "G4"]
        assert changes(six, "genre") == []
        assert "too_many_competing_values" in held(six)

    def test_a_copy_from_another_release_lends_no_release_fields(self, rules: Rules) -> None:
        compilation = member("b.mp3", album="Hits", year="2004", art=(cover("c"),))

        result = evaluate_unit(unit(best(), compilation), rules)

        assert changes(result, "release") == []
        assert changes(result, "artwork") == []

    def test_disagreeing_donors_give_one_release_proposal_each(self, rules: Rules) -> None:
        one = member("b.mp3", year="1999", track_number="3")
        two = member("c.mp3", year="2004")

        result = evaluate_unit(unit(best(), one, two), rules)

        releases = [a.changes for a in result.actions if a.facet == "release"]
        assert sorted(sorted(c["after"] for c in one) for one in releases) == [
            ["1999", "3"],
            ["2004"],
        ]

    @pytest.mark.parametrize(
        ("first", "second", "proposals"),
        [
            (
                {"album": "L", "year": "1999"},
                {"album": "L", "track_number": "3"},
                [["1999", "3"]],
            ),
            ({"year": "1999"}, {"track_number": "3"}, [["1999"], ["3"]]),
            (
                {"album": "L", "year": "1999", "track_number": "3"},
                {"album": "L", "year": "2004"},
                [["1999", "3"], ["2004"]],
            ),
        ],
    )
    def test_release_details_merge_only_for_agreeing_copies_of_one_album(
        self,
        rules: Rules,
        first: dict[str, Any],
        second: dict[str, Any],
        proposals: list[list[str]],
    ) -> None:
        keeper = best()
        result = evaluate_unit(
            unit(keeper, member("b.mp3", **first), member("c.mp3", **second)), rules
        )

        releases = [a.changes for a in result.actions if a.facet == "release"]
        assert sorted(sorted(c["after"] for c in one) for one in releases) == proposals

    def test_a_merged_release_records_every_copy_it_drew_from(self, rules: Rules) -> None:
        keeper = best()
        one = member("b.mp3", album="L", year="1999")
        two = member("c.mp3", album="L", track_number="3")

        result = evaluate_unit(unit(keeper, one, two), rules)

        (merged,) = [a for a in result.actions if a.facet == "release"]
        assert merged.evidence["field_sources"] == {
            "year": [str(fid(one))],
            "track_number": [str(fid(two))],
        }
        assert set(merged.evidence["source_revisions"]) == {str(fid(one)), str(fid(two))}
        # Neither copy may be removed before what it lends has been taken.
        removals = [a for a in result.actions if a.type == QUARANTINE]
        assert [a.depends_on for a in removals] == [(merged.id,), (merged.id,)]

    def test_a_possibly_truncated_value_is_not_copied(self, rules: Rules) -> None:
        keeper = member("a.mp3", artist="A", title="T", album="L", comment="c")
        donor = member("b.mp3", year="1" * 31, genre="House")

        result = evaluate_unit(unit(keeper, donor), rules)

        assert changes(result, "release") == []
        assert changes(result, "genre") != []
        assert "value_may_be_truncated" in held(result)
        assert result.sets_held == 0

    def test_a_declined_value_is_not_proposed_again(self, rules: Rules) -> None:
        keeper, donor = best(), member("b.mp3", genre="House")
        declined = {donor.candidate.revision_id: frozenset({("genre", "House")})}

        result = evaluate_unit(unit(keeper, donor, declined=declined), rules)

        assert changes(result, "genre") == []

    def test_a_declined_image_is_not_taken_from_an_accepted_suggestion(self, rules: Rules) -> None:
        keeper, donor = best(), member("b.mp3", art=(cover("a" * 64),))
        accepted = Suggestion(
            *ids(keeper)[0], *ids(donor)[0], "artwork", None, "a" * 64, "accepted"
        )
        declined = {donor.candidate.revision_id: frozenset({("artwork", "a" * 64)})}

        result = evaluate_unit(
            unit(keeper, donor, suggestions=(accepted,), declined=declined), rules
        )

        assert changes(result, "artwork") == []

    def test_a_declined_value_no_longer_keeps_its_copy(self, rules: Rules) -> None:
        keeper = member("a.m4a", artist="A", title="T", album="L", comment="c", genre="g")
        donor = member("b.mp3", artist="A", title="T", track_number="A1")
        declined = {donor.candidate.revision_id: frozenset({("track_number", "A1")})}

        held_back = evaluate_unit(unit(keeper, donor), rules)
        result = evaluate_unit(unit(keeper, donor, declined=declined), rules)

        assert fid(donor) not in quarantined(held_back)
        assert quarantined(result) == {fid(donor): fid(keeper)}

    def test_a_declined_year_leaves_the_other_release_fields_proposed(self, rules: Rules) -> None:
        keeper = member("a.mp3", artist="A", title="T", comment="c", bpm="1", genre="g")
        donor = member("b.mp3", album="L", year="1999")
        declined = {keeper.candidate.revision_id: frozenset({("year", "1999")})}

        result = evaluate_unit(unit(keeper, donor, declined=declined), rules)

        assert [c["field"] for c in changes(result, "release")] == ["album"]

    @pytest.mark.parametrize("source", ["typed", "match"])
    def test_a_decline_does_not_limit_a_typed_or_matched_value(
        self, rules: Rules, source: str
    ) -> None:
        keeper, donor = best(), member("b.mp3", genre="House")
        chosen = Answers(
            file_id=fid(keeper),
            revision_id=keeper.candidate.revision_id,
            relative_path="a.mp3",
            tags=dict(keeper.candidate.tags),
            typed={"genre": "House"} if source == "typed" else {},
            locked=frozenset(),
            match=(
                Match(
                    provider="musicbrainz",
                    recording_id=str(uuid.UUID(int=9)),
                    title="T",
                    credit="A",
                    url="u",
                    fields=(MatchField(field="genre", value="House", replace=True),),
                )
                if source == "match"
                else None
            ),
        )
        declined = {donor.candidate.revision_id: frozenset({("genre", "House")})}

        result = evaluate_unit(
            unit(keeper, donor, declined=declined, answers={fid(keeper): chosen}), rules
        )

        assert [c["after"] for c in changes(result, "genre")] == ["House"]

    def test_an_accepted_value_replaces_an_existing_one_on_the_owners_authority(
        self, rules: Rules
    ) -> None:
        keeper, donor = best(genre="Pop"), member("b.mp3", genre="House")

        result = evaluate_unit(
            unit(keeper, donor, suggestions=(answered(keeper, donor, "genre", "House"),)), rules
        )

        (action,) = [a for a in result.actions if a.facet == "genre"]
        assert action.basis == "owner"
        assert action.changes == [{"field": "genre", "before": "Pop", "after": "House"}]

    def test_the_front_cover_beats_a_larger_other_picture(self, rules: Rules) -> None:
        donor = member(
            "b.mp3", art=(cover("big", picture_type=4, side=900), cover("front", side=100))
        )

        result = evaluate_unit(unit(best(), donor), rules)

        assert changes(result, "artwork") == [
            {"field": "artwork", "before": None, "after": "front"}
        ]

    def test_removal_waits_for_what_is_taken_from_the_copy(self, rules: Rules) -> None:
        donor = member("b.mp3", genre="House")

        result = evaluate_unit(unit(best(), donor), rules)

        (removal,) = [a for a in result.actions if a.type == QUARANTINE]
        (transfer,) = [a for a in result.actions if a.type == TAGS]
        assert removal.depends_on == (transfer.id,)
        assert transfer.depends_on == ()


def cover(sha: str, *, picture_type: int = 3, side: int = 500) -> Artwork:
    return Artwork(sha, picture_type, 0, side, side, 1000)


class TestIdentity:
    def test_the_order_facts_arrive_in_does_not_change_the_ids(self, rules: Rules) -> None:
        a, b, c = best(), member("b.mp3", genre="House"), member("c.mp3")
        one, two = group(a, b, c, key="one"), group(a, b, relation="payload", key="two")

        forward = evaluate_unit(unit(a, b, c, groups=(one, two)), rules)
        backward = evaluate_unit(
            unit(c, b, a, groups=(two, group(c, b, a, key="one"))),
            rules,
        )

        assert forward.actions != []
        assert [x.id for x in forward.actions] == [x.id for x in backward.actions]

    def test_a_tag_rewritten_under_the_same_revision_changes_the_ids(self, rules: Rules) -> None:
        keeper = best()

        def ids_for(copy: Member) -> set[uuid.UUID]:
            return {a.id for a in evaluate_unit(unit(keeper, copy), rules).actions}

        before = ids_for(member("b.mp3"))

        assert ids_for(member("b.mp3", disc_number="1")).isdisjoint(before)
        assert ids_for(member("b.mp3")) == before


def from_owner(
    target: Member,
    *,
    typed: dict[str, str] | None = None,
    locked: tuple[str, ...] = (),
    matched: dict[str, str] | None = None,
) -> dict[uuid.UUID, Answers]:
    match = None
    if matched is not None:
        fields = tuple(MatchField(name, value, True) for name, value in matched.items())
        match = Match("musicbrainz", str(uuid.UUID(int=9)), "T", "A", "https://x", fields)
    c = target.candidate
    return {
        c.file_id: Answers(
            c.file_id,
            c.revision_id,
            c.relative_path,
            c.tags,
            typed or {},
            frozenset(locked),
            match,
        )
    }


class TestOwnerAnswers:
    """How the owner's answers sit beside what copies offer (ADR-0060 to 0062)."""

    keeper = staticmethod(lambda: member("a.mp3", title="T"))
    donor = staticmethod(
        lambda: member("b.mp3", bitrate=128_000, artist="A", album="L", year="1999")
    )

    def settle(self, rules: Rules, **answers: Any) -> UnitResult:
        keeper, donor = self.keeper(), self.donor()
        given = unit(
            keeper,
            donor,
            groups=(group(keeper, donor),),
            decisions=(decided(keeper, "keeper"),),
            answers=from_owner(keeper, **answers) if answers else {},
        )
        return evaluate_unit(given, rules)

    def tags(self, result: UnitResult) -> dict[str, list[tuple[str, str]]]:
        found: dict[str, list[tuple[str, str]]] = {}
        for action in result.actions:
            if action.type == TAGS:
                for change in action.changes:
                    found.setdefault(change["field"], []).append(
                        (action.evidence_class, change["after"])
                    )
        return found

    def test_a_typed_value_wins_and_the_same_value_keeps_the_copys_proposal(
        self, rules: Rules
    ) -> None:
        plain = {a.facet: a.id for a in self.settle(rules).actions}

        other = self.tags(self.settle(rules, typed={"artist": "B"}))
        same = self.settle(rules, typed={"artist": "A"})

        assert other["artist"] == [("owner_typed", "B")]
        assert {a.facet: a.id for a in same.actions} == plain

    def test_a_match_that_disagrees_with_a_copy_stands_beside_it_but_not_twice(
        self, rules: Rules
    ) -> None:
        differs = self.tags(self.settle(rules, matched={"artist": "B"}))
        agrees = self.tags(self.settle(rules, matched={"artist": "A"}))

        assert sorted(value for _, value in differs["artist"]) == ["A", "B"]
        assert len(agrees["artist"]) == 1

    def test_a_lock_holds_back_the_whole_release_proposal(self, rules: Rules) -> None:
        result = self.settle(rules, locked=("year",))

        assert set(self.tags(result)) == {"artist"}
        assert [code for code, _ in result.held] == ["field_locked"]
        assert result.sets_held == 0

    def test_a_match_is_held_for_a_copy_that_is_to_be_removed(self, rules: Rules) -> None:
        keeper, donor = self.keeper(), self.donor()
        given = unit(
            keeper,
            donor,
            groups=(group(keeper, donor),),
            decisions=(decided(keeper, "keeper"),),
            answers=from_owner(donor, matched={"artist": "Z"}),
        )

        result = evaluate_unit(given, rules)

        assert "match_on_copy_to_remove" in [code for code, _ in result.held]
        assert ("metadata_match", "Z") not in self.tags(result).get("artist", [])

    @pytest.mark.parametrize("answers", [{"typed": {"artist": "B"}}, {"locked": ("artist",)}])
    def test_an_accepted_transfer_into_a_settled_field_is_counted_not_used(
        self, rules: Rules, answers: dict[str, Any]
    ) -> None:
        keeper, donor = self.keeper(), self.donor()
        given = unit(
            keeper,
            donor,
            groups=(group(keeper, donor),),
            decisions=(decided(keeper, "keeper"),),
            suggestions=(answered(keeper, donor, "artist", "A"),),
            answers=from_owner(keeper, **answers),
        )

        result = evaluate_unit(given, rules)

        assert "accepted_suggestion_overruled" in [code for code, _ in result.held]
        assert "A" not in [v for _, v in self.tags(result).get("artist", [])]

    def test_an_accepted_transfer_between_files_no_longer_copies_is_counted(
        self, rules: Rules
    ) -> None:
        keeper, donor = self.keeper(), self.donor()
        stranger = member("c.mp3")
        given = unit(
            keeper,
            donor,
            stranger,
            groups=(group(keeper, donor),),
            decisions=(decided(keeper, "keeper"),),
            suggestions=(answered(stranger, donor, "artist", "A"),),
        )

        result = evaluate_unit(given, rules)

        assert ("accepted_suggestion_not_copies", f"file:{fid(stranger)}") in result.held


def test_keeping_a_cover_overrules_an_image_accepted_from_a_copy(rules: Rules) -> None:
    keeper, donor = best(), member("b.mp3", art=(cover("a" * 64),))
    accepted = Suggestion(*ids(keeper)[0], *ids(donor)[0], "artwork", None, "a" * 64, "accepted")
    kept = Answers(
        file_id=fid(keeper),
        revision_id=keeper.candidate.revision_id,
        relative_path=keeper.candidate.relative_path,
        tags={},
        typed={},
        locked=frozenset(),
        match=None,
        cover=Cover("keep"),
    )

    result = evaluate_unit(
        unit(keeper, donor, suggestions=(accepted,), answers={fid(keeper): kept}), rules
    )

    assert changes(result, "artwork") == []
    assert "accepted_suggestion_overruled" in held(result)
