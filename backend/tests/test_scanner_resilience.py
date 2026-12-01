"""One bad file must not cost the scan.

Release 0.2.2 and earlier had no isolation between files: anything other than
``OSError`` escaped the per-file handler, failed the whole scan, and discarded
the uncommitted batch with it. On the owner's library the first file with a NUL
byte in an ID3 frame stopped a 20,000-file scan at 50 catalogued files — the
last commit boundary — and the twenty files read since that commit were lost
too.

These tests are the end-to-end counterpart to ``test_catalogue_text.py``: that
one proves the values are made storable, this one proves the scan survives a
file even when something unforeseen happens while recording it.
"""

from __future__ import annotations

import shutil
from pathlib import Path
from typing import TYPE_CHECKING, Any

import pytest
from mutagen.id3 import ID3, PRIV, TCON
from sqlalchemy.orm import Session, sessionmaker

from trackledger.catalogue.scanner import Scanner
from trackledger.config import load_settings
from trackledger.persistence.catalogue import File, Library, ScanMode, ScanStatus
from trackledger.persistence.library import ensure_library

if TYPE_CHECKING:
    from collections.abc import Callable

    from sqlalchemy.engine import Engine

pytestmark = pytest.mark.integration

#: A real tagged MP3 from the synthetic fixture library.
_FIXTURES = Path(__file__).resolve().parents[2] / "fixtures" / "music"


def _sample_mp3() -> Path:
    for candidate in sorted(_FIXTURES.rglob("*.mp3")):
        if "_quarantine" not in candidate.parts and "malformed" not in candidate.name:
            return candidate
    pytest.skip("no usable fixture MP3")


@pytest.fixture
def library_root(tmp_path: Path) -> Path:
    """Ten ordinary files plus the two kinds of file that broke the scan."""
    source = _sample_mp3()
    root = tmp_path / "library"
    root.mkdir()

    for index in range(10):
        shutil.copy(source, root / f"ordinary-{index:02d}.mp3")

    # The owner's actual failure, reproduced by its real mechanism. Mutagen's
    # PRIV.HashKey is "PRIV:<owner>:<data decoded as latin-1>", so a Windows
    # Media Player or Amazon tag with a UTF-16 payload produces a frame *key*
    # with a NUL between every character. That key goes into raw_frames, and
    # PostgreSQL refuses it: "\u0000 cannot be converted to text".
    #
    # Note it is the key, not the value: sanitising only tag values would miss
    # this entirely, which is why clean_json walks keys too.
    nul = root / "embedded-nul.mp3"
    shutil.copy(source, nul)
    tags = ID3(nul)  # type: ignore[no-untyped-call]
    tags.add(PRIV(owner="WM/Provider", data="Amazon\x00".encode("utf-16-le")))  # type: ignore[no-untyped-call]
    tags.add(PRIV(owner="WM/UniqueFileIdentifier", data=b"\x00\x01\x00\x02\x00"))  # type: ignore[no-untyped-call]
    tags.save()

    # The same family: a value longer than its column.
    long_genre = root / "many-genres.mp3"
    shutil.copy(source, long_genre)
    tags = ID3(long_genre)  # type: ignore[no-untyped-call]
    tags.add(TCON(encoding=3, text=[f"Genre {n}" for n in range(60)]))  # type: ignore[no-untyped-call]
    tags.save()

    return root


@pytest.fixture
def scan(
    migrated_engine: Engine, test_database_url: str, tmp_path: Path, library_root: Path
) -> Callable[..., Any]:
    """Run a full scan of ``library_root`` and return the result."""

    def run(**overrides: Any) -> Any:
        settings = load_settings(
            _env_file=None,
            DATABASE_URL=test_database_url,
            TRACKLEDGER_MUSIC_DIR=str(library_root),
            **overrides,
        )
        factory = sessionmaker(migrated_engine)
        with factory() as session, session.begin():
            session.query(Library).delete()
            library_id = ensure_library(session, settings).id
        scanner = Scanner(factory, assets_dir=tmp_path / "assets")
        return scanner.scan(library_id, mode=ScanMode.FULL)

    return run


class TestHostileTags:
    def test_a_nul_in_a_frame_does_not_fail_the_scan(self, scan: Callable[..., Any]) -> None:
        """The exact failure from the owner's first real scan."""
        result = scan()
        assert result.status is ScanStatus.COMPLETED

    def test_every_file_is_catalogued_including_the_awkward_ones(
        self, scan: Callable[..., Any], migrated_engine: Engine
    ) -> None:
        """Previously the batch was discarded and good files vanished with it."""
        result = scan()

        with Session(migrated_engine) as session:
            paths = {record.relative_path for record in session.query(File).all()}

        assert result.progress.files_seen == 12
        assert len(paths) == 12
        assert "embedded-nul.mp3" in paths
        assert "many-genres.mp3" in paths
        # The ten innocent files are the point: they were the collateral damage.
        assert {f"ordinary-{index:02d}.mp3" for index in range(10)} <= paths

    def test_coverage_is_complete_when_nothing_went_wrong(self, scan: Callable[..., Any]) -> None:
        result = scan()
        assert result.traversal.coverage_complete is True
        assert result.progress.files_failed == 0


class TestCoverageClaim:
    def test_a_failed_scan_never_claims_complete_coverage(
        self, scan: Callable[..., Any], migrated_engine: Engine, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Coverage drives missing-file marking, so a false claim is dangerous.

        Before 0.2.3 a scan that died partway still recorded
        ``coverage_complete = true``, because the flag only described how far
        the traversal got before the exception.
        """
        from trackledger.catalogue import scanner as scanner_module

        def explode(*args: Any, **kwargs: Any) -> None:
            raise RuntimeError("traversal gave way")

        monkeypatch.setattr(scanner_module, "walk_library", explode)
        result = scan()

        assert result.status is ScanStatus.FAILED

        from trackledger.persistence.catalogue import ScanRun

        with Session(migrated_engine) as session:
            run = session.get(ScanRun, result.scan_run_id)
            assert run is not None
            assert run.coverage_complete is False
            # And it says why, where the interface can reach it.
            assert run.error
            assert "traversal gave way" in run.error
