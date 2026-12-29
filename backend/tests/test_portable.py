"""The portability table against real files, on copies made here (ADR-0084)."""

# mutagen ships no types for what writes a tag.
# mypy: disable-error-code=no-untyped-call

from __future__ import annotations

import json
import shutil
import subprocess
from typing import TYPE_CHECKING

import pytest
from mutagen import id3
from mutagen.flac import FLAC
from mutagen.mp4 import MP4, MP4FreeForm

from trackledger.catalogue.formats import Container
from trackledger.catalogue.readers import flac, mp3, mp4
from trackledger.catalogue.readers.base import FileObservation
from trackledger.persistence.catalogue import ParseStatus
from trackledger.planning import portable

if TYPE_CHECKING:
    from pathlib import Path

FFMPEG, FFPROBE = shutil.which("ffmpeg"), shutil.which("ffprobe")

_READERS = {".mp3": mp3, ".flac": flac, ".m4a": mp4}
_VALUES = {
    "artist": "David Guetta",
    "title": "Titanium (feat. Sia) (Extended Mix)",
    "album": "Nothing but the Beat",
    "album_artist": "Beyoncé & 坂本",
    "genre": "House",
    "year": "2011",
    "track_number": "5",
    "disc_number": "1",
    "bpm": "126",
    "musical_key": "8A",
    "comment": "x",
}


def _file(folder: Path, extension: str) -> Path:
    assert FFMPEG is not None
    path = folder / f"silence{extension}"
    subprocess.run(  # noqa: S603 - fixed argument list, no shell
        [FFMPEG, "-v", "error", "-f", "lavfi", "-i", "anullsrc", "-t", "1", str(path)],
        check=True,
    )
    return path


def _write(path: Path, values: dict[str, str], version: int = 4) -> None:
    """Write ``values`` under the tags of the table."""
    names = {name: portable.tag_for(path.name, name, [f"ID3v2.{version}"]) for name in values}
    if path.suffix == ".mp3":
        tags = id3.ID3()
        for name, value in values.items():
            frame = portable.TAGS[Container.MP3][name]
            if frame == "COMM":
                tags.add(id3.COMM(encoding=1, lang="eng", desc="", text=[value]))
            else:
                tags.add(getattr(id3, frame)(encoding=1, text=[value]))
        if version == 3:
            tags.update_to_v23()
        tags.save(path, v2_version=version)
    elif path.suffix == ".flac":
        vorbis = FLAC(path)
        for name, value in values.items():
            vorbis[names[name]] = value
        vorbis.save()
    else:
        atoms = MP4(path)
        for name, value in values.items():
            tag = names[name]
            if name in ("track_number", "disc_number"):
                number, _slash, total = value.partition("/")
                atoms[tag] = [(int(number), int(total or 0))]
            elif name == "bpm":
                atoms[tag] = [int(value)]
            elif name == "musical_key":
                atoms[tag] = [MP4FreeForm(value.encode())]
            else:
                atoms[tag] = [value]
        atoms.save()


def _read(path: Path) -> dict[str, str | None]:
    observed = FileObservation(
        sha256="",
        size_bytes=0,
        mtime_ns=0,
        inode=None,
        parse_status=ParseStatus.OK,
    )
    _READERS[path.suffix].read(path, observed, read_artwork=False)
    return dict(observed.tags)


def _probed(path: Path) -> dict[str, str]:
    assert FFPROBE is not None
    shown = subprocess.run(  # noqa: S603 - fixed argument list, no shell
        [FFPROBE, "-v", "error", "-show_entries", "format_tags", "-of", "json", str(path)],
        check=True,
        capture_output=True,
    )
    tags = json.loads(shown.stdout)["format"].get("tags", {})
    return {key.lower(): value for key, value in tags.items()}


