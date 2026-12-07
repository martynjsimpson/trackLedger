"""The artwork store: hostile images, failures, and what is left behind.

An embedded picture is untrusted data from the owner's own library, and an image
decoder is the classic place for a decompression bomb to exhaust memory. The
store's docstring promises four things: bounded input, Pillow's guard left on,
original bytes never re-encoded, and a decode failure that costs one thumbnail
rather than a file or a scan. Before this file only the happy path was exercised
indirectly through the scanner, so none of those promises had been checked.

The bomb is built at test time, not committed: a 11,000 by 11,000 one-bit PNG is a
few kilobytes on disk and claims 121 million pixels.
"""

from __future__ import annotations

import hashlib
import io
from typing import TYPE_CHECKING

import pytest
from PIL import Image
from sqlalchemy import func, select

from trackledger.catalogue.artwork import MAX_THUMBNAIL_PIXELS, THUMBNAIL_SIZE, ArtworkStore
from trackledger.catalogue.readers.base import (
    MAX_ARTWORK_BYTES,
    ArtworkObservation,
    artwork_from_bytes,
    sniff_mime,
)
from trackledger.persistence.catalogue import Asset

if TYPE_CHECKING:
    from pathlib import Path

    from sqlalchemy.orm import Session


def _png(width: int = 64, height: int = 64, mode: str = "RGB") -> bytes:
    buffer = io.BytesIO()
    Image.new(mode, (width, height)).save(buffer, format="PNG")
    return buffer.getvalue()


def _observation(data: bytes, mime_type: str | None = "image/png") -> ArtworkObservation:
    observed = artwork_from_bytes(data, position=0, source="test", mime_type=mime_type)
    assert observed is not None
    return observed


@pytest.fixture
def assets(tmp_path: Path) -> Path:
    root = tmp_path / "assets"
    root.mkdir()
    return root


@pytest.mark.integration
class TestStoringAnImage:
    def test_the_original_bytes_are_kept_exactly_and_a_thumbnail_is_added(
        self, assets: Path, db_session: Session
    ) -> None:
        data = _png(1000, 500)
        asset = ArtworkStore(assets).store(db_session, _observation(data))

        assert asset is not None
        original = assets / asset.storage_key
        assert original.read_bytes() == data, "original bytes must never be re-encoded"
        assert asset.sha256 == hashlib.sha256(data).hexdigest()
        assert (asset.width, asset.height) == (1000, 500)
        assert asset.thumbnail_error is None
        assert asset.thumbnail_key is not None
        with Image.open(assets / asset.thumbnail_key) as thumbnail:
            assert thumbnail.format == "WEBP"
            assert max(thumbnail.size) == THUMBNAIL_SIZE
            assert thumbnail.size == (320, 160)

    def test_storage_is_sharded_by_the_hash(self, assets: Path, db_session: Session) -> None:
        asset = ArtworkStore(assets).store(db_session, _observation(_png()))
        assert asset is not None
        digest = asset.sha256
        assert asset.storage_key == f"artwork/{digest[:2]}/{digest[2:4]}/{digest}.png"

    def test_the_same_image_twice_is_one_asset_and_one_file(
        self, assets: Path, db_session: Session
    ) -> None:
        store = ArtworkStore(assets)
        data = _png()
        first = store.store(db_session, _observation(data))
        second = store.store(db_session, _observation(data))

        assert first is not None
        assert second is first
        assert db_session.scalar(select(func.count()).select_from(Asset)) == 1
        stored = [p for p in assets.rglob("*") if p.is_file()]
        assert len(stored) == 2  # the original and its thumbnail, once each

    def test_no_partial_file_is_left_behind(self, assets: Path, db_session: Session) -> None:
        """Writes go to a temporary name and are renamed, so a crash cannot leave a truncated asset."""
        ArtworkStore(assets).store(db_session, _observation(_png()))
        assert not list(assets.rglob("*.partial"))


