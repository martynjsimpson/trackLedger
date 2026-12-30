"""Content-addressed storage for embedded artwork.

ART-01: inventory embedded artwork, store it deduplicated by content, and serve
bounded thumbnails.

Deduplication matters more here than it might look. Every track of an album
usually carries the same cover, so a 20,000-file library might hold 20,000
copies of perhaps 1,500 distinct images. Storing by SHA-256 keeps one copy of
each.

**Decoding untrusted images is the dangerous part.** An embedded picture is
attacker-controlled data from the owner's own library, and image decoders are a
classic place for a decompression bomb to exhaust memory. So:

- the extracted bytes are size-limited before they ever reach a decoder;
- Pillow's own decompression-bomb guard is left on, and the pixel budget tightened;
- a failure to decode stores the original bytes anyway and records why no
  thumbnail exists, rather than failing the file or the scan.

Original bytes are never re-encoded. The thumbnail is an additional artefact.
"""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING
from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert

from trackledger.logging import get_logger
from trackledger.persistence.catalogue import Asset

if TYPE_CHECKING:
    from sqlalchemy.orm import Session

    from trackledger.catalogue.readers.base import ArtworkObservation

__all__ = ["MAX_THUMBNAIL_PIXELS", "THUMBNAIL_SIZE", "ArtworkStore"]

_logger = get_logger(__name__)

#: Longest edge of a generated thumbnail, in pixels. Large enough for a
#: catalogue grid on a high-density display, small enough that 1,500 of them
#: cost little.
THUMBNAIL_SIZE = 320

#: Refuse to decode an image claiming more pixels than this, regardless of its
#: file size. A few hundred kilobytes of PNG can claim billions of pixels.
MAX_THUMBNAIL_PIXELS = 50_000_000

#: Subdirectories of the assets mount.
_ORIGINALS = "artwork"
_THUMBNAILS = "thumbnails"


class ArtworkStore:
    """Writes artwork into the assets mount, deduplicated by content hash.

    Only workers construct this: the API mounts assets read-only by design and
    serves what the workers wrote.
    """

    def __init__(self, assets_dir: Path) -> None:
        self._root = assets_dir

    def store(self, session: Session, image: ArtworkObservation) -> Asset | None:
        """Record and persist one image, returning its asset row.

        Returns ``None`` only if the bytes could not be written at all; a
        thumbnail failure is recorded on the asset rather than discarding it.
        """
        existing = session.get(Asset, image.sha256)
        if existing is not None:
            # Already stored by another file. The common case on a real album.
            if existing.thumbnail_key is None:
                # It failed once; a full disk, say, may have been cleared since.
                self._make_again(existing, image)
                session.flush()
            return existing

        storage_key = _shard_key(_ORIGINALS, image.sha256, _suffix_for(image.mime_type))
        try:
            written = self._write(storage_key, image.data)
        except OSError as exc:
            _logger.warning("artwork_write_failed", sha256=image.sha256[:12], error=str(exc))
            return None
        if not written:
            return None

        width, height, thumbnail_key, error = self._make_thumbnail(image)

        # The scanner and the metadata worker may store the same image at once.
        session.execute(
            insert(Asset)
            .values(
                sha256=image.sha256,
                size_bytes=len(image.data),
                mime_type=image.mime_type,
                width=width,
                height=height,
                storage_key=storage_key,
                thumbnail_key=thumbnail_key,
                thumbnail_error=error,
            )
            .on_conflict_do_nothing(index_elements=["sha256"])
        )
        return session.get_one(Asset, image.sha256)

    # -- internals ------------------------------------------------------------

    def _make_again(self, asset: Asset, image: ArtworkObservation) -> None:
        try:
            self._write(asset.storage_key, image.data)
        except OSError as exc:
            _logger.warning("artwork_write_failed", sha256=image.sha256[:12], error=str(exc))
            return
        asset.width, asset.height, asset.thumbnail_key, asset.thumbnail_error = (
            self._make_thumbnail(image)
        )

    def _write(self, key: str, data: bytes) -> bool:
        """Write bytes atomically, so a crash cannot leave a truncated asset."""
        target = self._root / key
        target.parent.mkdir(parents=True, exist_ok=True)
        if target.exists():
            return True
        # A name of its own, so that two writers never share a half-written file.
        temporary = target.with_name(f"{target.name}.{uuid4().hex}.partial")
        try:
            temporary.write_bytes(data)
            temporary.replace(target)
        finally:
            temporary.unlink(missing_ok=True)
        return True

    def _make_thumbnail(
        self, image: ArtworkObservation
    ) -> tuple[int | None, int | None, str | None, str | None]:
        """Return ``(width, height, thumbnail_key, error)``.

        Never raises: a corrupt or hostile image must surface as a recorded
        failure on one asset, not as a failed scan (ART-01).
        """
        try:
            import io

            from PIL import Image, UnidentifiedImageError
        except ImportError as exc:  # pragma: no cover - Pillow is a dependency
            return None, None, None, f"Pillow unavailable: {exc}"

        # Pillow's own guard, tightened. Left enabled rather than disabled for
        # convenience, which is the usual mistake.
        Image.MAX_IMAGE_PIXELS = MAX_THUMBNAIL_PIXELS

        try:
            with Image.open(io.BytesIO(image.data)) as handle:
                width, height = handle.size
                handle.draft("RGB", (THUMBNAIL_SIZE, THUMBNAIL_SIZE))
                thumbnail = handle.convert("RGB")
                thumbnail.thumbnail((THUMBNAIL_SIZE, THUMBNAIL_SIZE))
                buffer = io.BytesIO()
                thumbnail.save(buffer, format="WEBP", quality=82, method=4)
        except UnidentifiedImageError:
            return None, None, None, "Not a recognised image format."
        except Image.DecompressionBombError as exc:
            _logger.warning("artwork_decompression_bomb", sha256=image.sha256[:12])
            return None, None, None, f"Refused to decode: {exc}"
        except (OSError, ValueError) as exc:
            return None, None, None, f"{type(exc).__name__}: {exc}"

        key = _shard_key(_THUMBNAILS, image.sha256, ".webp")
        try:
            self._write(key, buffer.getvalue())
        except OSError as exc:
            return width, height, None, f"Thumbnail could not be written: {exc}"
        return width, height, key, None


def _shard_key(prefix: str, digest: str, suffix: str) -> str:
    """Two-level fan-out, so no directory holds tens of thousands of entries.

    ``artwork/ab/cd/abcd...ef.jpg``. Some filesystems cope badly with very large
    directories, and a NAS is exactly where that shows up.
    """
    return f"{prefix}/{digest[:2]}/{digest[2:4]}/{digest}{suffix}"


def _suffix_for(mime_type: str | None) -> str:
    match (mime_type or "").lower():
        case "image/png":
            return ".png"
        case "image/gif":
            return ".gif"
        case "image/webp":
            return ".webp"
        case "image/bmp":
            return ".bmp"
        case _:
            return ".jpg"


def find_asset(session: Session, sha256: str) -> Asset | None:
    """Look up a stored asset by content hash."""
    return session.execute(select(Asset).where(Asset.sha256 == sha256)).scalar_one_or_none()