@pytest.mark.skipif(FFMPEG is None or FFPROBE is None, reason="ffmpeg is needed to make files")
@pytest.mark.parametrize(
    ("extension", "version"), [(".mp3", 4), (".mp3", 3), (".flac", 4), (".m4a", 4)]
)
def test_every_field_is_read_back_as_written(tmp_path: Path, extension: str, version: int) -> None:
    path = _file(tmp_path, extension)
    assert all(
        portable.fits(path.name, name, value, [f"ID3v2.{version}"])
        for name, value in _VALUES.items()
    )

    _write(path, _VALUES, version)

    assert {name: _read(path).get(name) for name in _VALUES} == _VALUES
    probed = _probed(path)
    for name in ("artist", "title", "album", "album_artist", "genre"):
        assert probed[name] == _VALUES[name]


@pytest.mark.skipif(FFMPEG is None or FFPROBE is None, reason="ffmpeg is needed to make files")
@pytest.mark.parametrize(
    ("extension", "version", "name", "value"),
    [
        (".mp3", 4, "year", "2011-08-26"),
        (".mp3", 3, "year", "2011-08-26"),
        (".flac", 4, "year", "circa 1990"),
        (".flac", 4, "track_number", "A1"),
        (".m4a", 4, "track_number", "5/12"),
        (".m4a", 4, "year", "2011-08"),
    ],
)
def test_a_value_that_fits_survives(
    tmp_path: Path, extension: str, version: int, name: str, value: str
) -> None:
    path = _file(tmp_path, extension)
    assert portable.fits(path.name, name, value, [f"ID3v2.{version}"])

    _write(path, {name: value}, version)

    assert _read(path).get(name) == value


@pytest.mark.parametrize(
    ("path", "name", "value", "versions"),
    [
        ("a.mp3", "year", "circa 1990", ()),
        ("a.mp3", "year", "05", ()),
        ("a.mp3", "year", "2011/08", ()),
        ("a.mp3", "year", "2011-08", ("ID3v2.3",)),
        ("a.mp3", "year", "2011-08-26 10", ("ID3v2.2",)),
        ("a.M4A", "track_number", "A1", ()),
        ("a.m4a", "track_number", "05", ()),
        ("a.m4a", "disc_number", "1/0", ()),
        ("a.m4a", "track_number", "70000", ()),
        ("a.m4a", "bpm", "127.98", ()),
    ],
)
def test_what_a_format_cannot_hold(
    path: str, name: str, value: str, versions: tuple[str, ...]
) -> None:
    assert not portable.fits(path, name, value, versions)
    assert portable.refusal(path, name, value).startswith(
        f"An M4A file cannot hold {name.replace('_', ' ')} {value}."
        if path.lower().endswith("m4a")
        else "An MP3 file cannot hold "
    )


def test_the_tag_named_is_the_one_the_file_would_take() -> None:
    assert portable.tag_for("a.mp3", "year") == "TDRC"
    assert portable.tag_for("a.mp3", "year", ["ID3v2.3"]) == "TYER and TDAT"
    assert portable.tag_for("a.flac", "musical_key") == "INITIALKEY"
    assert portable.tag_for("a.m4a", "track_number") == "trkn"
    assert portable.tag_for("a.wav", "artist") is None


def test_a_refused_number_says_what_would_fit() -> None:
    assert portable.refusal("a.m4a", "track_number", "05/12").endswith("Use 5/12.")
    assert portable.refusal("a.m4a", "track_number", "A1").endswith("track number A1.")


@pytest.mark.parametrize(
    ("name", "value", "written"),
    [
        ("track_number", "05", "5"),
        ("disc_number", "01/02", "1/2"),
        ("track_number", "A1", None),
        ("bpm", "127.98", None),
        ("bpm", "0128", None),
    ],
)
def test_only_a_number_loses_its_zeros_to_fit(name: str, value: str, written: str | None) -> None:
    assert portable.plain("a.m4a", name, value) == written
    assert portable.plain("a.flac", name, value) == value
