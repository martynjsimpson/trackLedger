"""Which standard tag holds each field, and whether a value fits it (ADR-0084). Pure.

The writer of release 0.7 must use this same table.
"""

from __future__ import annotations

import re
from collections.abc import Collection, Mapping
from types import MappingProxyType
from typing import Final

from trackledger.catalogue.formats import Container, support_for

__all__ = ["TAGS", "fits", "plain", "refusal", "tag_for"]

TAGS: Final[Mapping[Container, Mapping[str, str]]] = MappingProxyType(
    {
        Container.MP3: MappingProxyType(
            {
                "artist": "TPE1",
                "title": "TIT2",
                "album": "TALB",
                "album_artist": "TPE2",
                "genre": "TCON",
                "year": "TDRC",
                "track_number": "TRCK",
                "disc_number": "TPOS",
                "bpm": "TBPM",
                "musical_key": "TKEY",
                "comment": "COMM",
            }
        ),
        Container.FLAC: MappingProxyType(
            {
                "artist": "ARTIST",
                "title": "TITLE",
                "album": "ALBUM",
                "album_artist": "ALBUMARTIST",
                "genre": "GENRE",
                "year": "DATE",
                "track_number": "TRACKNUMBER",
                "disc_number": "DISCNUMBER",
                "bpm": "BPM",
                "musical_key": "INITIALKEY",
                "comment": "COMMENT",
            }
        ),
        Container.MP4: MappingProxyType(
            {
                "artist": "©ART",
                "title": "©nam",
                "album": "©alb",
                "album_artist": "aART",
                "genre": "©gen",
                "year": "©day",
                "track_number": "trkn",
                "disc_number": "disk",
                "bpm": "tmpo",
                "musical_key": "----:com.apple.iTunes:initialkey",
                "comment": "©cmt",
            }
        ),
    }
)

#: ID3 before 2.4 holds a year, or a whole date in TYER and TDAT.
_ID3_2_3_YEAR: Final = "TYER and TDAT"
_OLD_ID3: Final = frozenset({"ID3v2.2", "ID3v2.3"})
_TIMESTAMP: Final = re.compile(
    r"[0-9]{4}(-(0[1-9]|1[0-2])(-(0[1-9]|[12][0-9]|3[01])"
    r"( ([01][0-9]|2[0-3])(:[0-5][0-9](:[0-5][0-9])?)?)?)?)?"
)
_WHOLE_DATE: Final = re.compile(r"[0-9]{4}(-(0[1-9]|1[0-2])-(0[1-9]|[12][0-9]|3[01]))?")
_ATOM_NUMBER: Final = re.compile(r"[1-9][0-9]{0,4}")
_ATOM_LIMIT: Final = 65535
_ARTICLE: Final = {Container.MP3: "An MP3", Container.FLAC: "A FLAC", Container.MP4: "An M4A"}


def _container(path: str) -> Container | None:
    support = support_for("." + path.rpartition(".")[2])
    return None if support is None else support.container


def tag_for(path: str, name: str, versions: Collection[str] = ()) -> str | None:
    """The tag ``name`` would be written as; ``versions`` are the file's tag versions."""
    container = _container(path)
    if container is None:
        return None
    if container is Container.MP3 and name == "year" and _OLD_ID3.intersection(versions):
        return _ID3_2_3_YEAR
    return TAGS[container].get(name)


def _small(text: str) -> bool:
    return bool(_ATOM_NUMBER.fullmatch(text)) and int(text) <= _ATOM_LIMIT


def fits(path: str, name: str, value: str, versions: Collection[str] = ()) -> bool:
    """Whether the file's own format can hold ``value`` exactly as written."""
    container = _container(path)
    if container is Container.MP3 and name == "year":
        pattern = _WHOLE_DATE if _OLD_ID3.intersection(versions) else _TIMESTAMP
        return bool(pattern.fullmatch(value))
    if container is Container.MP4:
        if name in ("track_number", "disc_number"):
            number, slash, total = value.partition("/")
            return _small(number) and (not slash or _small(total))
        if name == "bpm":
            return _small(value)
    return True


def plain(path: str, name: str, value: str, versions: Collection[str] = ()) -> str | None:
    """``value`` as the file can hold it, leading zeros dropped from a number if need be."""
    if fits(path, name, value, versions):
        return value
    if name not in ("track_number", "disc_number"):
        return None
    shorter = "/".join(part.lstrip("0") for part in value.split("/"))
    return shorter if fits(path, name, shorter, versions) else None


def refusal(path: str, name: str, value: str) -> str:
    container = _container(path)
    assert container is not None  # noqa: S101
    message = f"{_ARTICLE[container]} file cannot hold {name.replace('_', ' ')} {value}."
    shorter = plain(path, name, value)
    return message if shorter is None or shorter == value else f"{message} Use {shorter}."
