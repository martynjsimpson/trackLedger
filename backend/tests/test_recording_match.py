"""Owner's positive padding example and negative continuous-mix example."""

import numpy as np

from trackledger.analysis.recording_match import RATE, RecordingRules, evaluate, measure


def test_padding_and_album_transition() -> None:
    rng = np.random.default_rng(37)
    track = rng.integers(-18000, 18000, size=(12 * RATE, 2), dtype=np.int16)
    padded = np.pad(track, ((RATE, round(1.6 * RATE)), (0, 0)))
    evidence = measure(track, padded)
    assert evaluate(RecordingRules(audio=True), evidence, audio=True, tags=False)[0] == "Audio"
    assert evidence["leading"] == 1 and evidence["trailing"] == 1.6
    assert (
        evaluate(RecordingRules(audio=True, trailing=1), evidence, audio=True, tags=False)[0]
        is None
    )
    alternate = track.copy()
    alternate[-RATE:] //= 2
    alternate[-RATE:] += rng.integers(-10000, 10000, size=(RATE, 2), dtype=np.int16)
    evidence = measure(track, alternate)
    assert evidence["weakest_at"] >= 11
    assert evaluate(RecordingRules(tags=True), evidence, audio=False, tags=True)[0] is None


def test_quiet_transition_must_pass_the_configured_ending_threshold() -> None:
    rng = np.random.default_rng(38)
    source = rng.integers(-10000, 10000, size=(12 * RATE, 2), dtype=np.int16)
    mix = source.copy()
    mix[-RATE:] += rng.integers(-1800, 1800, size=(RATE, 2), dtype=np.int16)
    evidence = measure(source, mix)
    assert evidence["score"] > 0.99
    assert 0.88 < evidence["ending_score"] < 0.99
    method, reason = evaluate(RecordingRules(audio=True), evidence, audio=True, tags=False)
    assert method is None and "ending" in reason