@pytest.mark.integration
class TestHostileImages:
    def test_a_decompression_bomb_is_refused_not_decoded(
        self, assets: Path, db_session: Session
    ) -> None:
        side = 11_000
        assert side * side > 2 * MAX_THUMBNAIL_PIXELS
        data = _png(side, side, mode="1")
        assert len(data) < 1_000_000, "the point of a bomb is that it is small on disk"

        asset = ArtworkStore(assets).store(db_session, _observation(data))

        # The file is not lost and the scan is not failed...
        assert asset is not None
        assert (assets / asset.storage_key).read_bytes() == data
        # ...but nothing was decoded: no thumbnail, no claimed size, and the reason is recorded.
        assert asset.thumbnail_key is None
        assert asset.width is None
        assert asset.thumbnail_error is not None
        assert asset.thumbnail_error.startswith("Refused to decode")
        assert not (assets / "thumbnails").exists()

    def test_bytes_that_are_not_an_image_are_kept_and_explained(
        self, assets: Path, db_session: Session
    ) -> None:
        data = b"\x89PNG\r\n\x1a\n" + b"this is not really a png" * 10
        asset = ArtworkStore(assets).store(db_session, _observation(data))

        assert asset is not None
        assert asset.thumbnail_key is None
        assert asset.thumbnail_error == "Not a recognised image format."
        assert (assets / asset.storage_key).read_bytes() == data

    def test_a_truncated_image_costs_its_thumbnail_and_nothing_else(
        self, assets: Path, db_session: Session
    ) -> None:
        data = _png(500, 500)[:200]
        asset = ArtworkStore(assets).store(db_session, _observation(data))
        assert asset is not None
        assert asset.thumbnail_key is None
        assert asset.thumbnail_error

    def test_a_declared_type_that_lies_is_still_stored(
        self, assets: Path, db_session: Session
    ) -> None:
        asset = ArtworkStore(assets).store(db_session, _observation(_png(), "image/jpeg"))
        assert asset is not None
        assert asset.thumbnail_error is None
        assert (
            asset.mime_type == "image/jpeg"
        )  # recorded as declared; the bytes were decoded as PNG


@pytest.mark.integration
class TestWriteFailures:
    def test_an_unwritable_original_stores_nothing_and_does_not_raise(
        self, assets: Path, db_session: Session, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        def refuse(self: ArtworkStore, key: str, data: bytes) -> bool:
            raise OSError(30, "Read-only file system")

        monkeypatch.setattr(ArtworkStore, "_write", refuse)

        assert ArtworkStore(assets).store(db_session, _observation(_png())) is None
        assert db_session.scalar(select(func.count()).select_from(Asset)) == 0

    def test_an_unwritable_thumbnail_keeps_the_original_and_says_why(
        self, assets: Path, db_session: Session, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        real_write = ArtworkStore._write

        def fail_thumbnails(self: ArtworkStore, key: str, data: bytes) -> bool:
            if key.startswith("thumbnails/"):
                raise OSError(28, "No space left on device")
            return real_write(self, key, data)

        monkeypatch.setattr(ArtworkStore, "_write", fail_thumbnails)

        asset = ArtworkStore(assets).store(db_session, _observation(_png(300, 200)))

        assert asset is not None
        assert asset.thumbnail_key is None
        assert asset.thumbnail_error is not None
        assert "could not be written" in asset.thumbnail_error
        assert (asset.width, asset.height) == (300, 200)
        assert (assets / asset.storage_key).exists()


class TestTheSizeLimitAndSniffing:
    def test_an_image_over_the_limit_is_refused_before_any_decoder_sees_it(self) -> None:
        assert (
            artwork_from_bytes(b"\xff\xd8\xff" + b"0" * MAX_ARTWORK_BYTES, position=0, source="t")
            is None
        )

    def test_an_image_at_the_limit_is_accepted(self) -> None:
        data = b"\xff\xd8\xff" + b"0" * (MAX_ARTWORK_BYTES - 3)
        observed = artwork_from_bytes(data, position=0, source="t")
        assert observed is not None
        assert len(observed.data) == MAX_ARTWORK_BYTES

    @pytest.mark.parametrize("data", [None, b""])
    def test_nothing_is_not_an_image(self, data: bytes | None) -> None:
        assert artwork_from_bytes(data, position=0, source="t") is None

    def test_a_blank_description_is_none_not_an_empty_string(self) -> None:
        observed = artwork_from_bytes(_png(), position=0, source="t", description="   ")
        assert observed is not None
        assert observed.description is None

    @pytest.mark.parametrize(
        ("data", "expected"),
        [
            (b"\xff\xd8\xff\xe0rest", "image/jpeg"),
            (b"\x89PNG\r\n\x1a\nrest", "image/png"),
            (b"GIF89arest", "image/gif"),
            (b"GIF87arest", "image/gif"),
            (b"BMrest", "image/bmp"),
            (b"RIFF\x00\x00\x00\x00WEBPrest", "image/webp"),
            (b"RIFF\x00\x00\x00\x00WAVErest", None),
            (b"%PDF-1.7", None),
        ],
    )
    def test_the_bytes_decide_not_the_label(self, data: bytes, expected: str | None) -> None:
        assert sniff_mime(data) == expected

    def test_the_declared_type_wins_when_there_is_one_and_sniffing_fills_the_gap(self) -> None:
        declared = artwork_from_bytes(_png(), position=0, source="t", mime_type="image/x-custom")
        sniffed = artwork_from_bytes(_png(), position=0, source="t")
        assert declared is not None
        assert sniffed is not None
        assert declared.mime_type == "image/x-custom"
        assert sniffed.mime_type == "image/png"
